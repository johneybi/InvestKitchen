"""Authorization grant contracts shared by local sessions and the OAuth resource server."""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from protocol.v1.runtime.private_research import READ_BRIEF, READ_OBSERVATION
from protocol.v1.runtime.strategy_draft import ID_PATTERN, READ_PERMISSION


MARKET_EDITION_READ_PERMISSION = "market_edition.read"
MENTOR_HISTORY_READ_PERMISSION = "mentor_history.read"
WHISPER_EXCERPT_READ_PERMISSION = "whisper_excerpt.read"
THESIS_READ_PERMISSION = "research_thesis.read"
THESIS_WRITE_PERMISSION = "research_thesis.write"
THESIS_ACCOUNT_WRITE_PERMISSION = "research_thesis.account_write"
METHOD_READ_PERMISSION = "analysis_method.read"
METHOD_WRITE_PERMISSION = "analysis_method.write"
ReadPermission = Literal[
    "system.capabilities.read", "portfolio.read", "knowledge.read", "mentor_history.read", "whisper_excerpt.read",
    "market.read", "decision.context.build", "plan.read", "strategy_draft.read",
    "market_edition.read", "research_thesis.read", "research_thesis.write",
    "research_thesis.account_write", "analysis_method.read", "analysis_method.write",
    "private_briefing.read", "observation_condition.read",
]
ResearchID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]


class StrategyDraftAccountScope(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    portfolio_id: str = Field(pattern=ID_PATTERN, max_length=160)
    account_id: str = Field(pattern=ID_PATTERN, max_length=160)


class ReadGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    subject: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    permissions: tuple[ReadPermission, ...] = Field(min_length=1)
    portfolio_scope: tuple[str, ...] = ()
    strategy_draft_account_scope: tuple[StrategyDraftAccountScope, ...] = ()
    private_research_account_scope: tuple[StrategyDraftAccountScope, ...] = ()
    market_edition_scope_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_.:-]{1,128}$")
    whisper_run_ids: tuple[Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")], ...] = Field(default=(), max_length=32)
    research_thesis_scope_id: ResearchID | None = None
    research_thesis_account_ids: tuple[ResearchID, ...] = ()

    @field_validator("portfolio_scope")
    @classmethod
    def valid_scope(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        if any(not value.strip() for value in values) or len(set(values)) != len(values):
            raise ValueError("Invalid portfolio scope")
        return values

    @model_validator(mode="after")
    def valid_draft_scope(self):
        scope = self.strategy_draft_account_scope
        if (bool(scope) != (READ_PERMISSION in self.permissions) or len(set(scope)) != len(scope)
                or any(row.portfolio_id not in self.portfolio_scope for row in scope)):
            raise ValueError("Strategy draft read permission requires explicit portfolio/account pairs")
        return self

    @model_validator(mode="after")
    def valid_private_research_scope(self):
        scope = self.private_research_account_scope
        if (bool(scope) != bool({READ_BRIEF, READ_OBSERVATION}.intersection(self.permissions))
                or len(set(scope)) != len(scope) or any(row.portfolio_id not in self.portfolio_scope for row in scope)):
            raise ValueError("Private research reads require explicit portfolio/account pairs")
        return self

    @model_validator(mode="after")
    def valid_market_edition_scope(self) -> ReadGrant:
        if (self.market_edition_scope_id is not None) != (MARKET_EDITION_READ_PERMISSION in self.permissions):
            raise ValueError("Market edition read permission requires one explicit scope ID")
        return self

    @model_validator(mode="after")
    def valid_mentor_history_scope(self) -> ReadGrant:
        if MENTOR_HISTORY_READ_PERMISSION in self.permissions and "knowledge.read" not in self.permissions:
            raise ValueError("Mentor history requires Knowledge read permission")
        whisper = WHISPER_EXCERPT_READ_PERMISSION in self.permissions
        if (whisper != bool(self.whisper_run_ids) or len(set(self.whisper_run_ids)) != len(self.whisper_run_ids)
                or (whisper and MENTOR_HISTORY_READ_PERMISSION not in self.permissions)):
            raise ValueError("Whisper excerpt reads require mentor history and explicit run IDs")
        return self

    @model_validator(mode="after")
    def valid_method_scope(self) -> ReadGrant:
        if METHOD_WRITE_PERMISSION in self.permissions and METHOD_READ_PERMISSION not in self.permissions:
            raise ValueError("Analysis method writes require read permission")
        if METHOD_READ_PERMISSION in self.permissions and not {
            THESIS_READ_PERMISSION, MENTOR_HISTORY_READ_PERMISSION,
        }.issubset(self.permissions):
            raise ValueError("Analysis methods require a research scope and mentor history access")
        return self

    @model_validator(mode="after")
    def valid_research_thesis_scope(self) -> ReadGrant:
        read = THESIS_READ_PERMISSION in self.permissions
        accounts = self.research_thesis_account_ids
        if (read != (self.research_thesis_scope_id is not None)
                or len(set(accounts)) != len(accounts)
                or (not read and (accounts or THESIS_WRITE_PERMISSION in self.permissions))
                or (THESIS_ACCOUNT_WRITE_PERMISSION in self.permissions and not accounts)):
            raise ValueError("Research thesis grants require explicit research and account scopes")
        return self
