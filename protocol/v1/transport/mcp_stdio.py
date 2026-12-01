#!/usr/bin/env python3
"""InvestKitchen MCP adapter over stdio.

The adapter targets MCP protocol revision 2026-07-28. That revision is
stateless: there is no initialize/initialized handshake and every request
carries its protocol version and client capabilities in params._meta.

This module intentionally implements only the small server subset InvestKitchen
currently needs: server/discover, tools/list, and tools/call. It wraps the
existing transport-neutral gateway; write tools remain narrowly bound to the
native Knowledge and Portfolio observation services.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from protocol.v1.deployment.strategy_draft_tunnel import TunnelDrafts


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from protocol.v1.adapters.gateway_facade import ReadOnlyGatewayFacade  # noqa: E402
from protocol.v1.runtime.market_edition_reader import MarketEditionAccess  # noqa: E402
from protocol.v1.runtime.reference_composition import build_reference_gateway  # noqa: E402
from protocol.v1.transport.stdio_rpc import (  # noqa: E402
    LocalToolRouter,
    RequestError,
    load_tool_catalog,
)


MCP_PROTOCOL_VERSION = "2026-07-28"
SERVER_INFO = {
    "name": "trademind",
    "title": "InvestKitchen Gateway",
    "version": "0.1.0",
}

_PROTOCOL_VERSION_META = "io.modelcontextprotocol/protocolVersion"
_CLIENT_INFO_META = "io.modelcontextprotocol/clientInfo"
_CLIENT_CAPABILITIES_META = "io.modelcontextprotocol/clientCapabilities"
_SERVER_INFO_META = "io.modelcontextprotocol/serverInfo"

_TOOL_CAPABILITY = {
    "get_capabilities": None,
    "get_workflow_protocol": None,
    "list_portfolios": None,
    "list_monitors": None,
    "resolve_krx_securities": None,
    "preview_monitor_update": None,
    "apply_monitor_update": None,
    "preview_session_materialization": None,
    "apply_session_materialization": None,
    "get_portfolio_state": "portfolio.state",
    "get_account_state": "account.state",
    "get_open_items": "openitem.current",
    "get_current_policy": "policy.current",
    "get_opinion_weighting": "opinion.weighting.current",
    "build_opinion_consensus": "opinion.consensus",
    "get_active_plans": "plan.active",
    "get_plan_history": None,
    "preview_plan_update": None,
    "apply_plan_update": None,
    "get_current_knowledge": "knowledge.current",
    "get_knowledge_generation": None,
    "search_knowledge": "knowledge.search",
    "get_market_quote": "market.quote",
    "get_market_ohlcv": "market.ohlcv",
    "build_decision_context": "decision.context",
    "get_decision_history": "decision.history",
    "get_transactions": "transaction.history",
    "start_reflection": "reflection.session",
    "preview_knowledge_update": None,
    "register_knowledge": None,
    "apply_knowledge_update": None,
    "preview_portfolio_update": None,
    "apply_portfolio_update": None,
    "preview_account_sync": None,
    "apply_account_sync": None,
    "preview_policy_update": None,
    "apply_policy_update": None,
    "preview_opinion_weighting_update": None,
    "apply_opinion_weighting_update": None,
}

_CONNECTOR_WRITE_TOOLS = {
    "preview_monitor_update",
    "apply_monitor_update",
    "preview_session_materialization",
    "apply_session_materialization",
    "preview_plan_update",
    "apply_plan_update",
    "preview_knowledge_update",
    "register_knowledge",
    "apply_knowledge_update",
    "preview_portfolio_update",
    "apply_portfolio_update",
    "preview_account_sync",
    "apply_account_sync",
    "preview_policy_update",
    "apply_policy_update",
    "preview_opinion_weighting_update",
    "apply_opinion_weighting_update",
}

ToolVisibilityFilter = Callable[[set[str], dict[str, Any]], set[str]]
ToolAuthorizer = Callable[[str, dict[str, Any], dict[str, Any]], bool]


class MCPError(ValueError):
    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


def _server_meta() -> dict[str, Any]:
    return {_SERVER_INFO_META: dict(SERVER_INFO)}


def _error(request_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _result(request_id: Any, payload: dict[str, Any]) -> dict[str, Any]:
    body = dict(payload)
    body.setdefault("resultType", "complete")
    meta = body.get("_meta")
    if not isinstance(meta, dict):
        meta = {}
    body["_meta"] = {**meta, **_server_meta()}
    return {"jsonrpc": "2.0", "id": request_id, "result": body}


def _validate_modern_meta(params: dict[str, Any]) -> dict[str, Any]:
    meta = params.get("_meta")
    if not isinstance(meta, dict):
        raise MCPError(-32602, "Missing required MCP request metadata")

    version = meta.get(_PROTOCOL_VERSION_META)
    capabilities = meta.get(_CLIENT_CAPABILITIES_META)
    if not isinstance(version, str) or not version:
        raise MCPError(-32602, "Missing MCP protocol version")
    if version != MCP_PROTOCOL_VERSION:
        raise MCPError(
            -32022,
            "Unsupported protocol version",
            {
                "requestedVersion": version,
                "supportedVersions": [MCP_PROTOCOL_VERSION],
            },
        )
    if not isinstance(capabilities, dict):
        raise MCPError(-32602, "Missing MCP client capabilities")

    client_info = meta.get(_CLIENT_INFO_META)
    if client_info is not None:
        if not isinstance(client_info, dict):
            raise MCPError(-32602, "Invalid MCP client info")
        if not isinstance(client_info.get("name"), str) or not isinstance(client_info.get("version"), str):
            raise MCPError(-32602, "Invalid MCP client info")
    return meta


def _public_tool(tool: dict[str, Any]) -> dict[str, Any]:
    from protocol.v1.runtime.knowledge_note import NOTE_SCHEMA
    schema = tool["input_schema"]
    if tool["name"] == "register_knowledge":
        schema = {
            "type": "object",
            "properties": {**NOTE_SCHEMA["properties"], "source_material": schema["properties"]["source_material"]},
            "additionalProperties": False,
            "oneOf": schema["oneOf"][1:],
            "$defs": {name: schema["$defs"][name] for name in ("sourceMaterial", "timePoint")},
        }
    return {
        "name": tool["name"],
        "title": tool.get("title") or tool["name"].replace("_", " ").title(),
        "description": tool["description"],
        "inputSchema": schema,
        "annotations": {
            "readOnlyHint": bool(tool.get("read_only", False)),
            "destructiveHint": bool(tool.get("destructive", False)),
            "openWorldHint": bool(tool.get("open_world", False)),
        },
        "_meta": {
            "io.trademind/outputContract": tool.get("output_contract"),
            "io.trademind/requiresExplicitConfirmation": bool(tool.get("requires_confirmation", False)),
        },
    }


class TradeMindMCPServer:
    """Small MCP 2026-07-28 adapter around the bounded Gateway facade."""

    def __init__(
        self,
        gateway: ReadOnlyGatewayFacade,
        *,
        catalog: dict[str, Any] | None = None,
        visibility_filter: ToolVisibilityFilter | None = None,
        tool_authorizer: ToolAuthorizer | None = None,
        market_editions: MarketEditionAccess | None = None,
        tunnel_drafts: TunnelDrafts | None = None,
        enable_krx_security_resolution: bool = False,
    ) -> None:
        self.gateway = gateway
        self.router = LocalToolRouter(gateway, catalog=catalog, market_editions=market_editions,
                                      enable_krx_security_resolution=enable_krx_security_resolution)
        # These hooks are the transport/auth integration seam. The local
        # read-only smoke server leaves them unset; a remote deployment can
        # inject a server-side Principal/Grant-bound policy without trusting
        # client-supplied MCP metadata as authentication authority.
        self.visibility_filter = visibility_filter
        self.tool_authorizer = tool_authorizer
        self.tunnel_drafts = tunnel_drafts

    def _runtime_usable_tools(self, request_meta: dict[str, Any]) -> set[str]:
        capability_rows = {
            str(row["capability"]): row
            for row in self.gateway.get_capabilities().get("capabilities", [])
            if isinstance(row, dict) and row.get("capability")
        }
        names: set[str] = set()
        for name in self.router.available_tool_names():
            if name in _CONNECTOR_WRITE_TOOLS:
                names.add(name)
                continue
            capability = _TOOL_CAPABILITY.get(name)
            if capability is None:
                names.add(name)
                continue
            row = capability_rows.get(capability)
            if row and row.get("client_usable") is True:
                names.add(name)
        if self.tunnel_drafts is not None:
            names.update(self.tunnel_drafts.tool_names())
        if self.visibility_filter is not None:
            names = set(self.visibility_filter(set(names), dict(request_meta)))
        return names

    def discover(self) -> dict[str, Any]:
        return {
            "resultType": "complete",
            "supportedVersions": [MCP_PROTOCOL_VERSION],
            "capabilities": {"tools": {"listChanged": False}},
            "instructions": (
                "When available, read get_workflow_protocol for the relevant analysis, board, registration, briefing or reflection procedure. "
                "Protocol retrieval does not execute a workflow or verify compliance. "
                "For current broker holdings, costs and valuation, use get_account_state when available: "
                "it refreshes automatically and needs no sync approval. "
                "When exposed, register_knowledge saves explicitly requested new Knowledge additions without another confirmation; never use for analysis-only requests. Other writes retain their approval contract. "
                "InvestKitchen exposes investment context plus explicitly confirmed native Knowledge "
                "and Portfolio observation updates. Treat preview confirmation, freshness, authority, "
                "and portfolio scope as binding."
            ),
            "ttlMs": 0,
            "cacheScope": "private",
        }

    def list_tools(self, params: dict[str, Any], request_meta: dict[str, Any]) -> dict[str, Any]:
        cursor = params.get("cursor")
        if cursor not in (None, ""):
            raise MCPError(-32602, "This TradeMind tool list is not paginated")
        usable = self._runtime_usable_tools(request_meta)
        tools = [
            _public_tool(tool)
            for tool in self.router.catalog["tools"]
            if tool.get("name") in usable
        ]
        if self.tunnel_drafts is not None:
            from protocol.v1.transport.strategy_draft_tools import APPLY_DRAFT, DRAFT_TOOLS, PREVIEW_DRAFT

            for name in sorted(usable & self.tunnel_drafts.tool_names()):
                definition = DRAFT_TOOLS[name]
                description = definition["description"]
                if name == PREVIEW_DRAFT:
                    description += " Show approval_url so the user can authenticate and approve in the browser before apply."
                tools.append(_public_tool({"name": name, "description": description, "input_schema": definition["inputSchema"],
                                           "read_only": name != APPLY_DRAFT, "requires_confirmation": name == APPLY_DRAFT}))
        return {
            "resultType": "complete",
            "tools": tools,
            "ttlMs": 0,
            "cacheScope": "private",
        }

    def call_tool(self, params: dict[str, Any], request_meta: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        arguments = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            raise MCPError(-32602, "tools/call requires a tool name")
        usable_tools = self._runtime_usable_tools(request_meta)
        if name not in usable_tools:
            raise MCPError(-32602, "Unknown or unavailable tool")
        if self.tool_authorizer is not None and not self.tool_authorizer(name, dict(arguments), dict(request_meta)):
            # Do not distinguish policy-denied from non-visible tools at this
            # layer. Detailed reasons belong in the authenticated gateway audit,
            # not in the model-facing MCP protocol error.
            raise MCPError(-32602, "Unknown or unavailable tool")
        try:
            if name == "start_reflection":
                def read_quote(symbol: str) -> dict[str, Any] | None:
                    quote_arguments = {"symbols": [symbol]}
                    if "get_market_quote" not in usable_tools:
                        return None
                    if self.tool_authorizer is not None and not self.tool_authorizer(
                        "get_market_quote", quote_arguments, dict(request_meta),
                    ):
                        return None
                    return self.router.call_tool("get_market_quote", quote_arguments)

                value = self.router.call_reflection(arguments, read_quote=read_quote)
            elif self.tunnel_drafts is not None and name in self.tunnel_drafts.tool_names():
                value = self.tunnel_drafts.call_tool(name, arguments)
            else:
                value = self.router.call_tool(name, arguments)
        except RequestError as exc:
            return {
                "resultType": "complete",
                "content": [{"type": "text", "text": exc.message}],
                "isError": True,
            }

        is_error = isinstance(value, dict) and value.get("status") in {
            "unavailable",
            "blocked",
            "error",
        }
        serialized = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        return {
            "resultType": "complete",
            "content": [{"type": "text", "text": serialized}],
            "structuredContent": value,
            "isError": bool(is_error),
        }

    def handle_request(self, request: Any) -> dict[str, Any] | None:
        request_id: Any = None
        try:
            if not isinstance(request, dict):
                raise MCPError(-32600, "Invalid Request")
            if request.get("jsonrpc") != "2.0":
                raise MCPError(-32600, "Invalid Request")

            request_id = request.get("id")
            method = request.get("method")
            params = request.get("params", {})
            if not isinstance(method, str) or not method:
                raise MCPError(-32600, "Invalid Request")
            if not isinstance(params, dict):
                raise MCPError(-32602, "Invalid params")

            # Notifications never receive a JSON-RPC response. There are no
            # client-to-server notifications needed by this read-only modern
            # adapter, so they are ignored after syntax validation.
            if "id" not in request:
                return None

            request_meta = _validate_modern_meta(params)

            if method == "server/discover":
                payload = self.discover()
            elif method == "tools/list":
                payload = self.list_tools(params, request_meta)
            elif method == "tools/call":
                payload = self.call_tool(params, request_meta)
            else:
                raise MCPError(-32601, "Method not found")
            return _result(request_id, payload)
        except MCPError as exc:
            return _error(request_id, exc.code, exc.message, exc.data)
        except Exception:
            return _error(request_id, -32603, "Internal error")


def serve_lines(server: TradeMindMCPServer, input_stream, output_stream) -> int:
    """Serve newline-delimited MCP JSON-RPC messages over stdio."""
    for raw_line in input_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            response = _error(None, -32700, "Parse error")
        else:
            response = server.handle_request(request)
        if response is None:
            continue
        output_stream.write(json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n")
        output_stream.flush()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path, default=ROOT)
    parser.add_argument("--legacy-workspace", type=Path)
    parser.add_argument("--personal-data-root", type=Path)
    parser.add_argument(
        "--manifest",
        type=Path,
        default=ROOT / "protocol" / "v1" / "fixtures" / "full-reference.instance.json",
    )
    parser.add_argument(
        "--market-provider",
        choices=("none", "toss-readonly-subprocess", "toss-native-subprocess"),
        default="none",
    )
    parser.add_argument("--market-secret-file", type=Path)
    parser.add_argument("--account-binding-file", type=Path)
    parser.add_argument("--toss-account-secret-file", type=Path)
    parser.add_argument("--nhplug-account-secret-file", type=Path)
    parser.add_argument("--account-sync-max-age-seconds", type=int, default=300)
    parser.add_argument("--account-cache-ttl-seconds", type=int, default=30)
    parser.add_argument("--account-observation-root", type=Path)
    parser.add_argument("--account-observation-policy-file", type=Path)
    parser.add_argument("--account-observation-key-file", type=Path)
    parser.add_argument("--account-observation-read-only", action="store_true")
    parser.add_argument("--native-store-root", type=Path)
    parser.add_argument("--advisory-state-root", type=Path)
    parser.add_argument("--plan-verification-root", type=Path)
    parser.add_argument("--plan-verification-id")
    parser.add_argument("--historical-decision-root", type=Path)
    parser.add_argument("--historical-transaction-root", type=Path)
    parser.add_argument("--portfolio-checkpoint-root", type=Path)
    parser.add_argument("--approval-store-root", type=Path)
    parser.add_argument("--session-exchange-root", type=Path)
    parser.add_argument("--read-only-stores", action="store_true")
    parser.add_argument("--write-principal", type=Path)
    parser.add_argument("--write-grant", type=Path)
    parser.add_argument("--enable-krx-security-resolution", action="store_true")
    parser.add_argument("--market-edition-read-grant", type=Path)
    parser.add_argument("--market-edition-database", type=Path)
    parser.add_argument("--strategy-draft-config", type=Path)
    parser.add_argument("--strategy-draft-state-root", type=Path)
    args = parser.parse_args()
    try:
        write_principal = None
        write_grant = None
        account_bindings = None
        account_provider_secret_files: dict[str, Path] = {}
        if args.write_principal is not None or args.write_grant is not None:
            if args.write_principal is None or args.write_grant is None:
                raise ValueError("write principal and grant must be configured together")
            write_principal = json.loads(args.write_principal.read_text(encoding="utf-8"))
            write_grant = json.loads(args.write_grant.read_text(encoding="utf-8"))
            if not isinstance(write_principal, dict) or not isinstance(write_grant, dict):
                raise ValueError("write principal and grant must be objects")
        if args.account_binding_file is not None:
            account_bindings = json.loads(args.account_binding_file.read_text(encoding="utf-8"))
            if not isinstance(account_bindings, list) or any(not isinstance(row, dict) for row in account_bindings):
                raise ValueError("account binding file must contain an array of objects")
        if args.toss_account_secret_file is not None:
            account_provider_secret_files["toss_securities"] = args.toss_account_secret_file
        if args.nhplug_account_secret_file is not None:
            account_provider_secret_files["nhplug"] = args.nhplug_account_secret_file
        if account_provider_secret_files and account_bindings is None:
            raise ValueError("account binding file is required with account provider secrets")
        if args.account_sync_max_age_seconds < 0:
            raise ValueError("account sync max age must be nonnegative")
        gateway = build_reference_gateway(
            runtime_root=args.runtime_root,
            manifest=args.manifest,
            legacy_workspace=args.legacy_workspace,
            personal_data_root=args.personal_data_root,
            market_provider=args.market_provider,
            market_secret_file=args.market_secret_file,
            native_store_root=args.native_store_root,
            advisory_state_root=args.advisory_state_root,
            plan_verification_root=args.plan_verification_root, plan_verification_id=args.plan_verification_id,
            historical_decision_root=args.historical_decision_root,
            historical_transaction_root=args.historical_transaction_root,
            portfolio_checkpoint_root=args.portfolio_checkpoint_root,
            approval_store_root=args.approval_store_root,
            session_exchange_root=args.session_exchange_root,
            read_only_stores=args.read_only_stores,
            write_principal=write_principal,
            write_grant=write_grant,
            account_bindings=account_bindings,
            account_provider_secret_files=account_provider_secret_files,
            account_sync_max_age_seconds=args.account_sync_max_age_seconds,
            account_cache_ttl_seconds=args.account_cache_ttl_seconds,
            account_observation_root=args.account_observation_root,
            account_observation_policy_file=args.account_observation_policy_file,
            account_observation_key_file=args.account_observation_key_file,
            account_observation_read_only=args.account_observation_read_only,
        )
        market_editions = None
        if bool(args.market_edition_read_grant) != bool(args.market_edition_database):
            raise ValueError("Market edition grant and database must be supplied together")
        if args.market_edition_read_grant is not None:
            market_editions = MarketEditionAccess(args.market_edition_read_grant, args.market_edition_database,
                                                 gateway.get_capabilities().get("instance_id"))
        tunnel_drafts = None
        if bool(args.strategy_draft_config) != bool(args.strategy_draft_state_root):
            raise ValueError("Strategy draft configuration and state root must be supplied together")
        if args.strategy_draft_config is not None:
            from protocol.v1.deployment.strategy_draft_tunnel import TunnelDrafts

            state_root = args.strategy_draft_state_root.resolve()
            for protected in (ROOT, args.runtime_root, args.personal_data_root, args.legacy_workspace):
                if protected is not None:
                    path = protected.resolve()
                    if path.is_relative_to(state_root) or state_root.is_relative_to(path):
                        raise ValueError("Strategy draft state must be separate from source and personal data")
            tunnel_drafts = TunnelDrafts(args.strategy_draft_config, state_root, portfolio_ids=gateway.portfolio_ids)
            if args.read_only_stores and tunnel_drafts.save_scope:
                raise ValueError("Read-only stores require a read-only strategy draft grant")
    except (OSError, ValueError):
        sys.stderr.write("TradeMind MCP configuration error\n")
        return 2
    server = TradeMindMCPServer(gateway, catalog=load_tool_catalog(), market_editions=market_editions,
                                tunnel_drafts=tunnel_drafts,
                                enable_krx_security_resolution=args.enable_krx_security_resolution)
    return serve_lines(server, sys.stdin, sys.stdout)


if __name__ == "__main__":
    raise SystemExit(main())
