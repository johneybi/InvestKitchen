"""Read-only product web boundary for a Windows loopback profile."""
import sqlite3

from starlette.applications import Starlette
from starlette.datastructures import MutableHeaders
from starlette.middleware import Middleware
from starlette.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from protocol.v1.runtime.research_thesis_store import ThesisError
from protocol.v1.transport.local_session_http import (
    LocalSessionHTTP, LoopbackBoundary, session_error, session_unavailable,
)


class WebResponseHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def protect(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Content-Security-Policy"] = (
                    "default-src 'none'; script-src 'self'; style-src 'self'; "
                    "connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
                )
                headers["Referrer-Policy"] = "no-referrer"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        await self.app(scope, receive, protect)


def create_local_web_app(sessions, *, port, web_dist, editions, sample=False):
    """Mount only the local session and explicitly supported product routes."""
    from protocol.v1.transport.market_edition_http import local_market_edition_routes

    local_session = LocalSessionHTTP(sessions, port)

    async def health(request):
        return JSONResponse({"status": "ok", "profile": "local-web", "port": port, "sample": sample})

    async def app_index(request):
        return FileResponse(web_dist / "index.html", media_type="text/html")

    async def app_redirect(request):
        return RedirectResponse("/app/", status_code=307)

    return Starlette(
        routes=[
            Route("/", app_redirect),
            Route("/app/", app_index),
            Mount("/app/assets", app=StaticFiles(directory=web_dist / "assets")),
            Route("/healthz", health),
            *local_session.routes(include_pages=False),
            *local_market_edition_routes(editions, local_session),
        ],
        middleware=[Middleware(WebResponseHeaders), Middleware(LoopbackBoundary, port=port)],
        exception_handlers={ThesisError: session_error, sqlite3.Error: session_unavailable},
    )
