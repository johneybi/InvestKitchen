"""A deliberately small, grant-filtered read surface for remote AI clients."""
from __future__ import annotations

import copy
import json
import re
import sqlite3
import time
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, ValidationError
from mcp.server.auth.provider import AccessToken

from protocol.v1.adapters.gateway_facade import ReadOnlyGatewayFacade
from protocol.v1.runtime.market_edition_reader import EDITION_TOOLS, MarketEditionReader
from protocol.v1.runtime.private_research import PrivateResearchStore
from protocol.v1.runtime.research_thesis_store import ResearchThesisStore, ThesisError, require_id, timestamp
from protocol.v1.runtime.strategy_draft import READ_PERMISSION, StrategyDraftStore
from protocol.v1.security.oauth_resource import OAuthResourceConfig, READ_SCOPE, ReadGrant, StrategyDraftAccountScope
from protocol.v1.transport.stdio_rpc import LocalToolRouter, RequestError
from protocol.v1.transport.private_research_tools import (
    CHECK_OBSERVATION, GET_BRIEFS, PRIVATE_READ_PERMISSIONS, PRIVATE_READ_TOOLS, check_observation_pre,
)
from protocol.v1.transport.strategy_draft_tools import DRAFT_TOOLS, READ_DRAFT


THESIS_TOOLS = {
    "list_research_theses": {
        "description": "Find saved research theses by subject and horizon. Pass next_after as after to page.",
        "inputSchema": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "subject_id": {"type": "string"},
                "horizon": {"type": "string", "minLength": 1, "maxLength": 16000},
                "after": {"type": "string"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
        },
    },
    "get_research_thesis": {
        "description": "Restore a saved thesis with pinned sources. Omit version for latest or use as_of for a cutoff.",
        "inputSchema": {
            "type": "object", "additionalProperties": False, "required": ["thesis_id"],
            "properties": {
                "thesis_id": {"type": "string"},
                "version": {"type": "integer", "minimum": 1, "maximum": 2**63 - 1},
                "as_of": {"type": "string", "format": "date-time"},
                "account_id": {"type": "string", "description": "Optional authorized account context."},
            },
        },
    },
}


READ_TOOLS = {
    **dict.fromkeys(PRIVATE_READ_TOOLS),
    **dict.fromkeys(THESIS_TOOLS),
    **dict.fromkeys(EDITION_TOOLS),
    "get_capabilities": None,
    "get_workflow_protocol": None,
    "list_portfolios": None,
    "get_portfolio_state": "portfolio.state",
    "get_account_state": "account.state",
    "get_active_plans": "plan.active",
    "get_plan_history": None,
    READ_DRAFT: None,
    "get_current_knowledge": "knowledge.current",
    "get_knowledge_generation": None,
    "search_knowledge": "knowledge.search",
    "resolve_krx_securities": None,
    "get_market_quote": "market.quote",
    "get_market_ohlcv": "market.ohlcv",
    "build_decision_context": "decision.context",
}
CONTEXT_TOOLS = {capability: tool for tool, capability in READ_TOOLS.items()
                 if capability and capability != "decision.context"}
SCHEMAS = Path(__file__).resolve().parents[1] / "schemas"


class ReadSurfaceError(ValueError):
    """A safe, bounded message suitable for a model-facing tool result."""


def _request_schema() -> dict[str, Any]:
    request = json.loads((SCHEMAS / "decision-context.schema.json").read_text())["$defs"]["decisionRequest"]
    common = json.loads((SCHEMAS / "common.schema.json").read_text())["$defs"]

    def inline(value: Any) -> Any:
        if isinstance(value, list):
            return [inline(item) for item in value]
        if isinstance(value, dict):
            if "$ref" in value:
                return inline(common[value["$ref"].split("#/$defs/")[1]])
            return {key: inline(item) for key, item in value.items()}
        return value

    return inline(request)


def _context_input(capability: str, payload: dict[str, Any], request: dict[str, Any]) -> dict[str, Any]:
    """Normalize at the remote boundary, independently of Gateway version."""
    payload = dict(payload)
    if not capability.startswith("market."):
        return payload
    symbols = payload.get("symbols")
    if isinstance(symbols, str):
        symbols = [value for value in re.split(r"[\s,;/|]+", symbols.strip()) if value]
    if not symbols:
        symbols = []
        for ref in request.get("subject_refs", []):
            match = re.fullmatch(r"(?i)(?:asset:|KRX:)?([0-9A-Z]{6})", ref.strip())
            if not match:
                match = re.fullmatch(r"(?i)(?:NASDAQ|NYSE|AMEX):([A-Z][A-Z0-9.\-]{0,31})", ref.strip())
            if match and match.group(1).upper() not in symbols:
                symbols.append(match.group(1).upper())
    if symbols:
        payload["symbols"] = symbols
    return payload


class RemoteReadSurface:
    def __init__(self, gateway: ReadOnlyGatewayFacade | None, config: OAuthResourceConfig, *,
                 strategy_drafts: StrategyDraftStore | None = None,
                 private_research: PrivateResearchStore | None = None,
                 market_edition_database: Path | None = None,
                 market_edition_intraday_grants: frozenset[tuple[str, str]] = frozenset(),
                 research_theses: ResearchThesisStore | None = None) -> None:
        self.gateway = gateway
        self.config = config
        self.strategy_drafts = strategy_drafts
        self.private_research = private_research
        self.market_edition_database = market_edition_database.resolve() if market_edition_database is not None else None
        self.market_edition_intraday_grants = market_edition_intraday_grants
        self.research_theses = research_theses
        self.schemas = {name: tool["inputSchema"] for name, tool in THESIS_TOOLS.items()}
        if gateway is None:
            if research_theses is None:
                raise ValueError("A gateway or thesis store is required")
            return
        self.router = LocalToolRouter(gateway)
        for grant in config.grants:
            if not set(grant.portfolio_scope).issubset(gateway.portfolio_ids):
                raise ValueError("Grant portfolio scope is not configured in the runtime")
        self.schemas.update({name: copy.deepcopy(self.router.tools[name]["input_schema"])
                             for name in READ_TOOLS if name in self.router.tools})
        self.schemas[READ_DRAFT] = copy.deepcopy(DRAFT_TOOLS[READ_DRAFT]["inputSchema"])
        self.schemas.update({name: tool["inputSchema"] for name, tool in PRIVATE_READ_TOOLS.items()})
        context = self.schemas["build_decision_context"]
        context["properties"]["request"] = _request_schema()
        context["properties"]["request"]["properties"]["requested_context"] = {
            "type": ["array", "null"], "items": {"enum": sorted(CONTEXT_TOOLS)},
            "maxItems": len(CONTEXT_TOOLS), "uniqueItems": True,
        }
        inputs = {}
        for capability, name in CONTEXT_TOOLS.items():
            schema = copy.deepcopy(self.schemas[name])
            schema["required"] = [key for key in schema.get("required", [])
                                  if key not in {"portfolio_id", "symbols"}]
            if capability.startswith("market."):
                schema["properties"]["symbols"] = {
                    **schema["properties"]["symbols"], "type": ["array", "string"],
                    "minLength": 1, "maxLength": 2048 if capability == "market.quote" else 512,
                }
            inputs[capability] = schema
        context["properties"]["capability_inputs"] = {
            "type": "object", "properties": inputs, "additionalProperties": False,
        }
        context["properties"]["required_capabilities"]["items"] = {"enum": sorted(CONTEXT_TOOLS)}

    def grant(self, token: AccessToken | None) -> ReadGrant:
        if (token is None or token.resource != self.config.resource_url
                or READ_SCOPE not in token.scopes or token.expires_at is None
                or token.expires_at <= time.time()):
            raise ReadSurfaceError("Authentication required")
        grant = self.config.grant_for(token.subject, token.client_id)
        if grant is None:
            raise ReadSurfaceError("Authentication required")
        return grant

    def tool_names(self, grant: ReadGrant) -> set[str]:
        thesis_names = set(THESIS_TOOLS) if (
            self.research_theses is not None and grant.research_thesis_scope_id is not None
        ) else set()
        if self.gateway is None:
            return thesis_names
        capabilities = {row["capability"]: row["client_usable"]
                        for row in self.gateway.get_capabilities()["capabilities"]}
        available = self.router.available_tool_names()
        # Keep discovery stable during storage failures. The reader reports them on calls.
        if grant.market_edition_scope_id is not None and self.market_edition_database is not None:
            available.update(EDITION_TOOLS)
        names = {name for name, capability in READ_TOOLS.items()
                 if name in available
                 and self.router.tools[name].get("read_only") is True
                 and set(self.router.tools[name]["required_permissions"]).issubset(grant.permissions)
                 and (capability is None or capabilities.get(capability) is True)}
        if self.strategy_drafts is not None and READ_PERMISSION in grant.permissions:
            names.add(READ_DRAFT)
        if self.private_research is not None:
            names.update(name for name, permission in PRIVATE_READ_PERMISSIONS.items() if permission in grant.permissions)
        return names | thesis_names

    def list_tools(self, token: AccessToken | None) -> list[dict[str, Any]]:
        grant = self.grant(token)
        catalog = dict(THESIS_TOOLS)
        if self.gateway is not None:
            catalog.update(self.router.tools)
            catalog[READ_DRAFT] = DRAFT_TOOLS[READ_DRAFT]
            catalog.update(PRIVATE_READ_TOOLS)
        return [{
            "name": name,
            "description": catalog[name]["description"],
            "inputSchema": self.schemas[name],
            "annotations": {
                "readOnlyHint": True, "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": bool(catalog[name].get("open_world")),
            },
        } for name in sorted(self.tool_names(grant))]

    def call_tool(self, token: AccessToken | None, name: str, arguments: dict[str, Any]) -> Any:
        grant = self.grant(token)
        available = self.tool_names(grant)
        if name not in available:
            raise ReadSurfaceError("Unknown or unavailable tool")
        try:
            Draft202012Validator(self.schemas[name]).validate(arguments)
        except ValidationError:
            raise ReadSurfaceError("Invalid tool arguments") from None
        arguments = copy.deepcopy(arguments)
        if name in THESIS_TOOLS:
            return self._read_thesis(grant, name, arguments)
        if name in PRIVATE_READ_TOOLS:
            return self._read_private_research(grant, name, arguments, available)
        if name == READ_DRAFT:
            account = StrategyDraftAccountScope(portfolio_id=arguments["portfolio_id"], account_id=arguments["account_id"])
            if account not in grant.strategy_draft_account_scope:
                raise ReadSurfaceError("Requested account is not authorized")
            return self.strategy_drafts.read(grant.subject, **arguments)
        if name in EDITION_TOOLS:
            reader = MarketEditionReader(
                self.market_edition_database, scope_id=grant.market_edition_scope_id,
                allow_intraday=(grant.subject, grant.client_id) in self.market_edition_intraday_grants,
            )
            try:
                return getattr(reader, name)(**arguments)
            except ValueError:
                raise ReadSurfaceError("Invalid tool arguments") from None
        if name in {"get_portfolio_state", "get_account_state", "get_active_plans", "get_plan_history"}:
            self._check_portfolio(grant, arguments["portfolio_id"])
        elif name == "build_decision_context":
            self._check_context(grant, available, arguments)
        try:
            result = self.router.call_tool(name, arguments)
        except RequestError:
            raise ReadSurfaceError("Invalid tool arguments") from None
        if name == "list_portfolios":
            result = {**result, "portfolio_ids": sorted(set(result["portfolio_ids"]) & set(grant.portfolio_scope))}
        elif name == "get_capabilities":
            permitted = {READ_TOOLS[tool] for tool in available}
            rows = []
            for row in result["capabilities"]:
                if row["capability"] not in permitted:
                    row = {**row, "client_usable": False, "client_exposure": "unsupported",
                           "reason": "remote_read_grant_not_available"}
                rows.append(row)
            result = {**result, "capabilities": rows}
        return result

    def _read_private_research(self, grant, name, arguments, available):
        account = StrategyDraftAccountScope(portfolio_id=arguments["portfolio_id"], account_id=arguments["account_id"])
        if account not in grant.private_research_account_scope:
            raise ReadSurfaceError("Requested account is not authorized")
        kind = "briefing" if name == GET_BRIEFS else "observation"
        try:
            if name != CHECK_OBSERVATION:
                day_field = "trade_date" if kind == "briefing" else "check_on"
                return self.private_research.read(grant.subject, kind, day=arguments.pop(day_field, None), **arguments)
            if arguments.get("skip"):
                return {"status": "skipped"}
            result = self.private_research.read(grant.subject, kind, **account.model_dump(), request_id=arguments["request_id"])
        except (OSError, sqlite3.Error, ValueError, OverflowError):
            raise ReadSurfaceError("Private research unavailable") from None
        if result["status"] != "saved":
            return result
        read_quote = (lambda symbol: self.gateway.get_market_quote([symbol])) if "get_market_quote" in available else None
        return check_observation_pre(result["saved"]["record"], scenario=arguments["scenario"],
                                     verify_current_quote=arguments.get("verify_current_quote", False),
                                     trigger_reason=arguments.get("trigger_reason"), read_quote=read_quote)

    def _read_thesis(self, grant: ReadGrant, name: str, args: dict[str, Any]) -> dict[str, Any]:
        scope = grant.research_thesis_scope_id
        try:
            for field in ("subject_id", "after", "thesis_id", "account_id"):
                if field in args:
                    require_id(args[field])
            if name == "list_research_theses":
                if "horizon" in args and not args["horizon"].strip():
                    raise ValueError("Invalid horizon")
                return self.research_theses.list(
                    scope, subject_id=args.get("subject_id"), horizon=args.get("horizon"),
                    start=None, end=None, after=args.get("after", ""), limit=int(args.get("limit", 30)),
                )
            account = args.get("account_id")
            if account is not None and account not in grant.research_thesis_account_ids:
                raise ThesisError(404, "not_found")
            return self.research_theses.detail(
                scope, args["thesis_id"], version=args.get("version"),
                as_of=timestamp(args["as_of"]) if "as_of" in args else None, account_id=account,
            )
        except ThesisError as exc:
            if exc.status == 404:
                return {"status": "not_found"}
            raise ReadSurfaceError("Research thesis unavailable") from None
        except (ValueError, OverflowError):
            raise ReadSurfaceError("Invalid tool arguments") from None

    @staticmethod
    def _check_portfolio(grant: ReadGrant, portfolio_id: str) -> None:
        if portfolio_id not in grant.portfolio_scope:
            raise ReadSurfaceError("Requested portfolio is not authorized")

    def _check_context(self, grant: ReadGrant, available: set[str], arguments: dict[str, Any]) -> None:
        request = arguments["request"]
        inputs = arguments.get("capability_inputs", {})
        requested = set(request.get("requested_context") or []) | set(inputs) | set(arguments.get("required_capabilities", []))
        if any(CONTEXT_TOOLS.get(capability) not in available for capability in requested):
            raise ReadSurfaceError("Requested context is not authorized")
        default_portfolio = request.get("portfolio_id")
        if default_portfolio is not None:
            self._check_portfolio(grant, default_portfolio)
        portfolio_ids = {default_portfolio} if default_portfolio is not None else set()
        normalized = {}
        for capability in requested:
            payload = _context_input(capability, inputs.get(capability, {}), request)
            if capability in {"portfolio.state", "account.state", "plan.active"}:
                if "portfolio_id" not in payload and default_portfolio is not None:
                    payload["portfolio_id"] = default_portfolio
                self._check_portfolio(grant, payload.get("portfolio_id"))
                portfolio_ids.add(payload.get("portfolio_id"))
            try:
                Draft202012Validator(self.schemas[CONTEXT_TOOLS[capability]]).validate(payload)
            except ValidationError:
                raise ReadSurfaceError("Invalid context arguments") from None
            normalized[capability] = payload
        if len(portfolio_ids) > 1:
            raise ReadSurfaceError("Conflicting portfolio scope")
        arguments["capability_inputs"] = normalized
