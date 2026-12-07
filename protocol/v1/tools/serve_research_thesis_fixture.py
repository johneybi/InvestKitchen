"""Serve the synthetic T31 fixture on loopback with temporary credentials and state."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from starlette.testclient import TestClient
import uvicorn

from protocol.v1.runtime.research_thesis_store import ResearchThesisStore, timestamp
from protocol.v1.security.oauth_resource import (
    JWTTokenVerifier, OAuthResourceConfig, READ_SCOPE, THESIS_ACCOUNT_WRITE_PERMISSION,
    METHOD_READ_PERMISSION, METHOD_WRITE_PERMISSION, METHOD_WRITE_SCOPE, MENTOR_HISTORY_READ_PERMISSION,
    THESIS_READ_PERMISSION, THESIS_WRITE_PERMISSION, THESIS_WRITE_SCOPE,
)
from protocol.v1.transport.research_thesis_http import API, create_research_thesis_app


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
ISSUER = "https://auth.example.test/"
RESOURCE = "https://research.example.test/mcp"
HOLDER = "synthetic:holder"
REQUESTER = "synthetic:requester"
SCOPE = "synthetic:research"
OTHER_SCOPE = "synthetic:research-other"


def load_fixture(name):
    return json.loads((FIXTURES / f"research-thesis.{name}.json").read_text(encoding="utf-8"))


def create_fixture(database, origin, *, clock=time.time, method_lookup=None, whisper=None):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwks = {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())),
                      "kid": "synthetic-research", "alg": "RS256", "use": "sig"}]}
    grants = []
    identities = (
        ("writer", SCOPE, [HOLDER], [THESIS_READ_PERMISSION, THESIS_WRITE_PERMISSION, THESIS_ACCOUNT_WRITE_PERMISSION]),
        ("holder", SCOPE, [HOLDER], [THESIS_READ_PERMISSION]),
        ("requester", SCOPE, [REQUESTER], [THESIS_READ_PERMISSION]),
        ("other", OTHER_SCOPE, [REQUESTER], [THESIS_READ_PERMISSION]),
        ("account-writer", SCOPE, [REQUESTER], [THESIS_READ_PERMISSION, THESIS_ACCOUNT_WRITE_PERMISSION]),
        ("unentitled", None, [], ["market.read"]),
    )
    for subject, scope, accounts, permissions in identities:
        if method_lookup is not None and subject in {"writer", "holder", "other"}:
            permissions.extend(["knowledge.read", MENTOR_HISTORY_READ_PERMISSION, METHOD_READ_PERMISSION])
            if subject == "writer":
                permissions.append(METHOD_WRITE_PERMISSION)
        grant = {"subject": subject, "client_id": "synthetic-t31-browser" if "writer" in subject else "synthetic-t31-reader",
                 "permissions": permissions, "research_thesis_scope_id": scope, "research_thesis_account_ids": accounts}
        if whisper is not None and subject in {"writer", "holder", "other"}:
            from protocol.v1.security.oauth_resource import WHISPER_EXCERPT_READ_PERMISSION
            from protocol.v1.tools.whisper_excerpt_fixture import RUN
            permissions.extend(["market_edition.read", WHISPER_EXCERPT_READ_PERMISSION])
            grant["whisper_run_ids"] = [RUN if subject != "other" else "another-run"]
            grant["market_edition_scope_id"] = "fixture-t07" if subject != "other" else "another-market"
        grants.append(grant)
    config = OAuthResourceConfig(issuer_url=ISSUER, resource_url=RESOURCE, grants=grants)
    verifier = JWTTokenVerifier(config, jwks)
    store = ResearchThesisStore(database, clock=clock)
    store.initialize()

    def bearer(subject, **overrides):
        grant = next(grant for grant in config.grants if grant.subject == subject)
        scope = READ_SCOPE + (" " + THESIS_WRITE_SCOPE if "writer" in subject else "")
        if METHOD_WRITE_PERMISSION in grant.permissions:
            scope += " " + METHOD_WRITE_SCOPE
        now = int(time.time())
        payload = {"sub": subject, "client_id": grant.client_id, "iss": ISSUER, "aud": RESOURCE,
                   "scope": scope, "iat": now, "exp": now + 3600, **overrides}
        return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "synthetic-research"})

    extra = ()
    if method_lookup is not None:
        from protocol.v1.runtime.analysis_methods import AnalysisMethodStore
        from protocol.v1.transport.analysis_method_http import AnalysisMethodHTTP
        methods = AnalysisMethodStore(database, lookup=method_lookup, clock=clock)
        methods.initialize()
        extra = AnalysisMethodHTTP(methods, config, loopback_origin=origin).routes()
    if whisper is not None:
        from protocol.v1.transport.mcp_http import mentor_history_route
        from protocol.v1.transport.mcp_read_surface import RemoteReadSurface
        from protocol.v1.transport.whisper_excerpt_http import whisper_excerpt_route
        knowledge, reader, market = whisper
        surface = RemoteReadSurface(None, config, research_theses=store,
                                    market_edition_intraday_grants=frozenset({("writer", "synthetic-t31-browser")}))
        extra = [*extra, mentor_history_route(surface, lambda grant: knowledge),
                 whisper_excerpt_route(surface, knowledge, reader, market)]
    return store, create_research_thesis_app(store, verifier, loopback_origin=origin, extra_routes=extra), bearer


def auth(token):
    return {"Authorization": "Bearer " + token}


def open_session(client, token):
    response = client.post(API + "/session", headers=auth(token))
    response.raise_for_status()
    return response.json()["csrf"]


def preview_request(client, thesis_id, payload, *, csrf, origin):
    return client.post(f"{API}/{thesis_id}/previews", json=payload, headers={"Origin": origin, "X-CSRF-Token": csrf})


def approval_request(client, review, *, csrf, origin, **form_overrides):
    return client.post(review["review_path"], headers={"Origin": origin, "Accept": "application/json"},
                       data={"action": "approve", "csrf": csrf, "content_hash": review["content_hash"], **form_overrides})


def proposal(record, sources, context=None, *, selected=None):
    changes = {"thesis": {"record": record, "sources": sources}}
    if context is not None:
        changes["account_context"] = context
    return {"base_version": record["version"] - 1, "changes": changes,
            "selected_groups": list(changes) if selected is None else selected}


def source_row(observation):
    return {key: observation[key] for key in ("source_id", "source_version", "available_at", "text")}


def replay_proposals(case):
    synthetic = case["input"]
    thesis_id = "synthetic:replay:" + case["id"]
    for version, edition in enumerate(synthetic["editions"], 1):
        refs = [dict(zip(("source_id", "source_version"), pin.split("@"))) for pin in edition["pins"]]
        sources = [
            source_row(row) for row in synthetic["observations"]
            if row["source_id"] + "@" + row["source_version"] in edition["pins"]
            and timestamp(row["available_at"]) <= timestamp(edition["as_of"])
        ]
        record = {"schema_version": 1, "thesis_id": thesis_id, "version": version,
                  "subject_id": synthetic["subject_id"], "horizon": synthetic["horizon"], "as_of": edition["as_of"],
                  "thesis": edition["thesis"], "condition_ids": ["synthetic:verify-" + case["id"]], "evidence_refs": refs}
        yield edition["label"], proposal(record, sources, edition.get("account_context"))


def save(client, thesis_id, payload, csrf, origin):
    preview = preview_request(client, thesis_id, payload, csrf=csrf, origin=origin)
    preview.raise_for_status()
    view = preview.json()
    confirmed = approval_request(client, view, csrf=csrf, origin=origin)
    confirmed.raise_for_status()
    return view, confirmed.json()


def orders_proposals():
    texts = {
        "original": "The synthetic issuer reported that the backlog rose 12% year over year.",
        "correction-1": "The synthetic issuer corrected the backlog to flat year over year.",
    }
    for case in load_fixture("cases")[:2]:
        record = case["thesis"]
        sources = [{**row, "text": texts[row["source_version"]]} for row in case["evidence_catalog"]
                   if {key: row[key] for key in ("source_id", "source_version")} in record["evidence_refs"]]
        yield record["thesis_id"], proposal(record, sources)


def seed(client, token, origin):
    csrf = open_session(client, token)
    examples = []
    for thesis_id, payload in orders_proposals():
        view, result = save(client, thesis_id, payload, csrf, origin)
        examples.append({
            "preview": {"method": "POST", "path": f"{API}/{thesis_id}/previews",
                        "headers": {"Origin": origin, "X-CSRF-Token": "<session csrf>"}, "json": payload},
            "preview_response": {**view, "review_path": "<from response>", "review_id": "<generated>"},
            "approve": {"method": "POST", "path": "<review_path>",
                        "headers": {"Origin": origin, "Content-Type": "application/x-www-form-urlencoded"},
                        "form": {"action": "approve", "csrf": "<session csrf>", "content_hash": "<preview content_hash>"}},
            "approval_response": result,
            "detail": {"method": "GET", "path": f'{API}/{thesis_id}?version={result["version"]}'},
            "detail_response": client.get(f'{API}/{thesis_id}', params={"version": result["version"]},
                                          headers=auth(token)).json(),
        })
    for case in load_fixture("replay")["cases"]:
        for _, payload in replay_proposals(case):
            save(client, payload["changes"]["thesis"]["record"]["thesis_id"], payload, csrf, origin)
    return examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default=8091, type=int)
    parser.add_argument("--methods", action="store_true", help="Enable synthetic analysis-method approvals")
    parser.add_argument("--whisper-mcp-dir", type=Path,
                        help="Run the isolated synthetic stage 3 fixture using Whisper Studio's local MCP code")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("invalid port")
    origin = f"http://127.0.0.1:{args.port}"
    with TemporaryDirectory(prefix="investkitchen-t31-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        lookup = None
        whisper = None
        if args.methods or args.whisper_mcp_dir:
            from protocol.v1.tools.analysis_method_fixture import METHOD_ID, method_lookup, proposal
            lookup = method_lookup()
            (root / "method-proposal.json").write_text(json.dumps(proposal(), indent=2), encoding="utf-8")
        if args.whisper_mcp_dir:
            from protocol.v1.runtime.analysis_methods import history_lookup
            from protocol.v1.tools.whisper_excerpt_fixture import StageThreeMentorExcerpts, launch_whisper, seed_t07
            knowledge = StageThreeMentorExcerpts(root / "excerpt-archive")
            market = root / "market.sqlite"
            edition_id, cutoff = seed_t07(market, knowledge.original_ref)
            reader = stack.enter_context(launch_whisper(args.whisper_mcp_dir, root))
            whisper = (knowledge, reader, market)
            lookup = history_lookup(knowledge)
            (root / "whisper-example.json").write_text(json.dumps({
                "subject_ref": "synthetic:whisper-coverage", "claim_id": "claim:pasted:whisper-original",
                "as_of": cutoff, "edition_id": edition_id,
            }), encoding="utf-8")
        _, app, bearer = create_fixture(root / "research.sqlite", origin, method_lookup=lookup, whisper=whisper)
        if args.methods or whisper:
            from protocol.v1.transport.analysis_method_http import API as METHOD_API
            with TestClient(app, base_url=origin) as client:
                csrf = client.post(METHOD_API + "/session", headers=auth(bearer("writer"))).json()["csrf"]
                preview = client.post(f"{METHOD_API}/{METHOD_ID}/previews", json=proposal(),
                                      headers={"Origin": origin, "X-CSRF-Token": csrf})
                preview.raise_for_status()
                approval_request(client, preview.json(), csrf=csrf, origin=origin).raise_for_status()
        for identity in ("writer", "holder", "requester", "other", "account-writer", "unentitled"):
            (root / (identity + ".jwt")).write_text(bearer(identity), encoding="ascii")
        with TestClient(app, base_url=origin) as client:
            examples = seed(client, bearer("writer"), origin)
        with TestClient(app, base_url=origin) as client:
            fresh_write = deepcopy(examples[0]["preview"]["json"])
            fresh_write["changes"]["thesis"]["record"]["thesis_id"] = "synthetic:app-write-demo"
            foreign_path = API + "/synthetic:replay:same-subject-other-account?account_id=synthetic:holder"
            foreign = client.get(foreign_path, headers=auth(bearer("requester")))
            examples.insert(0, {
                "session": {"method": "POST", "path": API + "/session", "authorization": "Bearer <writer.jwt>"},
                "fresh_preview": {"method": "POST", "path": API + "/synthetic:app-write-demo/previews",
                                  "headers": {"Origin": origin, "X-CSRF-Token": "<session csrf>"}, "json": fresh_write},
                "list": {"method": "GET", "path": API + "?subject_id=synthetic:company-a", "authorization": "Bearer <holder.jwt>"},
                "list_response": client.get(API, params={"subject_id": "synthetic:company-a"},
                                            headers=auth(bearer("holder"))).json(),
                "foreign_account": {"method": "GET", "path": foreign_path,
                                    "authorization": "Bearer <requester.jwt>"},
                "foreign_account_response": {"status": foreign.status_code, "json": foreign.json()},
            })
        (root / "examples.json").write_text(json.dumps(examples, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Synthetic fixture: {root}", flush=True)
        print(f"{origin}{API}  (Bearer token from holder.jwt or requester.jwt)", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False, access_log=False, log_level="warning")


if __name__ == "__main__":
    main()
