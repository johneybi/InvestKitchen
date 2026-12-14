"""Same-origin preview, decision and result routes for native web domains."""
import re

import anyio
from starlette.requests import ClientDisconnect
from starlette.responses import JSONResponse
from starlette.routing import Route

from protocol.v1.runtime.market_edition_store import decode_object
from protocol.v1.runtime.research_thesis_store import ThesisError, token_matches
from protocol.v1.runtime.web_market_import import MAX_FILE
from protocol.v1.transport.http_common import BODY_LIMIT, TOKEN

HASH = re.compile(r"[0-9a-f]{64}")


async def read_json(request, limit=BODY_LIMIT):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        raise ThesisError(415, "unsupported_media_type")
    raw = bytearray()
    try:
        async for chunk in request.stream():
            if len(raw) + len(chunk) > limit:
                raise ThesisError(413, "payload_too_large")
            raw.extend(chunk)
        return decode_object(raw)
    except (ValueError, ClientDisconnect, RecursionError):
        raise ThesisError(400, "invalid_request") from None


def review_routes(store, local_session):
    def identity(request, *, write):
        token = local_session._token(request)
        csrf = request.headers.getlist("x-csrf-token")

        def verify():
            session, grant = local_session.store.identity(token)
            if write and (len(csrf) != 1 or not token_matches(csrf[0], session["csrf"])):
                raise ThesisError(403, "invalid_csrf")
            return session, grant

        return verify

    def request_id(request):
        value = request.path_params["request_id"]
        if not TOKEN.fullmatch(value):
            raise ThesisError(404, "review_not_found")
        return value

    async def preview(request):
        domain = request.path_params["domain"]
        auth = identity(request, write=True)
        await anyio.to_thread.run_sync(auth)
        values = await read_json(request, MAX_FILE if domain == "market-import" else BODY_LIMIT)
        if set(values) != {"target", "values"} or not isinstance(values["target"], str) or len(values["target"]) > 321:
            raise ThesisError(400, "invalid_request")
        try:
            result = await anyio.to_thread.run_sync(store.preview, auth, domain, values["target"], values["values"])
        except (ValueError, TypeError, RecursionError):
            raise ThesisError(400, "invalid_review_input") from None
        return JSONResponse(result, 201)

    async def decide(request):
        key = request_id(request)
        auth = identity(request, write=True)
        values = await read_json(request)
        if (set(values) != {"action", "content_hash", "request_id"} or values["request_id"] != key
                or values["action"] not in ("approve", "cancel")
                or not isinstance(values["content_hash"], str) or not HASH.fullmatch(values["content_hash"])):
            raise ThesisError(400, "invalid_request")
        result = await anyio.to_thread.run_sync(store.decide, auth, key, values["action"], values["content_hash"])
        return JSONResponse(result)

    async def result(request):
        data = await anyio.to_thread.run_sync(store.result, identity(request, write=False), request_id(request))
        return JSONResponse(data)

    return [Route("/api/v1/{domain}/previews", preview, methods=["POST"]),
            Route("/api/v1/reviews/{request_id}/decisions", decide, methods=["POST"]),
            Route("/api/v1/review-results/{request_id}", result)]
