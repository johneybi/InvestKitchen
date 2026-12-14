"""Shared edition detail response and local stream selection."""
import re

import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from protocol.v1.runtime.market_edition_reader import MarketEditionReader
from protocol.v1.transport.http_common import query_args

EDITIONS_PATH = "/api/v1/market-editions"
DETAIL_PATH = EDITIONS_PATH + "/{edition_id}"
EDITION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


async def edition_detail(database, scope, edition_id, *, allow_intraday=False):
    if scope is None:
        return JSONResponse({"error": "forbidden"}, status_code=403)
    if EDITION_ID.fullmatch(edition_id) is None:
        return JSONResponse({"error": "not_found"}, status_code=404)

    def read():
        return MarketEditionReader(database, scope_id=scope, allow_intraday=allow_intraday).get_market_edition_detail(edition_id=edition_id)

    result = await anyio.to_thread.run_sync(read)
    if result["status"] == "not_found":
        return JSONResponse({"error": "not_found"}, status_code=404)
    if result["status"] != "ok":
        return JSONResponse({"error": "unavailable"}, status_code=503)
    return JSONResponse(result)


def local_market_edition_routes(database, local_session):
    async def detail(request):
        _, grant = await local_session.identity(request)
        return await edition_detail(database, grant.market_edition_scope_id, request.path_params["edition_id"],
                                    allow_intraday=True)

    async def lookup(request):
        _, grant = await local_session.identity(request)
        if grant.market_edition_scope_id is None:
            return JSONResponse({"error": "forbidden"}, status_code=403)
        try:
            params = query_args(request, "market trade_date kind")
            reader = MarketEditionReader(database, scope_id=grant.market_edition_scope_id, allow_intraday=True)
            result = await anyio.to_thread.run_sync(lambda: reader.select_market_edition(
                market=params.get("market"), trade_date=params.get("trade_date"), kind=params.get("kind"),
            ))
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        if result["status"] == "unavailable":
            return JSONResponse({"error": "unavailable"}, status_code=503)
        return JSONResponse(result)

    async def original(request):
        _, grant = await local_session.identity(request)
        scope, edition_id = grant.market_edition_scope_id, request.path_params["edition_id"]
        if scope is None:
            return JSONResponse({"error": "forbidden"}, status_code=403)
        if not EDITION_ID.fullmatch(edition_id):
            return JSONResponse({"error": "not_found"}, status_code=404)
        reader = MarketEditionReader(database, scope_id=scope, allow_intraday=True)
        result = await anyio.to_thread.run_sync(lambda: reader.get_original_report(edition_id=edition_id))
        status = {"ok": 200, "not_found": 404, "unavailable": 503}[result["status"]]
        return JSONResponse(result, status_code=status)

    return [Route(EDITIONS_PATH, lookup), Route(DETAIL_PATH, detail), Route(DETAIL_PATH + "/original", original)]
