"""Synthetic signed imports through the Windows native web API."""
from base64 import b64encode
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from starlette.testclient import TestClient

from protocol.v1.deployment.local_web import SCOPE, SUBJECT, init_profile, register_publisher, web_app
from protocol.v1.runtime.web_market_import import signed_file
from protocol.v1.transport.local_session_http import API
from protocol.v1.transport.market_edition_http import EDITIONS_PATH


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="uses the Windows profile lock")
PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
STREAM = {"market": "KR", "trade_date": "2026-11-20"}
PUBLISHER = "synthetic-publisher"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "local-web-edition.example.json"
PREVIEW = "/api/v1/market-import/previews"


@pytest.fixture
def setup(tmp_path):
    root = tmp_path / "profile"
    password = secrets.token_urlsafe(24)
    key = Ed25519PrivateKey.generate()
    init_profile(root, password)
    register_publisher(root, {"scope_id": SCOPE, "publisher_id": PUBLISHER,
                              "public_key": key.public_key().public_bytes_raw().hex(), "kinds": ["preopen"]})
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("synthetic test", encoding="utf-8")
    return root, dist, password, key


def client_for(setup):
    root, dist, _, _ = setup
    return TestClient(web_app(root, PORT, dist), base_url=ORIGIN, client=("127.0.0.1", 50000))


def login(client, setup):
    response = client.post(API, json={"subject": SUBJECT, "password": setup[2]}, headers={"Origin": ORIGIN})
    assert response.status_code == 201, response.text
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}


def edition():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def sign(data, key, *, scope=SCOPE, publisher=PUBLISHER):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return signed_file(raw, scope_id=scope, publisher_id=publisher, key=key)


def preview(client, headers, file, target=""):
    return client.post(PREVIEW, headers=headers,
                       json={"target": target, "values": {"file": json.dumps(file, ensure_ascii=False)}})


def decide(client, headers, review, action="approve", **overrides):
    request_id = review["request_id"]
    data = {"request_id": request_id, "content_hash": review["content_hash"], "action": action}
    return client.post(f"/api/v1/reviews/{request_id}/decisions", headers=headers, json={**data, **overrides})


def result(client, review):
    return client.get(f"/api/v1/review-results/{review['request_id']}")


def check_error(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["error"] == code


def test_signed_import_is_explicit_and_survives_restart(setup):
    source = edition()
    file = sign(source, setup[3])
    with client_for(setup) as client:
        headers = login(client, setup)
        assert client.get(EDITIONS_PATH, params=STREAM).json()["status"] == "not_published"
        response = preview(client, headers, file)
        assert response.status_code == 201, response.text
        review = response.json()
        assert review["review"]["edition_id"] == source["edition_id"]
        assert review["review"]["title"] == source["report"]["title"]
        assert review["review"]["publisher_id"] == PUBLISHER
        assert review["review"]["already_present"] is False
        assert client.get(EDITIONS_PATH, params=STREAM).json()["status"] == "not_published"
        assert result(client, review).json()["status"] == "pending"
        check_error(decide(client, headers, review, content_hash="0" * 64), 409, "review_content_changed")
        check_error(decide(client, {"Origin": ORIGIN}, review), 403, "invalid_csrf")
        applied = decide(client, headers, review)
        assert applied.status_code == 200, applied.text
        assert applied.json()["status"] == "applied"
        assert applied.json()["result"]["edition_id"] == source["edition_id"]
        assert applied.json()["result"]["revision"] == 1
        assert decide(client, headers, review).json() == applied.json()
        duplicate = preview(client, headers, file)
        assert duplicate.status_code == 201, duplicate.text
        assert duplicate.json()["review"]["already_present"] is True
        assert decide(client, headers, duplicate.json()).json()["result"] == applied.json()["result"]
        cookies = client.cookies
    with client_for(setup) as restarted:
        restarted.cookies.update(cookies)
        assert result(restarted, review).json() == applied.json()
        latest = restarted.get(EDITIONS_PATH, params=STREAM).json()
        assert (latest["status"], latest["edition_id"], latest["revision"]) == ("ok", source["edition_id"], 1)
        detail = restarted.get(f"{EDITIONS_PATH}/{source['edition_id']}").json()
        assert detail["title"] == source["report"]["title"]
        assert detail["summary"] == source["report"]["summary"]
        assert detail["sources"][0]["excerpt"] == source["snapshot"]["sources"][0]["excerpt"]
        assert detail["candidates"][0]["evidence"] == source["report"]["candidates"][0]["evidence"]
        original = restarted.get(f"{EDITIONS_PATH}/{source['edition_id']}/original")
        assert original.status_code == 200
        assert original.json()["body_markdown"] == source["report"]["body_markdown"]
        assert original.json()["payload_sha256"] == file["payload_sha256"]
    with closing(sqlite3.connect(setup[0] / "editions.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM editions").fetchone()[0] == 1


def test_untrusted_forged_and_conflicting_files_fail_closed(setup):
    source = edition()
    good = sign(source, setup[3])
    wrong_scope = sign(source, setup[3], scope="different-scope")
    untrusted = sign(source, Ed25519PrivateKey.generate())
    forged = deepcopy(good)
    forged["signature"] = b64encode(Ed25519PrivateKey.generate().sign(b"forged")).decode("ascii")
    changed_payload = deepcopy(good)
    changed_payload["payload"] = b64encode(b"{}").decode("ascii")
    with client_for(setup) as client:
        check_error(preview(client, {"Origin": ORIGIN}, good), 401, "session_required")
        headers = login(client, setup)
        check_error(preview(client, headers, good, target="another"), 403, "market_import_forbidden")
        check_error(preview(client, headers, wrong_scope), 403, "publisher_not_trusted")
        check_error(preview(client, headers, untrusted), 403, "publisher_not_trusted")
        check_error(preview(client, headers, forged), 400, "invalid_market_signature_or_file")
        check_error(preview(client, headers, changed_payload), 400, "invalid_payload_hash")
        assert client.get(EDITIONS_PATH, params=STREAM).json()["status"] == "not_published"
        first = preview(client, headers, good)
        assert first.status_code == 201, first.text
        assert decide(client, headers, first.json()).json()["status"] == "applied"
        changed = deepcopy(source)
        changed["report"]["title"] = "Changed content with the same edition id"
        check_error(preview(client, headers, sign(changed, setup[3])), 409, "edition_id_conflict")
        next_edition = deepcopy(source)
        next_edition["edition_id"] = "10000000-0000-4000-8000-000000000002"
        check_error(preview(client, headers, sign(next_edition, setup[3])), 409, "head_conflict")
        next_edition["parent_edition_id"] = source["edition_id"]
        successor = preview(client, headers, sign(next_edition, setup[3]))
        assert successor.status_code == 201, successor.text
        assert successor.json()["review"]["revision"] == 2
        assert decide(client, headers, successor.json()).json()["status"] == "applied"
        assert client.get(EDITIONS_PATH, params=STREAM).json()["edition_id"] == next_edition["edition_id"]


def test_original_file_text_rejects_duplicate_json_names(setup):
    good = sign(edition(), setup[3])
    text = json.dumps(good, ensure_ascii=False)
    duplicate = text[:-1] + ', "version": 1}'
    with client_for(setup) as client:
        headers = login(client, setup)
        response = client.post(PREVIEW, headers=headers, json={"target": "", "values": {"file": duplicate}})
        assert response.status_code == 400, response.text
        assert client.get(EDITIONS_PATH, params=STREAM).json()["status"] == "not_published"
        valid = preview(client, headers, good)
        assert valid.status_code == 201, valid.text


def test_stale_parent_after_preview_fails_at_approval(setup):
    source = edition()
    with client_for(setup) as client:
        headers = login(client, setup)
        first = preview(client, headers, sign(source, setup[3]))
        assert first.status_code == 201, first.text
        competing = deepcopy(source)
        competing["edition_id"] = "10000000-0000-4000-8000-000000000002"
        second = preview(client, headers, sign(competing, setup[3]))
        assert second.status_code == 201, second.text
        assert decide(client, headers, first.json()).json()["status"] == "applied"
        check_error(decide(client, headers, second.json()), 409, "head_conflict")
        assert result(client, second.json()).json()["status"] == "pending"
        assert client.get(EDITIONS_PATH, params=STREAM).json()["edition_id"] == source["edition_id"]


def test_cancel_expiry_and_recover_after_lost_review_update(setup):
    file = sign(edition(), setup[3])
    with client_for(setup) as client:
        headers = login(client, setup)
        cancelled = preview(client, headers, file).json()
        cancel_result = decide(client, headers, cancelled, "cancel").json()
        assert cancel_result["status"] == "cancelled"
        assert decide(client, headers, cancelled).json() == cancel_result
        assert result(client, cancelled).json() == cancel_result
        assert client.get(EDITIONS_PATH, params=STREAM).json()["status"] == "not_published"
        expired = preview(client, headers, file).json()
        with closing(sqlite3.connect(setup[0] / "web-data.sqlite")) as db, db:
            db.execute("UPDATE web_reviews SET expires_at=0 WHERE request_id=?", (expired["request_id"],))
        assert result(client, expired).json()["status"] == "expired"
        check_error(decide(client, headers, expired), 410, "review_expired")
        accepted = preview(client, headers, file).json()
        applied = decide(client, headers, accepted).json()
        assert applied["status"] == "applied"
        # Simulate a crash after the edition/result commit but before the review transaction commits.
        with closing(sqlite3.connect(setup[0] / "web-data.sqlite")) as db, db:
            db.execute("UPDATE web_reviews SET status='pending', result=NULL, expires_at=0 WHERE request_id=?",
                       (accepted["request_id"],))
        cookies = client.cookies
    with client_for(setup) as restarted:
        restarted.cookies.update(cookies)
        assert result(restarted, accepted).json() == applied
        assert decide(restarted, headers, accepted).json() == applied
        assert result(restarted, expired).json()["status"] == "expired"
        assert result(restarted, cancelled).json() == cancel_result
    with closing(sqlite3.connect(setup[0] / "editions.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM editions").fetchone()[0] == 1


def test_external_v1_exchange_uses_only_contract_files(setup):
    protocol = Path(__file__).resolve().parents[1]
    supplied = os.environ.get("IK_EXTERNAL_MARKET_DIR")
    folder = Path(supplied) if supplied else protocol / "tests/fixtures/intraday-edition-ingest"
    names = ["preopen.json", "intraday.json", "intraday-correction.json"]
    raw_payloads = [(folder / name).read_bytes() for name in names]
    if supplied:
        schema = json.loads((protocol / "schemas/market-edition-ingest.schema.json").read_text(encoding="utf-8"))
        canonical = json.dumps(schema, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        assert manifest == {"contract_version": 1, "schema_id": schema["$id"],
                            "schema_sha256": sha256(canonical).hexdigest(),
                            "payloads": [{"file": name, "sha256": sha256(raw).hexdigest()}
                                         for name, raw in zip(names, raw_payloads)]}
    payloads = [json.loads(raw) for raw in raw_payloads]
    publisher = "synthetic-exchange"
    register_publisher(setup[0], {"scope_id": SCOPE, "publisher_id": publisher,
                                 "public_key": setup[3].public_key().public_bytes_raw().hex(),
                                 "kinds": ["preopen", "intraday"]})

    def envelope(raw):
        return signed_file(raw, scope_id=SCOPE, publisher_id=publisher, key=setup[3])

    with client_for(setup) as client:
        headers = login(client, setup)
        first = payloads[0]
        wrong_version = json.dumps({**first, "schema_version": 2}).encode("utf-8")
        wrong_format = json.dumps({**first, "trade_date": "2026-02-30"}).encode("utf-8")
        for rejected in (wrong_version, wrong_format):
            check_error(preview(client, headers, envelope(rejected)), 422, "invalid_schema")
        check_error(preview(client, headers, {**envelope(raw_payloads[0]), "version": 2}), 400, "invalid_market_file")
        assert client.get(EDITIONS_PATH, params={**STREAM, "kind": "preopen"}).json()["status"] == "not_published"

        for index, (raw, payload) in enumerate(zip(raw_payloads, payloads)):
            response = preview(client, headers, envelope(raw))
            assert response.status_code == 201, response.text
            review = response.json()
            receipt = decide(client, headers, review)
            assert receipt.status_code == 200, receipt.text
            assert receipt.json()["result"]["revision"] == (2 if index == 2 else 1)
            assert decide(client, headers, review).json() == receipt.json()
            original = client.get(f"{EDITIONS_PATH}/{payload['edition_id']}/original").json()
            assert original["payload_sha256"] == sha256(raw).hexdigest()
        cookies = client.cookies

    with client_for(setup) as restarted:
        restarted.cookies.update(cookies)
        latest = restarted.get(EDITIONS_PATH, params={**STREAM, "kind": "intraday"}).json()
        assert latest["edition_id"] == payloads[2]["edition_id"]
        detail = restarted.get(f"{EDITIONS_PATH}/{payloads[2]['edition_id']}").json()
        assert detail["baseline_edition_id"] == payloads[0]["edition_id"]
        old = restarted.get(f"{EDITIONS_PATH}/{payloads[1]['edition_id']}").json()
        assert old["edition_id"] == payloads[1]["edition_id"]
