"""Join an approved Knowledge claim to its permitted Whisper and T07 evidence."""

from datetime import datetime
import re

import anyio
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
from mcp.server.auth.routes import build_resource_metadata_url
from pydantic import AnyHttpUrl
from starlette.middleware import Middleware
from starlette.responses import JSONResponse
from starlette.routing import Route

from protocol.v1.adapters.whisper_excerpt import ExcerptUnavailable
from protocol.v1.runtime.market_edition_reader import MarketEditionReader
from protocol.v1.runtime.mentor_history import read_mentor_history
from protocol.v1.runtime.whisper_reference import TranscriptPin
from protocol.v1.security.oauth_resource import WHISPER_EXCERPT_READ_PERMISSION
from protocol.v1.transport.mcp_read_surface import ReadSurfaceError
from protocol.v1.transport.research_thesis_http import query_args

API = "/api/v1/mentor-history/transcript"


def _t07(database, scope, edition_id, cutoff, ref, quote):
    edition = MarketEditionReader(database, scope_id=scope, allow_intraday=True).get_market_edition_detail(edition_id=edition_id)
    if edition["status"] == "unavailable":
        raise ExcerptUnavailable()
    if (edition["status"] != "ok" or edition["kind"] != "intraday"
            or datetime.fromisoformat(edition["accepted_at"]) > cutoff):
        return None
    source_cutoff = datetime.fromisoformat(edition["source_cutoff_at"])
    cited_ids = {source_id for candidate in edition["candidates"]
                 for evidence in candidate["evidence"] for source_id in evidence["source_ids"]}
    matching = [source["source_id"] for source in edition["sources"]
                if source["source_id"] in cited_ids and source.get("document_ref") == ref
                and source.get("excerpt") == quote and datetime.fromisoformat(source["known_at"]) <= source_cutoff]
    return {
        "edition_id": edition_id, "revision": edition["revision"],
        "matching_source_ids": sorted(set(matching)), "shared_origin_count": int(bool(matching)),
    }


def _read(store, reader, allowlist, params, database=None, market_scope=None):
    cutoff = datetime.fromisoformat(params["as_of"])
    if cutoff.tzinfo is None:
        raise ValueError("Missing timezone")
    page = read_mentor_history(store, {"as_of": params["as_of"], "claim_id": params["claim_id"]}, limit=1)
    if not page["items"]:
        return None
    event = page["items"][0]
    source = event["source"] if params.get("relation", "statement") == "statement" else event["origin"]
    reference = source and source.get("transcript_ref")
    pin = TranscriptPin.parse(reference)
    if pin is None or pin.run_id not in allowlist:
        return None
    edition = reader.read(pin)
    if edition is None or datetime.fromisoformat(edition.available_at) > cutoff:
        return None
    quote = edition.quote()
    if quote != source["excerpt"]:
        raise ExcerptUnavailable()
    result = {
        "contract_version": 1, "as_of": params["as_of"], "claim_id": event["claim_id"],
        "event_id": event["event_id"], "source_claim_id": source["claim_id"],
        "knowledge_version_id": source["version_id"], "snapshot_sha256": pin.snapshot_sha256,
        "origin_id": pin.origin_id,
        "observation_only": True, "quote": quote, "edition": edition.model_dump(), "t07": None,
    }
    if "edition_id" in params:
        result["t07"] = _t07(database, market_scope, params["edition_id"], cutoff, pin.edition_ref, quote)
        if result["t07"] is None:
            return None
    return result


def whisper_excerpt_route(surface, store, reader, market_database=None):
    resource = surface.config
    metadata = build_resource_metadata_url(AnyHttpUrl(resource.resource_url))

    async def read(request):
        try:
            grant = surface.grant(get_access_token())
        except ReadSurfaceError:
            return JSONResponse({"error": "invalid_token"}, status_code=401,
                                headers={"WWW-Authenticate": 'Bearer error="invalid_token"'})
        if WHISPER_EXCERPT_READ_PERMISSION not in grant.permissions:
            return JSONResponse({"error": "forbidden"}, status_code=403)
        try:
            params = query_args(request, "claim_id as_of relation edition_id")
            if (not {"claim_id", "as_of"} <= set(params) or "T" not in params["as_of"]
                    or params.get("relation", "statement") not in {"statement", "origin"}):
                raise ValueError("Invalid transcript selector")
            edition_id = params.get("edition_id")
            if edition_id is not None:
                if not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", edition_id):
                    raise ValueError("Invalid edition ID")
                if (market_database is None or grant.market_edition_scope_id is None
                        or (grant.subject, grant.client_id) not in surface.market_edition_intraday_grants):
                    return JSONResponse({"error": "forbidden"}, status_code=403)
            result = await anyio.to_thread.run_sync(
                _read, store, reader, grant.whisper_run_ids, params, market_database, grant.market_edition_scope_id,
            )
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        except (OSError, RuntimeError, KeyError):
            return JSONResponse({"error": "unavailable"}, status_code=503)
        if result is None:
            return JSONResponse({"error": "not_found"}, status_code=404)
        return JSONResponse(result)

    return Route(API, read, methods=["GET"], middleware=[
        Middleware(RequireAuthMiddleware, required_scopes=list(resource.required_scopes), resource_metadata_url=metadata),
    ])
