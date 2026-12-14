"""Authenticated native web reads for first-use domain stores."""
import anyio
from starlette.responses import JSONResponse
from starlette.routing import Route

from protocol.v1.runtime.research_thesis_store import ThesisError
from protocol.v1.transport.http_common import query_args


def web_domain_routes(reviews, local_session):
    interest = reviews.handlers["watchlist"]
    portfolio = reviews.handlers["manual-portfolio"]
    source_store = reviews.handlers["knowledge-source"]
    thesis_store = reviews.handlers["web-thesis"]

    async def watchlist(request):
        _, grant = await local_session.identity(request)

        def read():
            with reviews.connect() as db:
                return interest.list(db, grant)

        return JSONResponse(await anyio.to_thread.run_sync(read))

    async def search(request):
        _, grant = await local_session.identity(request)
        def read():
            with reviews.connect() as db:
                return interest.search(db, grant, **options)

        try:
            params = query_args(request, "query kind market as_of offset limit")
            options = dict(params)
            options["query"] = options.get("query", "")
            for key in ("offset", "limit"):
                if key in options:
                    if not options[key].isascii() or not options[key].isdecimal() or len(options[key]) > 7:
                        raise ValueError
                    options[key] = int(options[key])
            return JSONResponse(await anyio.to_thread.run_sync(read))
        except ValueError:
            raise ThesisError(400, "invalid_search") from None

    async def accounts(request):
        _, grant = await local_session.identity(request)
        return JSONResponse(await anyio.to_thread.run_sync(portfolio.list, grant))

    async def account(request):
        _, grant = await local_session.identity(request)
        params = request.path_params
        target = f'{params["portfolio"]}/{params["account"]}'
        return JSONResponse(await anyio.to_thread.run_sync(portfolio.detail, grant, target))

    async def sources(request):
        _, grant = await local_session.identity(request)
        return JSONResponse(await anyio.to_thread.run_sync(source_store.list_sources, grant))

    async def source(request):
        _, grant = await local_session.identity(request)
        return JSONResponse(await anyio.to_thread.run_sync(source_store.source, grant, request.path_params["source_id"]))

    async def theses(request):
        _, grant = await local_session.identity(request)
        return JSONResponse(await anyio.to_thread.run_sync(thesis_store.list_theses, grant))

    async def thesis(request):
        _, grant = await local_session.identity(request)
        try:
            version = query_args(request, "version").get("version")
            if version is not None and (not version.isascii() or not version.isdecimal() or not 1 <= len(version) <= 15):
                raise ValueError
            number = int(version) if version is not None else None
            if number is not None and number < 1:
                raise ValueError
        except ValueError:
            raise ThesisError(400, "invalid_thesis_version") from None
        result = await anyio.to_thread.run_sync(lambda: thesis_store.detail(
            grant, request.path_params["thesis_id"], version=number))
        return JSONResponse(result)

    return [Route("/api/v1/watchlist", watchlist), Route("/api/v1/search", search),
            Route("/api/v1/manual-portfolios", accounts),
            Route("/api/v1/manual-portfolios/{portfolio}/{account}", account),
            Route("/api/v1/knowledge-sources", sources), Route("/api/v1/knowledge-sources/{source_id}", source),
            Route("/api/v1/research-theses", theses), Route("/api/v1/research-theses/{thesis_id}", thesis)]
