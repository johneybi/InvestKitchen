"""HTTP request and response helpers without authentication dependencies."""
import re

from starlette.responses import HTMLResponse

from protocol.v1.runtime.research_thesis_store import ThesisError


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
