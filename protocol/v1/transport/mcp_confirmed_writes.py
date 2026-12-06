"""OAuth-bound native writes with a separate authenticated human review.

MCP annotations and model-supplied confirmation strings are not proof of human
approval. The browser authenticates independently through a loopback Authelia
CookieSession check. No bearer token or caller-supplied identity header is sent
to that check. Pending approvals are bounded, process-local and single-use.
"""
from __future__ import annotations

import copy
import hashlib
import html
import http.client
import json
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal
from urllib.parse import parse_qs, quote, urlsplit

import anyio
from jsonschema import Draft202012Validator, ValidationError
from mcp.server.auth.provider import AccessToken
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from protocol.v1.runtime.strategy_draft import (
    ACTION as SAVE_DRAFT, READ_PERMISSION as READ_DRAFT_PERMISSION, StrategyDraftRejected, StrategyDraftService,
)
from protocol.v1.runtime.private_research import READ_BRIEF, READ_OBSERVATION, WRITE_ACTIONS, PrivateResearchRejected
from protocol.v1.security.oauth_resource import OAuthResourceConfig, READ_SCOPE, StrategyDraftAccountScope
from protocol.v1.runtime.advisory_plan_update import DEFAULT_PLAN_PREVIEW_TTL_SECONDS, MAX_PLAN_PREVIEW_TTL_SECONDS
from protocol.v1.transport.mcp_read_surface import ReadSurfaceError
from protocol.v1.transport.private_research_tools import APPLY_PRIVATE, PREVIEW_PRIVATE, PRIVATE_WRITE_TOOLS
from protocol.v1.transport.stdio_rpc import LocalToolRouter
from protocol.v1.transport.strategy_draft_tools import APPLY_DRAFT, DRAFT_TOOLS, PREVIEW_DRAFT

if TYPE_CHECKING:
    from protocol.v1.deployment.strategy_draft_tunnel import TunnelDrafts


WRITE_SCOPE = "investkitchen.write"
WRITE_TOOLS = {
    "preview_knowledge_update": ("knowledge.commit", "apply_knowledge_update"),
    "preview_portfolio_update": ("portfolio.update", "apply_portfolio_update"),
    "preview_plan_update": ("plan.update", "apply_plan_update"),
    PREVIEW_DRAFT: (SAVE_DRAFT, APPLY_DRAFT),
    PREVIEW_PRIVATE: (None, APPLY_PRIVATE),
}
APPLY_TOOLS = {apply: preview for preview, (_, apply) in WRITE_TOOLS.items()}
DIRECT_WRITE_TOOLS = {"register_knowledge"}
UPDATE_TOOLS = WRITE_TOOLS.keys() | DIRECT_WRITE_TOOLS
RECORD_ACTIONS = {SAVE_DRAFT, *WRITE_ACTIONS.values()}
RECORD_TOOLS = {**DRAFT_TOOLS, **PRIVATE_WRITE_TOOLS}
RECORD_APPLY = {APPLY_DRAFT, APPLY_PRIVATE}
COOKIE = "__Host-investkitchen-review"


class WriteGrant(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    subject: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    browser_username: str = Field(min_length=1, max_length=256)
    permissions: tuple[Literal["knowledge.commit", "portfolio.update", "plan.update", "strategy_draft.save",
                               "private_briefing.save", "observation_condition.save"], ...] = Field(min_length=1)
    portfolio_scope: tuple[str, ...] = ()
    strategy_draft_account_scope: tuple[StrategyDraftAccountScope, ...] = ()
    private_research_account_scope: tuple[StrategyDraftAccountScope, ...] = ()
    expires_at: datetime
    knowledge_registration: Literal["browser_review", "append_only"] = "browser_review"

    @field_validator("expires_at")
    @classmethod
    def zoned_expiry(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("Write grant expiry requires a timezone")
        return value

    @model_validator(mode="after")
    def bounded_grant(self):
        if (len(set(self.permissions)) != len(self.permissions)
                or len(set(self.portfolio_scope)) != len(self.portfolio_scope)
                or any(not value.strip() for value in self.portfolio_scope)
                or self.browser_username != self.browser_username.strip()):
            raise ValueError("Invalid write grant")
        if {"portfolio.update", "plan.update"} & set(self.permissions) and not self.portfolio_scope:
            raise ValueError("Portfolio writes require an explicit scope")
        scope = self.strategy_draft_account_scope
        if (bool(scope) != (SAVE_DRAFT in self.permissions) or len(set(scope)) != len(scope)
                or any(row.portfolio_id not in self.portfolio_scope for row in scope)):
            raise ValueError("Strategy draft writes require explicit portfolio/account pairs")
        scope = self.private_research_account_scope
        if (bool(scope) != bool(set(WRITE_ACTIONS.values()).intersection(self.permissions))
                or len(set(scope)) != len(scope) or any(row.portfolio_id not in self.portfolio_scope for row in scope)):
            raise ValueError("Private research writes require explicit portfolio/account pairs")
        return self

    @property
    def identity(self) -> tuple[str, str]:
        return self.subject, self.client_id


class ConfirmedWriteConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    authelia_authz_url: str
    authelia_cookie_name: str = Field(default="authelia_session", pattern=r"^[A-Za-z0-9_-]{1,64}$")
    approval_mode: Literal["approve_then_apply", "approve_and_apply"] = "approve_then_apply"
    plan_preview_ttl_seconds: int = Field(default=DEFAULT_PLAN_PREVIEW_TTL_SECONDS, strict=True,
                                          ge=60, le=MAX_PLAN_PREVIEW_TTL_SECONDS)
    grants: tuple[WriteGrant, ...] = Field(min_length=1)

    @field_validator("authelia_authz_url")
    @classmethod
    def loopback_authz(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1"}
                or not parsed.port or parsed.path != "/api/authz/forward-auth"
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("Approval authentication must use the loopback forward-auth endpoint")
        return value

    @model_validator(mode="after")
    def unique_identities(self):
        if len({g.identity for g in self.grants}) != len(self.grants):
            raise ValueError("Duplicate write identity")
        return self

    def validate_read_grants(self, resource: OAuthResourceConfig) -> None:
        for grant in self.grants:
            read = resource.grant_for(*grant.identity)
            if read is None or not set(grant.portfolio_scope).issubset(read.portfolio_scope):
                raise ValueError("Writes must remain inside the corresponding read grant")
            for permission, required in [("knowledge.commit", "knowledge.read"),
                                         ("portfolio.update", "portfolio.read"), ("plan.update", "plan.read"),
                                         (SAVE_DRAFT, READ_DRAFT_PERMISSION),
                                         (WRITE_ACTIONS["briefing"], READ_BRIEF),
                                         (WRITE_ACTIONS["observation"], READ_OBSERVATION)]:
                if permission in grant.permissions and required not in read.permissions:
                    raise ValueError("Writes require the corresponding read permission")
            if not set(grant.strategy_draft_account_scope).issubset(read.strategy_draft_account_scope):
                raise ValueError("Draft writes must remain inside the corresponding account read scope")
            if not set(grant.private_research_account_scope).issubset(read.private_research_account_scope):
                raise ValueError("Private research writes must remain inside the corresponding account read scope")


class AutheliaBrowserIdentity:
    """Validate only a browser CookieSession against a fixed trusted service."""

    def __init__(self, config: ConfirmedWriteConfig, origin: str):
        self.config = config
        self.origin = origin

    def __call__(self, request: Request) -> str | None:
        cookie = request.cookies.get(self.config.authelia_cookie_name)
        if not cookie:
            return None
        if len(cookie) > 16384 or any(ch in cookie for ch in "\r\n;"):
            return None
        endpoint = urlsplit(self.config.authelia_authz_url)
        conn = http.client.HTTPConnection(endpoint.hostname, endpoint.port, timeout=5)
        try:
            conn.request("GET", endpoint.path, headers={
                "Cookie": self.config.authelia_cookie_name + "=" + cookie,
                "X-Forwarded-Method": request.method,
                "X-Forwarded-Proto": "https",
                "X-Forwarded-Host": urlsplit(self.origin).netloc,
                "X-Forwarded-URI": request.url.path,
                "X-Forwarded-For": "127.0.0.1",
            })
            response = conn.getresponse()
            username = response.getheader("Remote-User", "")
            if response.status == 200 and username and len(username) <= 256:
                return username
            if response.status in {200, 302, 303, 401, 403}:
                return None
            raise ReadSurfaceError("Approval authentication unavailable")
        except (OSError, http.client.HTTPException):
            raise ReadSurfaceError("Approval authentication unavailable") from None
        finally:
            conn.close()


class ConfirmedWriteSurface:
    def __init__(self, resource: OAuthResourceConfig, config: ConfirmedWriteConfig,
                 gateway_factory: Callable[[WriteGrant], Any], *, audit_root: Path,
                 browser_identity: Callable[[Request], str | None] | None = None,
                 strategy_draft_factory: Callable[[WriteGrant], StrategyDraftService] | None = None,
                 private_research_factory: Callable | None = None,
                 tunnel_drafts: TunnelDrafts | None = None,
                 clock: Callable[[], float] = time.time, max_pending: int = 100):
        config.validate_read_grants(resource)
        if max_pending < 1:
            raise ValueError("Pending review capacity must be positive")
        self.resource = resource
        self.config = config
        self.origin = "https://" + urlsplit(resource.resource_url).netloc
        if tunnel_drafts is not None and tunnel_drafts.approval_origin != self.origin:
            raise ValueError("Tunnel drafts must use this authenticated browser origin")
        self.tunnel_drafts = tunnel_drafts
        self.clock = clock
        self.max_pending = max_pending
        self.audit_root = audit_root
        self.browser_identity = browser_identity or AutheliaBrowserIdentity(config, self.origin)
        self.lock = threading.RLock()
        self.pending: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.backends = {}
        self.record_writers = {}
        for grant in config.grants:
            gateway = gateway_factory(grant)
            if set(grant.permissions) - RECORD_ACTIONS and (gateway.connector_review is None or gateway.connector_discard is None):
                raise ValueError("Write backend must support exact review and expiry cleanup")
            self.backends[grant.identity] = (gateway, LocalToolRouter(gateway))
            writers = self.record_writers[grant.identity] = {}
            if SAVE_DRAFT in grant.permissions:
                if strategy_draft_factory is None:
                    raise ValueError("Strategy draft write grant requires a configured store")
                writers[APPLY_DRAFT] = strategy_draft_factory(grant)
            if set(WRITE_ACTIONS.values()).intersection(grant.permissions):
                if private_research_factory is None:
                    raise ValueError("Private research write grant requires a configured store")
                writers[APPLY_PRIVATE] = private_research_factory(grant)

    def grant(self, token: AccessToken | None) -> WriteGrant:
        if (token is None or token.resource != self.resource.resource_url
                or not {READ_SCOPE, WRITE_SCOPE}.issubset(token.scopes)
                or token.expires_at is None or token.expires_at <= self.clock()):
            raise ReadSurfaceError("Write authorization required")
        for grant in self.config.grants:
            if grant.identity == (token.subject, token.client_id) and grant.expires_at.timestamp() > self.clock():
                return grant
        raise ReadSurfaceError("Write authorization required")

    def authorization_status(self, token: AccessToken | None) -> dict[str, Any]:
        if (token is None or token.resource != self.resource.resource_url or READ_SCOPE not in token.scopes
                or token.expires_at is None or token.expires_at <= self.clock()
                or self.resource.grant_for(token.subject, token.client_id) is None):
            raise ReadSurfaceError("Authentication required")
        grant = next((item for item in self.config.grants if item.identity == (token.subject, token.client_id)), None)
        if grant is None:
            return {"status": "not_granted"}
        expires = grant.expires_at.isoformat()
        if grant.expires_at.timestamp() <= self.clock():
            return {"status": "grant_expired", "expires_at": expires}
        if WRITE_SCOPE not in token.scopes:
            return {"status": "oauth_scope_missing", "required_scope": WRITE_SCOPE}
        return {"status": "available" if self.names(grant) else "backend_unavailable",
                "approval_mode": self.config.approval_mode, "knowledge_registration": grant.knowledge_registration,
                "expires_at": expires}

    def names(self, grant: WriteGrant) -> set[str]:
        _, router = self.backends[grant.identity]
        names = set()
        ready = router.available_tool_names()
        for preview, (permission, apply) in WRITE_TOOLS.items():
            if permission in grant.permissions and {preview, apply}.issubset(ready):
                names.update([preview, apply])
        for apply in self.record_writers[grant.identity]:
            names.update([APPLY_TOOLS[apply], apply])
        if (grant.knowledge_registration == "append_only" and "knowledge.commit" in grant.permissions
                and "register_knowledge" in ready):
            names.add("register_knowledge")
        return names

    def list_tools(self, token: AccessToken | None) -> list[dict[str, Any]]:
        try:
            grant = self.grant(token)
        except ReadSurfaceError:
            return []
        _, router = self.backends[grant.identity]
        return [{"name": name,
                 "description": (RECORD_TOOLS.get(name) or router.tools[name])["description"] + self._approval_guidance(name),
                 "inputSchema": copy.deepcopy(self._input_schema(router, name)),
                 "annotations": {"readOnlyHint": name in WRITE_TOOLS,
                                 "destructiveHint": name in APPLY_TOOLS,
                                 "idempotentHint": False, "openWorldHint": False}}
                for name in sorted(self.names(grant))]

    def _approval_guidance(self, name):
        if name in DIRECT_WRITE_TOOLS:
            return " This append-only action requires the standing server grant."
        if (self.config.approval_mode == "approve_and_apply"
                and name not in RECORD_TOOLS):
            if name in WRITE_TOOLS:
                return " The user reviews approval_url and the browser applies the exact approved change."
            return " After browser approval, this returns the stored result without applying the change again."
        return " Requires independent authenticated browser approval before the exact change can be applied."

    @staticmethod
    def _input_schema(router, name):
        if name in RECORD_TOOLS:
            return RECORD_TOOLS[name]["inputSchema"]
        return router.tools[name]["input_schema"]

    def _discard(self, pending):
        if pending["apply"] in RECORD_APPLY:
            pending.pop("receipt", None)
        else:
            self.backends[pending["identity"]][0].connector_discard(pending["preview_id"])

    def _prune(self):
        for ticket, pending in list(self.pending.items()):
            if pending.get("receipt_expires", pending["expires"]) <= self.clock():
                if "result" not in pending:
                    self._discard(pending)
                del self.pending[ticket]
        for sid, session in list(self.sessions.items()):
            if session["expires"] <= self.clock():
                del self.sessions[sid]

    def call_tool(self, token: AccessToken | None, name: str, arguments: dict[str, Any]) -> Any:
        with self.lock:
            self._prune()
            grant = self.grant(token)
            if name not in self.names(grant):
                raise ReadSurfaceError("Unknown or unavailable write tool")
            gateway, router = self.backends[grant.identity]
            try:
                Draft202012Validator(self._input_schema(router, name)).validate(arguments)
            except ValidationError:
                raise ReadSurfaceError("Invalid tool arguments") from None
            arguments = copy.deepcopy(arguments)
            if name in DIRECT_WRITE_TOOLS:
                return router.call_tool(name, arguments)
            if name in WRITE_TOOLS:
                apply = WRITE_TOOLS[name][1]
                writer = self.record_writers[grant.identity].get(apply)
                if len(self.pending) >= self.max_pending:
                    raise ReadSurfaceError("Pending review limit reached")
                if name in {"preview_portfolio_update", "preview_plan_update"} and arguments["update"]["portfolio_id"] not in grant.portfolio_scope:
                    raise ReadSurfaceError("Requested portfolio is not authorized")
                if writer is not None:
                    try:
                        result = writer.preview(arguments["update"])
                    except StrategyDraftRejected as exc:
                        return {"status": "blocked", "error_code": exc.code}
                    except PrivateResearchRejected as exc:
                        return {"status": "blocked", "error_code": str(exc)}
                    except (OSError, sqlite3.Error):
                        if name != PREVIEW_PRIVATE:
                            raise
                        return {"status": "unavailable", "error_code": "private_research_store_unavailable"}
                else:
                    result = router.call_tool(name, arguments)
                if result.get("status") != "review_required":
                    return result
                preview_id = result["preview_id"]
                try:
                    review = result if writer is not None else gateway.connector_review(preview_id)
                except Exception:
                    gateway.connector_discard(preview_id)
                    raise ReadSurfaceError("Exact write review unavailable") from None
                ticket = secrets.token_urlsafe(32)
                expires = min(self.clock() + 300, grant.expires_at.timestamp())
                if writer is not None:
                    expires = min(expires, datetime.fromisoformat(review["expires_at"]["value"]).timestamp())
                    if name == PREVIEW_PRIVATE:
                        expires = min(expires, token.expires_at)
                elif name == "preview_plan_update":
                    try:
                        canonical_expiry = datetime.fromisoformat(review["candidate"]["expires_at"]["value"].replace("Z", "+00:00"))
                        if canonical_expiry.tzinfo is None:
                            raise ValueError
                        expires = min(self.clock() + self.config.plan_preview_ttl_seconds,
                                      canonical_expiry.timestamp(), grant.expires_at.timestamp())
                        if expires <= self.clock():
                            raise ValueError
                    except (KeyError, TypeError, ValueError, AttributeError):
                        gateway.connector_discard(preview_id)
                        raise ReadSurfaceError("Exact write review expiry unavailable") from None
                approval_mode = "approve_then_apply" if writer is not None else self.config.approval_mode
                self.pending[ticket] = {
                    "identity": grant.identity, "preview_id": preview_id,
                    "apply": apply, "confirmation": result["confirmation"],
                    "review": copy.deepcopy(review) if writer is not None else review,
                    "approval_mode": approval_mode,
                    "recovery": copy.deepcopy(result.get("recovery")),
                    "expires": expires,
                    "state": "awaiting_approval", "browser_session": None,
                }
                return {**result, "approval_url": self.origin + "/approve/" + ticket,
                        "approval_state": "awaiting_authenticated_browser_approval",
                        "approval_requirement": {"method": "separate_authenticated_browser_review",
                                                 "approval_url_required": True,
                                                 **({"on_approval": "apply_exact_change"}
                                                    if approval_mode == "approve_and_apply" else {}),
                                                 "model_may_approve": False}}
            pending = next((p for p in self.pending.values() if not p.get("tunnel_draft") and p["identity"] == grant.identity
                            and p["preview_id"] == arguments["preview_id"] and p["apply"] == name), None)
            if pending is None:
                raise ReadSurfaceError("Preview not found or expired")
            if not secrets.compare_digest(arguments["confirmation"], pending["confirmation"]):
                raise ReadSurfaceError("Confirmation mismatch")
            if pending.get("approval_mode") == "approve_and_apply" and "result" in pending:
                return {**copy.deepcopy(pending["result"]), "retrieved_from_browser_result": True}
            if pending["state"] != "approved":
                raise ReadSurfaceError("Authenticated browser approval required")
            pending["state"] = "consumed"
            try:
                writer = self.record_writers[grant.identity].get(name)
                if writer is not None:
                    try:
                        result = writer.apply(pending["review"], pending.get("receipt"))
                    except StrategyDraftRejected as exc:
                        result = {"status": "blocked", "error_code": exc.code}
                    except PrivateResearchRejected as exc:
                        result = {"status": "blocked", "error_code": str(exc)}
                    except (OSError, sqlite3.Error):
                        if name != APPLY_PRIVATE:
                            raise
                        result = {"status": "unavailable", "error_code": "private_research_store_unavailable"}
                else:
                    result = router.call_tool(name, arguments)
                pending["state"] = "applied" if result.get("status") in {"applied", "already_saved"} else "failed"
                return result
            finally:
                self._discard(pending)

    def _apply_in_browser(self, pending):
        _, router = self.backends[pending["identity"]]
        pending["state"] = "consumed"
        try:
            result = router.call_tool(pending["apply"], {"preview_id": pending["preview_id"],
                                                        "confirmation": pending["confirmation"]})
            pending["state"] = "applied" if result.get("status") == "applied" else "failed"
        except Exception:
            pending["state"] = "outcome_unknown"
            result = {"status": "outcome_unknown", "preview_id": pending["preview_id"],
                      "retry_apply_safe": False, "recovery": copy.deepcopy(pending["recovery"])}
        pending["result"] = copy.deepcopy(result)
        pending["receipt_expires"] = self.clock() + 600
        try:
            self._discard(pending)
        except Exception:
            # Pending approval was consumed before applying the change.
            pass
        return self._browser_result(pending)

    def _browser_result(self, pending):
        result = pending["result"]
        if pending["state"] == "applied":
            message = ("저장했고 재조회로 확인했습니다." if result.get("read_back", {}).get("matches") is True
                       else "저장은 적용됐습니다. 재조회 검증은 아직 완료되지 않았습니다.")
        elif pending["state"] == "outcome_unknown":
            message = "적용 여부를 확정할 수 없습니다. 같은 변경을 다시 적용하지 말고 정본 조회로 확인하세요."
        else:
            message = "변경이 적용되지 않았거나 차단됐습니다. 현재 상태와 결과를 확인하세요."
        return self._html("<p>" + message + "</p><p>대화에서 결과 확인을 요청할 수 있습니다.</p>")

    def _audit(self, ticket: str, pending: dict[str, Any], username: str, decision: str):
        self.audit_root.mkdir(mode=0o700, parents=True, exist_ok=True)
        row = {"event": "authenticated_browser_" + decision,
               "subject": pending["identity"][0], "client_id": pending["identity"][1],
               "browser_username": username, "preview_id": pending["preview_id"],
               "review_digest": hashlib.sha256(json.dumps(pending["review"], sort_keys=True).encode()).hexdigest(),
               "interaction_ref": hashlib.sha256(ticket.encode()).hexdigest(), "at": self.clock()}
        fd = os.open(self.audit_root / "browser-confirmations.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            data = (json.dumps(row, ensure_ascii=False) + "\n").encode()
            with os.fdopen(fd, "ab") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
        except Exception:
            raise ReadSurfaceError("Approval evidence could not be recorded") from None
        return row["interaction_ref"]

    def _browser_pending(self, ticket, username):
        pending = self.pending.get(ticket)
        if pending is not None and not pending.get("tunnel_draft"):
            grant = next((g for g in self.config.grants if g.identity == pending["identity"]), None)
            if grant is None or username != grant.browser_username or grant.expires_at.timestamp() <= self.clock():
                return None
            return pending
        if self.tunnel_drafts is None or username != self.tunnel_drafts.browser_username:
            return None
        review = self.tunnel_drafts.browser_review(ticket)
        if review is None:
            return None
        if pending is None and len(self.pending) >= self.max_pending:
            raise ReadSurfaceError("Pending review limit reached")
        draft, expires, state = review
        pending = {"identity": self.tunnel_drafts.identity, "preview_id": draft["preview_id"],
                   "apply": APPLY_DRAFT, "tunnel_draft": True, "review": draft, "expires": expires, "state": state,
                   "browser_session": pending["browser_session"] if pending else None}
        self.pending[ticket] = pending
        return pending

    @staticmethod
    def _html(body: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse('<!doctype html><html lang="ko"><meta charset="utf-8">'
                            '<meta name="viewport" content="width=device-width,initial-scale=1">'
                            '<title>InvestKitchen 변경 승인</title><style>'
                            'body{font:16px/1.6 system-ui;max-width:900px;margin:40px auto;padding:0 20px}'
                            'pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f7;padding:20px}'
                            'button{font:inherit;padding:12px 18px;margin:8px;cursor:pointer}'
                            '</style><h1>InvestKitchen 변경 승인</h1>' + body + '</html>', status_code=status,
                            # no-referrer makes native form POSTs send Origin: null,
                            # which correctly fails the strict same-origin check.
                            # Keep the review URL private across origins while
                            # allowing its own form to carry the expected Origin.
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
                                     "X-Content-Type-Options": "nosniff",
                                     "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})

    async def browser_review(self, request: Request) -> Response:
        if request.headers.get("host") != urlsplit(self.origin).netloc:
            return self._html("요청 주소를 확인하세요.", 400)
        try:
            username = await anyio.to_thread.run_sync(self.browser_identity, request)
        except Exception:
            return self._html("인증 서비스를 확인할 수 없습니다. 변경은 승인되지 않았습니다.", 503)
        ticket = request.path_params["ticket"]
        if username is None:
            if request.method == "POST":
                return self._html("로그인 후 변경 내용을 다시 확인하세요.", 401)
            return RedirectResponse(self.origin + "/?rd=" + quote(self.origin + "/approve/" + ticket, safe=""),
                                    status_code=303, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
        form = None
        if request.method == "POST":
            if request.headers.get("origin") != self.origin or request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
                return self._html("승인 요청을 확인할 수 없습니다.", 403)
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 4096:
                    return self._html("승인 요청이 너무 큽니다.", 413)
            try:
                form = parse_qs(body.decode(), max_num_fields=4, strict_parsing=True)
            except (ValueError, UnicodeError):
                return self._html("올바르지 않은 승인 요청입니다.", 400)
        return await anyio.to_thread.run_sync(self._browser_review_locked, request, username, ticket, form)

    def _browser_review_locked(self, request, username, ticket, form):
        with self.lock:
            self._prune()
            try:
                pending = self._browser_pending(ticket, username)
            except Exception:
                return self._html("승인 요청을 읽을 수 없습니다.", 503)
            if pending is None:
                return self._html("요청을 찾을 수 없거나 접근 권한이 없습니다.", 404)
            client = "대화" if pending["apply"] in RECORD_APPLY else "Gemini"
            if pending["state"] != "awaiting_approval":
                if pending.get("approval_mode") == "approve_and_apply" and "result" in pending:
                    return self._browser_result(pending)
                return self._html("이 요청은 이미 처리됐습니다. " + client + "에서 현재 결과를 확인하세요.", 409)
            sid = request.cookies.get(COOKIE, "")
            session = self.sessions.get(sid)
            if request.method == "POST":
                if (session is None or session["username"] != username or pending["browser_session"] != sid
                        or set(form or {}) != {"csrf", "decision"}
                        or len(form["csrf"]) != 1 or len(form["decision"]) != 1
                        or not secrets.compare_digest(form["csrf"][0], session["csrf"])
                        or form["decision"][0] not in {"approve", "reject"}):
                    return self._html("승인 세션을 확인할 수 없습니다. 페이지를 다시 여세요.", 403)
                decision = form["decision"][0]
                try:
                    interaction_ref = self._audit(ticket, pending, username, decision)
                    if pending.get("tunnel_draft"):
                        self.tunnel_drafts.browser_decide(ticket, pending["review"], username=username, decision=decision,
                                                         interaction_ref="browser-review:" + interaction_ref)
                    elif decision == "approve" and pending["apply"] in RECORD_APPLY:
                        pending["receipt"] = self.record_writers[pending["identity"]][pending["apply"]].approve(
                            pending["review"], interaction_ref="browser-review:" + interaction_ref,
                        )
                except Exception:
                    return self._html("승인 기록을 저장하지 못했습니다. 변경은 승인되지 않았습니다.", 503)
                pending["state"] = "approved" if decision == "approve" else "rejected"
                if decision == "reject":
                    self._discard(pending)
                    return self._html("변경을 거절했습니다. 저장하지 않았습니다.")
                if pending["apply"] == APPLY_DRAFT:
                    return self._html("<p>전략 초안을 승인했습니다. 대화에서 이 미리보기를 적용하면 저장됩니다.</p>")
                if pending["apply"] == APPLY_PRIVATE:
                    return self._html("<p>개인 기록을 승인했습니다. 대화에서 이 미리보기를 적용하면 저장됩니다.</p>")
                if pending.get("approval_mode") == "approve_and_apply":
                    return self._apply_in_browser(pending)
                return self._html("<p>변경을 승인했습니다. 아직 저장하지 않았습니다.</p><p>Gemini 대화로 돌아가 이 미리보기의 적용을 요청하세요.</p>")
            if session is None or session["username"] != username:
                if len(self.sessions) >= self.max_pending * 2:
                    return self._html("승인 세션이 많습니다. 잠시 후 다시 시도하세요.", 503)
                sid = secrets.token_urlsafe(32)
                session = {"username": username, "csrf": secrets.token_urlsafe(32), "expires": self.clock() + 300}
                self.sessions[sid] = session
            pending["browser_session"] = sid
            review = html.escape(json.dumps(pending["review"], ensure_ascii=False, indent=2))
            label = {"apply_knowledge_update": "Knowledge 저장·수정", "apply_portfolio_update": "포트폴리오 관측 정보 갱신",
                     "apply_plan_update": "조건부 Plan 생성·교체·종료", APPLY_DRAFT: "개인 전략 초안 저장",
                     APPLY_PRIVATE: "비공개 전략 브리핑·개인 관찰 조건 저장"}[pending["apply"]]
            automatic = pending.get("approval_mode") == "approve_and_apply"
            notice = ("확인 버튼을 누르면 아래 변경을 승인하고 저장합니다." if automatic
                      else "승인 후 " + client + "에서 적용해야 저장됩니다.")
            response = self._html('<p>' + label + '</p><p>아래 변경 내용과 대상을 확인하세요. ' + notice + '</p>'
                                  '<pre>' + review + '</pre><form method="post"><input type="hidden" name="csrf" value="'
                                  + html.escape(session["csrf"], quote=True) + '"><button name="decision" value="approve">'
                                  + ('이 변경 승인하고 저장' if automatic else '이 변경 승인') + '</button>'
                                  '<button name="decision" value="reject">거절</button></form>')
            response.set_cookie(COOKIE, sid, max_age=300, secure=True, httponly=True, samesite="strict", path="/")
            return response

    def routes(self) -> list[Route]:
        return [Route("/approve/{ticket}", self.browser_review, methods=["GET", "POST"])]
