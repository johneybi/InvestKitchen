"""Grant-scoped JSON reads and a same-origin browser review for T31."""

from __future__ import annotations

from html import escape
import json
import re
import sqlite3
import time
from urllib.parse import parse_qs, quote, urlsplit

import anyio
from jsonschema import ValidationError
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware, get_access_token
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import ClientDisconnect
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from protocol.v1.runtime.research_thesis_store import (
    GROUPS, ThesisError, require_fields, require_id, timestamp, token_matches,
)
from protocol.v1.security.oauth_resource import (
    THESIS_ACCOUNT_WRITE_PERMISSION, THESIS_READ_PERMISSION, THESIS_WRITE_PERMISSION, THESIS_WRITE_SCOPE,
)


API = "/api/v1/research-theses"
REVIEW = "/research-thesis-review"
COOKIE = "research_thesis_session"
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,64}")
BODY_LIMIT = 65_536
BROWSER_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                              "frame-ancestors 'none'; base-uri 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def page(title, body, *, status=200):
    return HTMLResponse(
        '<!DOCTYPE html><html lang="ko"><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>'
        '<style>main{max-width:70ch;margin:2rem auto;padding:0 1rem;font:1rem/1.5 system-ui}'
        'pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f7;padding:1rem}'
        'button{font:inherit;padding:.6rem 1rem}</style>'
        f'<main><h1>{title}</h1>{body}</main></html>',
        status_code=status, headers=BROWSER_HEADERS,
    )


def display(value):
    text = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8", "backslashreplace").decode("utf-8")
    return "<pre>" + escape(text) + "</pre>"


def review_page(review_id, view, csrf):
    if view["result"] is not None:
        result = view["result"]
        href = f'{API}/{quote(result["thesis_id"], safe="")}?version={result["version"]}'
        return page("가설 변경 저장됨", display(result) + f'<p><a href="{href}">저장한 판본 열기</a></p>')
    labels = {"thesis": "연구 가설과 고정 근거", "account_context": "계좌별 전략·확인 조건·판단"}
    panels = []
    for group, change in view["changes"].items():
        state = "승인 대상" if group in view["selected_groups"] else "보류"
        panels.append(f'<section><h2>{labels[group]} · {state}</h2>'
                      f'<h3>변경 전</h3>{display(change["before"])}'
                      f'<h3>변경 후</h3>{display(change["after"])}</section>')
    form = (
        f'<form method="post" action="{REVIEW}/{escape(review_id)}">'
        f'<input type="hidden" name="csrf" value="{escape(csrf)}">'
        f'<input type="hidden" name="content_hash" value="{escape(view["content_hash"])}">'
        '<button type="submit" name="action" value="approve">선택한 변경 승인 및 저장</button></form>'
    )
    return page("연구 가설 변경 검토", f'<p>가설 {escape(view["thesis_id"])} · 기준 판본 {view["base_version"]}</p>'
                + "".join(panels) + form)


async def body(request, media_type):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != media_type:
        raise ThesisError(415, "unsupported_media_type")
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > BODY_LIMIT:
            raise ThesisError(413, "payload_too_large")
        payload.extend(chunk)
    return payload.decode("utf-8")


def query_args(request, keys):
    values = request.query_params
    if set(values) - set(keys.split()) or len(values.multi_items()) != len(values):
        raise ValueError("Unexpected search parameter")
    return values


def positive_int(value, limit):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) > limit:
        raise ValueError("Invalid number")
    return int(value)


class ResearchThesisHTTP:
    api_path = API
    session_cookie = COOKIE
    session_write_scope = THESIS_WRITE_SCOPE
    session_write_permissions = {THESIS_WRITE_PERMISSION, THESIS_ACCOUNT_WRITE_PERMISSION}
    read_permission = THESIS_READ_PERMISSION
    render_review = staticmethod(review_page)

    def __init__(self, store, config=None, *, loopback_origin=None, local_session=None):
        self.store = store
        self.config = config
        self.local_session = local_session
        if local_session is not None:
            self.origin = local_session.origin
            self.host = urlsplit(self.origin).netloc
            return
        self.origin = "https://" + urlsplit(config.resource_url).netloc
        self.secure_cookie = loopback_origin is None
        if loopback_origin:
            if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}", loopback_origin):
                raise ValueError("Only the loopback fixture can use HTTP")
            self.origin = loopback_origin
        self.host = urlsplit(self.origin).netloc

    def _bearer(self):
        token = get_access_token()
        if (token is None or token.resource != self.config.resource_url
                or token.expires_at is None or token.expires_at <= time.time()):
            raise ThesisError(401, "invalid_token")
        if not set(self.config.required_scopes) <= set(token.scopes):
            raise ThesisError(403, "insufficient_scope")
        grant = self.config.grant_for(token.subject, token.client_id)
        if grant is None:
            raise ThesisError(401, "invalid_token")
        return token, grant

    async def _session(self, request):
        if self.local_session is not None:
            return await self.local_session.identity(request)
        cookie = request.cookies.get(self.session_cookie, "")
        if not TOKEN.fullmatch(cookie):
            raise ThesisError(401, "session_required")
        session = await anyio.to_thread.run_sync(self.store.session, cookie)
        grant = self.config.grant_for(session["subject"], session["client_id"])
        if grant is None or grant.research_thesis_scope_id != session["scope"]:
            raise ThesisError(403, "forbidden")
        return session, grant

    async def _read_grant(self, request):
        if self.local_session is not None:
            _, grant = await self._session(request)
        elif request.headers.get("authorization") is not None:
            _, grant = self._bearer()
        else:
            if self.session_cookie not in request.cookies:
                raise ThesisError(401, "invalid_token")
            _, grant = await self._session(request)
        if self.read_permission not in grant.permissions:
            raise ThesisError(403, "forbidden")
        return grant

    @staticmethod
    def _writes(grant, payload):
        require_fields(payload, "base_version changes selected_groups")
        changes, selected = payload["changes"], payload["selected_groups"]
        if (not isinstance(changes, dict) or not changes.keys() <= GROUPS
                or not isinstance(selected, list) or not all(isinstance(group, str) for group in selected)):
            raise ValueError("Invalid groups")
        if "account_context" in changes:
            account = changes["account_context"]
            if not isinstance(account, dict):
                raise ValueError("Invalid account context")
            account_id = account.get("account_id")
            require_id(account_id)
            if account_id not in grant.research_thesis_account_ids:
                raise ThesisError(404, "not_found")
        for group, permission in (("thesis", THESIS_WRITE_PERMISSION),
                                  ("account_context", THESIS_ACCOUNT_WRITE_PERMISSION)):
            if group in selected and permission not in grant.permissions:
                raise ThesisError(403, "forbidden")

    def _origin(self, request):
        if request.headers.getlist("origin") != [self.origin]:
            raise ThesisError(403, "invalid_origin")

    async def start_session(self, request):
        if "origin" in request.headers:
            self._origin(request)
        token, grant = self._bearer()
        if (self.session_write_scope not in token.scopes or not self.session_write_permissions.intersection(grant.permissions)):
            raise ThesisError(403, "forbidden")
        session, csrf, expires = await anyio.to_thread.run_sync(
            self.store.start_session, token.subject, token.client_id,
            grant.research_thesis_scope_id, token.expires_at,
        )
        result = JSONResponse({"csrf": csrf, "expires_at": expires}, status_code=201)
        result.set_cookie(self.session_cookie, session, max_age=max(0, int(expires - self.store.clock())),
                          httponly=True, secure=self.secure_cookie, samesite="strict")
        return result

    async def list_theses(self, request):
        grant = await self._read_grant(request)
        args = query_args(request, "subject_id horizon from to after limit")
        for key in ("subject_id", "after"):
            if key in args:
                require_id(args[key])
        horizon = args.get("horizon")
        if horizon is not None and (not horizon.strip() or len(horizon) > 16_000):
            raise ValueError("Invalid horizon")
        start = timestamp(args["from"]) if "from" in args else None
        end = timestamp(args["to"]) if "to" in args else None
        if start and end and start > end:
            raise ValueError("Invalid time range")
        return JSONResponse(await anyio.to_thread.run_sync(
            lambda: self.store.list(grant.research_thesis_scope_id, subject_id=args.get("subject_id"),
                                    horizon=horizon, start=start, end=end, after=args.get("after", ""),
                                    limit=positive_int(args.get("limit", "30"), 100)),
        ))

    async def detail(self, request):
        grant = await self._read_grant(request)
        thesis_id = request.path_params["thesis_id"]
        require_id(thesis_id)
        args = query_args(request, "version as_of account_id")
        account_id = args.get("account_id")
        if account_id is not None and account_id not in grant.research_thesis_account_ids:
            raise ThesisError(404, "not_found")
        return JSONResponse(await anyio.to_thread.run_sync(
            lambda: self.store.detail(grant.research_thesis_scope_id, thesis_id,
                                      version=positive_int(args["version"], 2**63 - 1) if "version" in args else None,
                                      as_of=timestamp(args["as_of"]) if "as_of" in args else None,
                                      account_id=account_id),
        ))

    async def preview(self, request):
        self._origin(request)
        session, grant = await self._session(request)
        if not token_matches(request.headers.get("x-csrf-token"), session["csrf"]):
            raise ThesisError(403, "invalid_csrf")
        thesis_id = request.path_params["thesis_id"]
        require_id(thesis_id)
        proposed = json.loads(await body(request, "application/json"))
        self._writes(grant, proposed)
        view = await anyio.to_thread.run_sync(self.store.preview, session["session_key"], thesis_id, proposed)
        return JSONResponse({**view, "review_path": f'{REVIEW}/{view["review_id"]}'}, status_code=201)

    async def review(self, request):
        session, grant = await self._session(request)
        review_id = request.path_params["review_id"]
        if not TOKEN.fullmatch(review_id):
            raise ThesisError(404, "not_found")
        view = await anyio.to_thread.run_sync(self.store.review, session["session_key"], review_id)
        self._writes(grant, view["request"])
        if request.method == "GET":
            return self.render_review(review_id, view, session["csrf"])
        self._origin(request)
        form = parse_qs(await body(request, "application/x-www-form-urlencoded"),
                        keep_blank_values=True, strict_parsing=True, max_num_fields=3)
        if set(form) != {"csrf", "content_hash", "action"} or form["action"] != ["approve"]:
            raise ValueError("Explicit approval required")
        if not token_matches(form["csrf"][0], session["csrf"]):
            raise ThesisError(403, "invalid_csrf")
        result = await anyio.to_thread.run_sync(
            self.store.approve, session["session_key"], review_id, form["content_hash"][0], form["csrf"][0],
        )
        if request.headers.get("accept") == "application/json":
            return JSONResponse(result)
        return self.render_review(review_id, {**view, "result": result}, session["csrf"])

    def endpoint(self, operation, browser=False):
        async def run(request):
            try:
                if request.headers.getlist("host") != [self.host]:
                    raise ThesisError(400, "invalid_host")
                response = await operation(request)
                response.headers["Cache-Control"] = "no-store"
                return response
            except ThesisError as exc:
                status, data = exc.status, exc.body
            except (ValueError, ValidationError, OverflowError, ClientDisconnect, RecursionError):
                status, data = 400, {"error": "invalid_request"}
            except sqlite3.Error:
                status, data = 503, {"error": "unavailable"}
            if browser and request.headers.get("accept") != "application/json":
                title = "연구 가설 변경 충돌" if status == 409 else "연구 가설 변경을 처리할 수 없음"
                response = page(title, display(data), status=status)
                response.headers["Cache-Control"] = "no-store"
                return response
            headers = {"Cache-Control": "no-store"}
            if status == 401 and self.local_session is None:
                headers["WWW-Authenticate"] = 'Bearer error="invalid_token"'
            return JSONResponse(data, status_code=status, headers=headers)
        return run


    def routes(self):
        return [
            *self.session_routes(),
            Route(API, self.endpoint(self.list_theses), methods=["GET"]),
            Route(API + "/{thesis_id}", self.endpoint(self.detail), methods=["GET"]),
            Route(API + "/{thesis_id}/previews", self.endpoint(self.preview), methods=["POST"]),
            Route(REVIEW + "/{review_id}", self.endpoint(self.review, browser=True), methods=["GET", "POST"]),
        ]

    def session_routes(self):
        if self.local_session is not None:
            return []
        return [Route(self.api_path + "/session", self.endpoint(self.start_session), methods=["POST"])]


def create_research_thesis_app(store, verifier, *, loopback_origin, extra_routes=()):
    """Run the same T31 routes in isolation for the Windows synthetic fixture."""
    surface = ResearchThesisHTTP(store, verifier.config, loopback_origin=loopback_origin)
    return Starlette(routes=[*surface.routes(), *extra_routes], middleware=[
        Middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"]),
        Middleware(AuthenticationMiddleware, backend=BearerAuthBackend(verifier)),
        Middleware(AuthContextMiddleware),
    ])
