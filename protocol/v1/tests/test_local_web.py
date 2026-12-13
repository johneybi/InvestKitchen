"""Windows web authorization and the committed synthetic edition contract."""
from contextlib import closing
import json
import secrets
import sqlite3
import sys

import pytest
from starlette.testclient import TestClient

from protocol.v1.deployment.local_web import (
    ProfileError, SUBJECT, default_grants, init_profile, running_lock, web_app,
)
from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.security.local_research_sessions import IDLE_SECONDS, LocalResearchSessions, read_grants
from protocol.v1.transport.local_session_http import API
from protocol.v1.transport.local_web_http import create_local_web_app
from protocol.v1.transport.market_edition_http import EDITIONS_PATH

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="uses the Windows profile lock")

PORT = 8765
ORIGIN = f"http://127.0.0.1:{PORT}"
CREDENTIALS = {"subject": SUBJECT, "password": secrets.token_urlsafe(24)}
STREAM = {"market": "KR", "trade_date": "2026-11-20"}
FIRST = "10000000-0000-4000-8000-000000000001"
REVISED = "10000000-0000-4000-8000-000000000002"


@pytest.fixture
def web_dist(tmp_path):
    assets = tmp_path / "dist/assets"
    assets.mkdir(parents=True)
    (assets.parent / "index.html").write_text('<script src="/app/assets/test.js"></script>')
    (assets / "test.js").write_text("export {};")
    return assets.parent


def client_for(app):
    return TestClient(app, base_url=ORIGIN, client=("127.0.0.1", 50000))


def login(client, subject=SUBJECT):
    return client.post(API, json={**CREDENTIALS, "subject": subject}, headers={"Origin": ORIGIN})


@pytest.fixture
def sample_profile(tmp_path):
    root = tmp_path / "profile"
    init_profile(root, CREDENTIALS["password"], sample=True)
    return root


def test_loopback_and_session_boundary(sample_profile, web_dist):
    with client_for(web_app(sample_profile, PORT, web_dist)) as client:
        assert client.get("/app").url.path == "/app/"
        html = client.get("/app/")
        assert html.status_code == 200 and html.headers["Cache-Control"] == "no-store"
        assert "frame-ancestors 'none'" in html.headers["Content-Security-Policy"]
        assert client.get("/app/assets/test.js").status_code == 200
        assert client.get("/app/web-profile.json").status_code == 404
        assert client.get("/mcp").status_code == 404
        assert client.get(EDITIONS_PATH, headers={"Host": "wrong.example"}).status_code == 400
        assert client.get(EDITIONS_PATH, headers={"Origin": "null"}).status_code == 403
        assert client.get(EDITIONS_PATH, params=STREAM).status_code == 401
        assert client.post(API, json=CREDENTIALS).status_code == 403
        assert login(client, "wrong_user").status_code == 401
        result = login(client)
        assert result.status_code == 201
        cookie = result.headers["Set-Cookie"].lower()
        assert "httponly" in cookie and "samesite=strict" in cookie
        assert client.get(EDITIONS_PATH, params=STREAM, headers={"Authorization": "Bearer sample"}).status_code == 401
        assert client.post(API + "/refresh", headers={"Origin": ORIGIN}).status_code == 403
        headers = {"Origin": ORIGIN, "X-CSRF-Token": result.json()["csrf"]}
        assert client.post(API + "/refresh", headers=headers).status_code == 200
        assert client.post(API + "/logout", headers={**headers, "Origin": "https://other.test"}).status_code == 403
        assert client.post(API + "/logout", headers=headers).status_code == 204
        assert client.get(f"{EDITIONS_PATH}/{FIRST}").status_code == 401


def test_committed_selection_and_detail(sample_profile, web_dist):
    with client_for(web_app(sample_profile, PORT, web_dist)) as client:
        assert login(client).status_code == 201
        assert client.get("/healthz").json()["sample"] is True
        latest = client.get(EDITIONS_PATH, params=STREAM).json()
        assert (latest["kind"], latest["revision"]) == ("intraday", 1)
        intraday = client.get(f"{EDITIONS_PATH}/{latest['edition_id']}").json()
        assert intraday["baseline_edition_id"] == REVISED
        preopen = client.get(EDITIONS_PATH, params={**STREAM, "kind": "preopen"}).json()
        assert (preopen["edition_id"], preopen["revision"]) == (REVISED, 2)
        first = client.get(f"{EDITIONS_PATH}/{FIRST}").json()
        corrected = client.get(f"{EDITIONS_PATH}/{REVISED}").json()
        assert len(first["candidates"]) == 1
        assert corrected["candidates"][1]["candidate_id"] == "KRX:000002"
        assert corrected["candidates"][1]["evidence"][0]["source_ids"] == [corrected["sources"][0]["source_id"]]
        assert corrected["sources"][0]["url"] == "https://example.org/disclosures/fixture-1"
        previous = client.get(EDITIONS_PATH, params={**STREAM, "trade_date": "2026-11-19"}).json()
        assert (previous["trade_date"], previous["revision"]) == ("2026-11-19", 1)
        assert client.get(EDITIONS_PATH, params={**STREAM, "trade_date": "2026-11-18"}).json()["status"] == "not_published"
        assert client.get(EDITIONS_PATH, params={**STREAM, "kind": "close"}).status_code == 400
        assert client.get(EDITIONS_PATH, params={**STREAM, "trade_date": "2026-02-30"}).status_code == 400
        assert client.get(EDITIONS_PATH, params="?market=KR&market=KR").status_code == 400
        assert client.get(f"{EDITIONS_PATH}/invalid").status_code == 404


def test_scope_expiry_restart_and_unavailable(sample_profile, web_dist):
    manifest = sample_profile / "web-profile.json"
    data = json.loads(manifest.read_text())
    data["grants"] += [
        {"subject": "no-market", "permissions": ["knowledge.read"]},
        {**default_grants()[0], "subject": "other", "market_edition_scope_id": "other"},
    ]
    manifest.write_text(json.dumps(data))
    sessions_file = sample_profile / "web-sessions.sqlite"
    editions_file = sample_profile / "editions.sqlite"
    clock = [1000]
    sessions = LocalResearchSessions(sessions_file, read_grants(data["grants"]), clock=lambda: clock[0])
    for subject in ("no-market", "other"):
        sessions.set_password(subject, CREDENTIALS["password"])
    make_app = lambda: create_local_web_app(sessions, port=PORT, web_dist=web_dist, editions=editions_file)
    with client_for(make_app()) as client:
        assert login(client, "no-market").status_code == 201
        assert client.get(EDITIONS_PATH, params=STREAM).status_code == 403
        assert client.get(f"{EDITIONS_PATH}/{FIRST}").status_code == 403
        assert login(client, "other").status_code == 201
        assert client.get(EDITIONS_PATH, params=STREAM).json()["status"] == "not_published"
        assert client.get(f"{EDITIONS_PATH}/{FIRST}").status_code == 404
        assert login(client).status_code == 201
        cookies = client.cookies
    with client_for(make_app()) as restarted:
        restarted.cookies.update(cookies)
        assert restarted.get(f"{EDITIONS_PATH}/{FIRST}").status_code == 200
        with closing(sqlite3.connect(editions_file)) as db, db:
            db.execute("DROP TABLE editions")
        assert restarted.get(EDITIONS_PATH, params=STREAM).status_code == 503
        assert restarted.get(f"{EDITIONS_PATH}/{FIRST}").status_code == 503
        clock[0] += IDLE_SECONDS
        assert restarted.get(API).status_code == 401


def test_empty_profile_and_reinitialization(tmp_path, web_dist):
    root = tmp_path / "empty"
    init_profile(root, CREDENTIALS["password"])
    with pytest.raises(ProfileError, match="new directory"):
        init_profile(root, secrets.token_urlsafe(24), sample=True)
    with client_for(web_app(root, PORT, web_dist)) as client:
        assert client.get("/healthz").json()["sample"] is False
        assert login(client).status_code == 201
        assert client.get(EDITIONS_PATH, params=STREAM).json() == {**STREAM, "status": "not_published", "kind": None}
    with running_lock(root / "web.lock"):
        with pytest.raises(ProfileError, match="already running"):
            with running_lock(root / "web.lock"):
                pytest.fail("a second lock was acquired")
    with running_lock(root / "web.lock"):
        pass
