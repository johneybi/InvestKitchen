"""Same-origin browser and desktop session endpoints for the local profile."""
from urllib.parse import parse_qs
import json

import anyio
from starlette.datastructures import Headers
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from protocol.v1.runtime.research_thesis_store import ThesisError
from protocol.v1.transport.http_common import TOKEN, body, page

API = "/api/v1/local-session"
LOGIN = "/login"


class LoopbackBoundary:
    def __init__(self, app, *, port):
        self.app = app
        self.host = f"127.0.0.1:{port}"
        self.origin = f"http://{self.host}"

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = Headers(scope=scope)
            if (headers.getlist("host") != [self.host]
                    or (scope.get("client") or ("",))[0] != "127.0.0.1"):
                await JSONResponse({"error": "invalid_host"}, 400, headers={"Cache-Control": "no-store"})(
                    scope, receive, send)
                return
            origins = headers.getlist("origin")
            if (origins or scope["method"] not in {"GET", "HEAD"}) and origins != [self.origin]:
                await JSONResponse({"error": "invalid_origin"}, 403, headers={"Cache-Control": "no-store"})(
                    scope, receive, send)
                return
        await self.app(scope, receive, send)


async def session_error(request, exc):
    return JSONResponse(exc.body, exc.status)


async def session_unavailable(request, exc):
    return JSONResponse({"error": "unavailable"}, 503)


class LocalSessionHTTP:
    def __init__(self, store, port):
        self.store = store
        self.origin = f"http://127.0.0.1:{port}"
        # Independent profiles on different ports must not replace one another's cookie.
        self.cookie = f"investkitchen_local_session_{port}"
        self.login_workers = anyio.CapacityLimiter(1)

    def _token(self, request):
        cookie = request.cookies.get(self.cookie, "")
        if request.headers.get("authorization") is not None or not TOKEN.fullmatch(cookie):
            raise ThesisError(401, "session_required")
        return cookie

    async def identity(self, request):
        return await anyio.to_thread.run_sync(self.store.identity, self._token(request))

    @staticmethod
    def _data(identity):
        session, grant = identity
        return {"subject": grant.subject, "permissions": list(grant.permissions), "csrf": session["csrf"],
                "expires_at": session["expires_at"], "absolute_expires_at": session["absolute_expiry"]}

    def _set_cookie(self, response, token, data):
        response.set_cookie(self.cookie, token, httponly=True, samesite="strict",
                            max_age=max(0, int(data["expires_at"] - self.store.clock())))
        return response

    async def login_page(self, request):
        return page("InvestKitchen 로그인",
                    '<form method="post" action="/login"><p><label>사용자 '
                    '<input name="subject" autocomplete="username" required></label></p>'
                    '<p><label>암호 <input type="password" name="password" '
                    'autocomplete="current-password" required></label></p><button>로그인</button></form>')

    async def login(self, request):
        browser = request.url.path == LOGIN
        try:
            if browser:
                form = parse_qs(await body(request, "application/x-www-form-urlencoded"),
                                strict_parsing=True, max_num_fields=2)
                if set(form) != {"subject", "password"} or any(len(value) != 1 for value in form.values()):
                    raise ValueError
                subject, password = form["subject"][0], form["password"][0]
            else:
                values = json.loads(await body(request, "application/json"))
                if not isinstance(values, dict) or set(values) != {"subject", "password"}:
                    raise ValueError
                subject, password = values["subject"], values["password"]
            if (not isinstance(subject, str) or not isinstance(password, str)
                    or not 1 <= len(subject) <= 128 or not 1 <= len(password) <= 512):
                raise ValueError
            old_token = request.cookies.get(self.cookie, "")
            token, identity = await anyio.to_thread.run_sync(
                self.store.login, subject, password, old_token if TOKEN.fullmatch(old_token) else "",
                limiter=self.login_workers,
            )
        except (ValueError, ClientDisconnect, RecursionError):
            raise ThesisError(400, "invalid_request") from None
        except ThesisError as exc:
            if browser:
                return page("로그인할 수 없음", '<p><a href="/login">로그인 화면으로</a></p>', status=exc.status)
            raise
        data = self._data(identity)
        response = RedirectResponse("/login/complete", 303) if browser else JSONResponse(data, 201)
        return self._set_cookie(response, token, data)

    async def login_complete(self, request):
        session, _ = await self.identity(request)
        return page("InvestKitchen 로그인됨", '<p><a href="/api/v1/research-theses">가설 목록</a></p>'
                    '<form method="post" action="/api/v1/local-session/logout">'
                    f'<input type="hidden" name="csrf" value="{session["csrf"]}"><button>로그아웃</button></form>')

    async def status(self, request):
        return JSONResponse(self._data(await self.identity(request)))

    async def refresh(self, request):
        token = self._token(request)
        data = self._data(await anyio.to_thread.run_sync(
            lambda: self.store.update(token, request.headers.get("x-csrf-token"), logout=False)))
        return self._set_cookie(JSONResponse(data), token, data)

    async def logout(self, request):
        token = self._token(request)
        csrf = request.headers.get("x-csrf-token")
        browser = (csrf is None
                   and request.headers.get("content-type", "").partition(";")[0] == "application/x-www-form-urlencoded")
        if browser:
            try:
                form = parse_qs(await body(request, "application/x-www-form-urlencoded"),
                                strict_parsing=True, max_num_fields=1)
                if set(form) != {"csrf"} or len(form["csrf"]) != 1:
                    raise ValueError
                csrf = form["csrf"][0]
            except (ValueError, ClientDisconnect):
                raise ThesisError(400, "invalid_request") from None
        await anyio.to_thread.run_sync(lambda: self.store.update(token, csrf, logout=True))
        response = RedirectResponse(LOGIN, 303) if browser else Response(status_code=204)
        response.delete_cookie(self.cookie, httponly=True, samesite="strict")
        return response

    def routes(self, *, include_pages=True):
        pages = [
            Route(LOGIN, self.login_page, methods=["GET"]),
            Route(LOGIN, self.login, methods=["POST"]),
            Route("/login/complete", self.login_complete, methods=["GET"]),
        ] if include_pages else []
        return [
            *pages,
            Route(API, self.status, methods=["GET"]),
            Route(API, self.login, methods=["POST"]),
            Route(API + "/refresh", self.refresh, methods=["POST"]),
            Route(API + "/logout", self.logout, methods=["POST"]),
        ]
