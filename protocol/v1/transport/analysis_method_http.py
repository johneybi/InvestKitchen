"""Authenticated analysis-method reads and explicit changes."""
import json
from urllib.parse import quote
from html import escape

import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from protocol.v1.runtime.research_thesis_store import ThesisError, require_id, timestamp, token_matches
from protocol.v1.security.oauth_resource import METHOD_READ_PERMISSION, METHOD_WRITE_PERMISSION, METHOD_WRITE_SCOPE
from protocol.v1.transport.research_thesis_http import ResearchThesisHTTP, body, display, page, positive_int, query_args

API = "/api/v1/analysis-methods"
REVIEW = "/analysis-method-review"


class AnalysisMethodHTTP(ResearchThesisHTTP):
    session_cookie = "analysis_method_session"
    session_write_scope = METHOD_WRITE_SCOPE
    session_write_permissions = {METHOD_WRITE_PERMISSION}
    read_permission = METHOD_READ_PERMISSION

    @staticmethod
    def _writes(grant, payload):
        if METHOD_WRITE_PERMISSION not in grant.permissions:
            raise ThesisError(403, "forbidden")

    async def list_methods(self, request):
        grant = await self._read_grant(request)
        args = query_args(request, "as_of after limit")
        after = args.get("after", "")
        if "after" in args:
            require_id(after)
        as_of = timestamp(args["as_of"]) if "as_of" in args else self.store.now()
        limit = positive_int(args.get("limit", "20"), 50)
        result = await anyio.to_thread.run_sync(lambda: self.store.methods(
            grant.research_thesis_scope_id, as_of=as_of, after=after, limit=limit,
        ))
        return JSONResponse(result)

    async def detail(self, request):
        grant = await self._read_grant(request)
        method_id = request.path_params["method_id"]
        require_id(method_id)
        args = query_args(request, "as_of version")
        version = positive_int(args["version"], 2**53 - 1) if "version" in args else None
        as_of = timestamp(args["as_of"]) if "as_of" in args else self.store.now()
        result = await anyio.to_thread.run_sync(lambda: self.store.method(
            grant.research_thesis_scope_id, method_id, version=version, as_of=as_of,
        ))
        return JSONResponse(result)

    async def preview(self, request):
        self._origin(request)
        session, grant = await self._session(request)
        self._writes(grant, None)
        if not token_matches(request.headers.get("x-csrf-token"), session["csrf"]):
            raise ThesisError(403, "invalid_csrf")
        method_id = request.path_params["method_id"]
        require_id(method_id)
        proposal = json.loads(await body(request, "application/json"))
        view = await anyio.to_thread.run_sync(self.store.preview, session["session_key"], method_id, proposal)
        return JSONResponse({**view, "review_path": f'{REVIEW}/{view["review_id"]}'}, status_code=201)

    @staticmethod
    def render_review(review_id, view, csrf):
        if view["result"] is not None:
            result = view["result"]
            href = f'{API}/{quote(result["method_id"], safe="")}?version={result["version"]}'
            return page("분석법 변경 저장됨", display(result) + f'<p><a href="{href}">저장한 판본 열기</a></p>')
        form = (f'<form method="post" action="{REVIEW}/{escape(review_id)}">'
                f'<input type="hidden" name="csrf" value="{escape(csrf)}">'
                f'<input type="hidden" name="content_hash" value="{escape(view["content_hash"])}">'
                '<button type="submit" name="action" value="approve">변경 확인 및 저장</button></form>')
        return page("분석법 변경 검토", display(view["proposed"]) + form)

    def routes(self):
        return [
            Route(API, self.endpoint(self.list_methods), methods=["GET"]),
            Route(API + "/session", self.endpoint(self.start_session), methods=["POST"]),
            Route(API + "/{method_id}", self.endpoint(self.detail), methods=["GET"]),
            Route(API + "/{method_id}/previews", self.endpoint(self.preview), methods=["POST"]),
            Route(REVIEW + "/{review_id}", self.endpoint(self.review, browser=True), methods=["GET", "POST"]),
        ]
