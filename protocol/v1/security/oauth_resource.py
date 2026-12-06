"""OAuth resource-server verification; authorization grants are operator-owned.

An external authorization server supplies login, consent, PKCE and tokens.
Public RSA keys are used by default. Private operator configuration can
enable Authelia introspection. No token is issued by MCP.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import jwt
from mcp.server.auth.provider import AccessToken
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from protocol.v1.runtime.strategy_draft import ID_PATTERN, READ_PERMISSION
from protocol.v1.runtime.private_research import READ_BRIEF, READ_OBSERVATION


READ_SCOPE = "investkitchen.read"
MARKET_EDITION_READ_PERMISSION = "market_edition.read"
MENTOR_HISTORY_READ_PERMISSION = "mentor_history.read"
WHISPER_EXCERPT_READ_PERMISSION = "whisper_excerpt.read"
THESIS_READ_PERMISSION = "research_thesis.read"
THESIS_WRITE_PERMISSION = "research_thesis.write"
THESIS_ACCOUNT_WRITE_PERMISSION = "research_thesis.account_write"
THESIS_WRITE_SCOPE = "investkitchen.research_thesis.write"
METHOD_READ_PERMISSION = "analysis_method.read"
METHOD_WRITE_PERMISSION = "analysis_method.write"
METHOD_WRITE_SCOPE = "investkitchen.analysis_method.write"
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


class OAuthResourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    issuer_url: str
    resource_url: str
    client_id_claim: str = Field(default="client_id", min_length=1)
    scope_claim: Literal["scope", "scp"] = "scope"
    required_scopes: tuple[Literal["investkitchen.read", "openid", "offline_access"], ...] = (READ_SCOPE,)
    grants: tuple[ReadGrant, ...] = Field(min_length=1)

    @field_validator("issuer_url", "resource_url")
    @classmethod
    def https_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("OAuth URLs must be absolute HTTPS URLs")
        # Accessing port also rejects malformed/out-of-range port values.
        _ = parsed.port
        return value

    @model_validator(mode="after")
    def unique_grants(self) -> OAuthResourceConfig:
        if READ_SCOPE not in self.required_scopes or len(set(self.required_scopes)) != len(self.required_scopes):
            raise ValueError("Required scopes must include the read scope without duplicates")
        if urlsplit(self.resource_url).path != "/mcp":
            raise ValueError("Resource URL must end in /mcp")
        identities = [(grant.subject, grant.client_id) for grant in self.grants]
        if len(set(identities)) != len(identities):
            raise ValueError("Duplicate subject/client grant")
        if self.client_id_claim in {"sub", "iss", "aud", "scope", "exp", "iat", "nbf"}:
            raise ValueError("Client identity must have its own claim")
        return self

    def grant_for(self, subject: str | None, client_id: str) -> ReadGrant | None:
        return next((grant for grant in self.grants
                     if grant.subject == subject and grant.client_id == client_id), None)


class _IntradayReadBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    subject: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    scope_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,128}$")


class _IntradayReadConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    resource_url: str
    grants: tuple[_IntradayReadBinding, ...] = Field(min_length=1)


def load_market_edition_intraday_grants(path: Path, resource: OAuthResourceConfig) -> frozenset[tuple[str, str]]:
    """Grant intraday reads only to existing, exactly scoped OAuth identities."""
    config = _IntradayReadConfig.model_validate_json(path.read_bytes())
    if config.resource_url != resource.resource_url:
        raise ValueError("Intraday grants require the same OAuth resource")
    identities = set()
    for binding in config.grants:
        identity = (binding.subject, binding.client_id)
        grant = resource.grant_for(*identity)
        if identity in identities or grant is None or binding.scope_id != grant.market_edition_scope_id:
            raise ValueError("Intraday grant requires an existing exact market edition read grant")
        identities.add(identity)
    return frozenset(identities)


class JWTTokenVerifier:
    """Verify RS256 JWTs against an explicit local, public-only JWKS snapshot."""

    def __init__(self, config: OAuthResourceConfig, jwks: dict) -> None:
        self.config = config
        keys = jwks.get("keys") if isinstance(jwks, dict) else None
        if not isinstance(keys, list) or not keys:
            raise ValueError("Public verification keys are required")
        self.keys: dict[str, jwt.PyJWK] = {}
        for raw in keys:
            if (not isinstance(raw, dict) or raw.get("kty") != "RSA"
                    or raw.get("alg", "RS256") != "RS256"
                    or raw.get("use", "sig") != "sig"
                    or raw.get("key_ops", ["verify"]) != ["verify"]
                    or set(raw) & {"d", "p", "q", "dp", "dq", "qi", "oth", "k"}):
                raise ValueError("Only public RS256 verification keys are accepted")
            kid = raw.get("kid")
            if not isinstance(kid, str) or not kid or kid in self.keys:
                raise ValueError("Verification key IDs must be unique")
            try:
                key = jwt.PyJWK.from_dict(raw, algorithm="RS256")
            except (jwt.PyJWTError, TypeError, ValueError):
                raise ValueError("Invalid public verification key") from None
            if key.key.key_size < 2048:
                raise ValueError("RSA keys must have at least 2048 bits")
            self.keys[kid] = key

    async def verify_token(self, token: str) -> AccessToken | None:
        return self.verification_result(token)[0]

    async def verification_result_async(self, token: str) -> tuple[AccessToken | None, str]:
        return self.verification_result(token)

    def verification_result(self, token: str) -> tuple[AccessToken | None, str]:
        """Return a fixed private diagnostic category, never token or claim data."""
        if len(token) > 16384:
            return None, "malformed"
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256" or header.get("crit"):
                return None, "unsupported_header"
            key = self.keys.get(header.get("kid"))
            if key is None:
                return None, "unknown_key"
            claims = jwt.decode(
                token, key.key, algorithms=["RS256"],
                issuer=self.config.issuer_url, audience=self.config.resource_url,
                options={"require": ["iss", "aud", "exp", "iat", "sub", self.config.client_id_claim]},
            )
            subject = claims["sub"]
            client_id = claims[self.config.client_id_claim]
            raw_scope = claims.get(self.config.scope_claim, "" if self.config.scope_claim == "scope" else [])
            if self.config.scope_claim == "scp":
                if (not isinstance(raw_scope, list)
                        or any(not isinstance(item, str) or not item or any(ch.isspace() for ch in item)
                               for item in raw_scope)):
                    return None, "invalid_scope_claim"
                scopes = raw_scope
            else:
                if not isinstance(raw_scope, str):
                    return None, "invalid_scope_claim"
                scopes = raw_scope.split()
            if (not isinstance(subject, str) or not isinstance(client_id, str)
                    or any(not isinstance(claims[field], int) or isinstance(claims[field], bool)
                           for field in ("iat", "exp"))
                    or self.config.grant_for(subject, client_id) is None):
                return None, "invalid_identity_or_time"
            return AccessToken(
                token=token, subject=subject, client_id=client_id,
                scopes=scopes, expires_at=claims["exp"],
                resource=self.config.resource_url, claims={"iss": claims["iss"]},
            ), "accepted"
        except jwt.ExpiredSignatureError:
            return None, "expired"
        except jwt.ImmatureSignatureError:
            return None, "not_yet_valid"
        except jwt.InvalidAudienceError:
            return None, "wrong_audience"
        except jwt.InvalidIssuerError:
            return None, "wrong_issuer"
        except jwt.InvalidSignatureError:
            return None, "invalid_signature"
        except jwt.MissingRequiredClaimError:
            return None, "missing_claim"
        except (jwt.PyJWTError, ValueError, TypeError):
            return None, "malformed"


def load_oauth_resource(config_path: Path, jwks_path: Path,
                        introspection_path: Path | None = None) -> JWTTokenVerifier:
    config = OAuthResourceConfig.model_validate_json(config_path.read_text(encoding="utf-8"))
    if introspection_path is not None:
        from protocol.v1.security.opaque_resource import AutheliaTokenVerifier, load_introspection
        return AutheliaTokenVerifier(config, json.loads(jwks_path.read_text(encoding="utf-8")),
                                     load_introspection(introspection_path))
    return JWTTokenVerifier(config, json.loads(jwks_path.read_text(encoding="utf-8")))
