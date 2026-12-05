"""T29 HTTP regression tests and a loopback-only synthetic fixture for desktop QA."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from cryptography.hazmat.primitives.asymmetric import rsa
import pytest
from starlette.testclient import TestClient

from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.security.oauth_resource import JWTTokenVerifier, OAuthResourceConfig
from protocol.v1.tests.test_gemini_market_edition_http import _publish
from protocol.v1.tests.test_gemini_trial import trial
from protocol.v1.tests.test_mcp_http import ISSUER, RESOURCE, ROOT, _gateway, _jwks, _jwt, signing_key
from protocol.v1.transport.mcp_http import create_http_app


READ_SCOPE_ID = "synthetic:t29"
OTHER_SCOPE_ID = "synthetic:t29-other"
PATH = "/api/v1/market-editions/"
MISSING_ID = "10000000-0000-4000-8000-000000000099"
FORGED_HEADERS = {
    "X-Forwarded-User": "fixture-reader",
    "X-Remote-User": "fixture-reader",
    "X-User-Id": "fixture-reader",
    "X-Client-Id": "gemini-fixture",
    "X-Market-Edition-Scope-Id": READ_SCOPE_ID,
}


def _config():
    return OAuthResourceConfig(
        issuer_url=ISSUER, resource_url=RESOURCE,
        grants=[
            {"subject": "fixture-reader", "client_id": "gemini-fixture",
             "permissions": ["market_edition.read"], "market_edition_scope_id": READ_SCOPE_ID},
            {"subject": "fixture-reader", "client_id": "second-fixture-client",
             "permissions": ["market_edition.read"], "market_edition_scope_id": OTHER_SCOPE_ID},
            {"subject": "fixture-unentitled", "client_id": "gemini-fixture", "permissions": ["market.read"]},
        ],
    )


def _seed(root):
    contract = ROOT / "docs/preopen-market-edition-contract.ko.md"
    original = json.loads(re.search(r"```json\n(.*?)\n```", contract.read_text(encoding="utf-8"), re.S)[1])
    store = MarketEditionStore(root / "editions.sqlite")
    store.initialize()
    _publish(store, original, READ_SCOPE_ID)
    return store, original


def _headers(key, **claims):
    return {"Authorization": "Bearer " + _jwt(key, **claims)}


@pytest.fixture
def seeded(tmp_path):
    return _seed(tmp_path)


def test_web_detail_matches_pinned_synthetic_original(signing_key, seeded):
    store, original = seeded
    edition_id = original["edition_id"]
    candidate = original["report"]["candidates"][0]
    revised_candidates = [{**candidate, "candidate_id": f"KRX:{index:06d}"}
                          for index in range(1, 32)]
    correction = {
        **original, "edition_id": edition_id[:-1] + "2", "parent_edition_id": edition_id,
        "report": {**original["report"], "summary": "Corrected synthetic report", "candidates": revised_candidates},
    }
    _publish(store, correction, READ_SCOPE_ID)
    bytes_before_read = store.database.read_bytes()
    verifier = JWTTokenVerifier(_config(), _jwks(signing_key))
    app = create_http_app(_gateway(), verifier, market_edition_database=store.database)
    with TestClient(app) as client:
        response = client.get(PATH + edition_id, headers=_headers(signing_key))
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        assert response.headers["cache-control"] == "no-store"
        detail = response.json()
        assert detail["status"] == "ok"
        assert detail["revision"] == 1
        assert detail["edition_id"] == edition_id
        assert detail["source_cutoff_at"] == original["source_cutoff_at"]
        assert detail["summary"] == original["report"]["summary"]
        assert detail["candidates"] == original["report"]["candidates"]
        assert detail["sources"] == original["snapshot"]["sources"]
        assert detail["candidate_count"] == len(detail["candidates"])
        assert {"scope_id", "body_markdown", "payload", "next_offset"}.isdisjoint(detail)
        revised = client.get(PATH + correction["edition_id"], headers=_headers(signing_key))
        assert revised.status_code == 200
        assert revised.json()["summary"] == correction["report"]["summary"]
        assert revised.json()["candidates"] == revised_candidates
    assert store.database.read_bytes() == bytes_before_read


def test_web_detail_requires_oauth_grant_and_conceals_foreign_editions(signing_key, seeded):
    store, original = seeded
    path = PATH + original["edition_id"]
    verifier = JWTTokenVerifier(_config(), _jwks(signing_key))
    app = create_http_app(_gateway(), verifier, market_edition_database=store.database)
    with TestClient(app) as client:
        for headers in ({}, FORGED_HEADERS, _headers(signing_key, aud="https://other.example.test/mcp")):
            response = client.get(path, headers=headers)
            assert response.status_code == 401
            assert response.headers["www-authenticate"].startswith("Bearer ")
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["error"] == "invalid_token"

        no_permission = {**_headers(signing_key, sub="fixture-unentitled"), **FORGED_HEADERS}
        response = client.get(path, headers=no_permission)
        assert response.status_code == 403
        assert response.json() == {"error": "forbidden"}
        response = client.get(path, headers=_headers(signing_key, scope="openid"))
        assert response.status_code == 403
        assert response.json()["error"] == "insufficient_scope"

        other_client = _headers(signing_key, client_id="second-fixture-client")
        response = client.get(path, params={"scope_id": READ_SCOPE_ID}, headers={**other_client, **FORGED_HEADERS})
        missing = client.get(PATH + MISSING_ID, headers=other_client)
        assert response.status_code == missing.status_code == 404
        assert response.json() == missing.json() == {"error": "not_found"}
        assert response.headers["cache-control"] == "no-store"


def test_web_detail_reports_unavailable_when_configured_db_cannot_be_read(signing_key, tmp_path):
    database = tmp_path / "missing.sqlite"
    verifier = JWTTokenVerifier(_config(), _jwks(signing_key))
    app = create_http_app(_gateway(), verifier, market_edition_database=database)
    with TestClient(app) as client:
        response = client.get(PATH + MISSING_ID, headers=_headers(signing_key))
        assert response.status_code == 503
        assert response.json() == {"error": "unavailable"}
    assert not database.exists()


def _serve_fixture():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="investkitchen-t29-") as temp:
        root = Path(temp)
        store, original = _seed(root)
        trial.synthetic_bundle(root)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        (root / "oauth.json").write_text(_config().model_dump_json(), encoding="utf-8")
        (root / "jwks.json").write_text(json.dumps(_jwks(key)), encoding="utf-8")
        (root / "original.json").write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
        (root / "reader.jwt").write_text(_jwt(key), encoding="ascii")
        (root / "other.jwt").write_text(_jwt(key, client_id="second-fixture-client"), encoding="ascii")
        (root / "unentitled.jwt").write_text(_jwt(key, sub="fixture-unentitled"), encoding="ascii")
        print(f"Synthetic fixture directory: {root}", flush=True)
        print(f"http://127.0.0.1:{args.port}{PATH}{original['edition_id']}", flush=True)
        try:
            return subprocess.call([
                sys.executable, "-m", "protocol.v1.transport.mcp_http", "--port", str(args.port),
                "--oauth-config", str(root / "oauth.json"), "--public-jwks", str(root / "jwks.json"),
                "--manifest", str(ROOT / "protocol/v1/fixtures/full-reference.instance.json"),
                "--personal-data-root", str(root / "synthetic/personal"),
                "--market-edition-database", str(store.database),
            ], cwd=ROOT)
        except KeyboardInterrupt:
            return 130


if __name__ == "__main__":
    raise SystemExit(_serve_fixture())
