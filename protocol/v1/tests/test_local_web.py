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
INTRADAY = "10000000-0000-4000-8000-000000000003"
LATE_CORRECTION = "10000000-0000-4000-8000-000000000005"
PREVIOUS = "10000000-0000-4000-8000-000000000004"
STABLE_SUMMARY = (
    "공급계약 정정은 합성 공시 표본에서 확인됐다. "
    "전망은 변경된 납품 일정이 이행될 경우에 한해 긍정적으로 볼 수 있다. "
    "확인 조건: 후속 공시에서 변경 계약기간에 따른 납품 일정의 이행을 확인한다."
)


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
        assert (latest["edition_id"], latest["kind"], latest["revision"]) == (INTRADAY, "intraday", 1)
        intraday = client.get(f"{EDITIONS_PATH}/{latest['edition_id']}").json()
        assert intraday["baseline_edition_id"] == REVISED
        assert [candidate["candidate_id"] for candidate in intraday["candidates"]] == ["KRX:000002", "KRX:000001"]
        assert intraday["candidates"][1]["evidence_gap"] == "장중 거래대금 수신 지연 · 수치 미확인"
        assert intraday["sources"][2]["known_at"] == "2026-11-20T11:15:00+09:00"
        assert [source["url"] for source in intraday["sources"]] == [
            "https://example.org/disclosures/fixture-1",
            "https://example.org/disclosures/fixture-2",
            "https://example.org/disclosures/fixture-3",
        ]
        assert intraday["source_cutoff_at"] == "2026-11-20T11:30:00+09:00"
        assert intraday["published_at"] == "2026-11-20T11:34:00+09:00"
        assert intraday["accepted_at"]
        preopen = client.get(EDITIONS_PATH, params={**STREAM, "kind": "preopen"}).json()
        assert (preopen["edition_id"], preopen["revision"]) == (LATE_CORRECTION, 3)
        first = client.get(f"{EDITIONS_PATH}/{FIRST}").json()
        corrected = client.get(f"{EDITIONS_PATH}/{REVISED}").json()
        assert (corrected["edition_id"], corrected["revision"], corrected["title"]) == (
            REVISED, 2, "장전 시장판 · 정정"
        )
        assert len(first["candidates"]) == 1
        assert corrected["candidate_count"] == 2
        assert [candidate["candidate_id"] for candidate in corrected["candidates"]] == [
            "KRX:000001", "KRX:000002"
        ]
        assert corrected["summary"] == STABLE_SUMMARY
        assert "전망" in corrected["summary"] and "확인" in corrected["summary"]
        assert corrected["themes"] == ["공급계약"]
        assert corrected["candidates"][0]["reason"] == "단기 확인: 다음 공시에서 변경 계약기간에 따른 납품 일정 이행을 살핀다."
        assert corrected["candidates"][0]["recheck"] == "단기 확인: 다음 공시에서 납품 일정 이행 확인"
        assert corrected["candidates"][0]["evidence"][0] == {
            "type": "fact", "text": "정정 공시에서 계약 기간 연장을 확인했다.",
            "source_ids": [corrected["sources"][0]["source_id"]],
        }
        assert corrected["candidates"][1]["reason"] == "중장기 확인: 변경 계약의 이행이 분기 매출과 수익성에 기여하는지 살핀다."
        assert corrected["candidates"][1]["recheck"] == "중장기 확인: 분기 실적에서 계약 이행과 매출·수익성 기여 확인"
        assert corrected["candidates"][1]["evidence"][0] == {
            "type": "fact", "text": "공급계약의 기간이 정정됐다.",
            "source_ids": [corrected["sources"][0]["source_id"]],
        }
        assert corrected["sources"][0]["url"] == "https://example.org/disclosures/fixture-1"
        assert corrected["sources"][0]["title"] == "공급계약 정정"
        assert (first["edition_id"], first["title"]) == (FIRST, "장전 시장판")
        late = client.get(f"{EDITIONS_PATH}/{LATE_CORRECTION}").json()
        assert late["edition_id"] == LATE_CORRECTION
        assert late["title"] == "장전 시장판 · 후속 정정"
        assert late["candidate_count"] == 2
        assert [candidate["candidate_id"] for candidate in late["candidates"]] == [
            "KRX:000002", "KRX:000001"
        ]
        previous = client.get(EDITIONS_PATH, params={**STREAM, "trade_date": "2026-11-19"}).json()
        assert (previous["edition_id"], previous["trade_date"], previous["revision"]) == (
            PREVIOUS, "2026-11-19", 1
        )
        previous_detail = client.get(f"{EDITIONS_PATH}/{PREVIOUS}").json()
        assert (previous_detail["edition_id"], previous_detail["title"]) == (
            PREVIOUS, "11월 19일 장전 시장판"
        )
        assert previous_detail["candidate_count"] == 0
        assert previous_detail["candidates"] == []
        assert previous_detail["summary"] == corrected["summary"] == STABLE_SUMMARY
        assert previous_detail["themes"] == corrected["themes"] == ["공급계약"]
        assert [(source["title"], source["url"]) for source in previous_detail["sources"]] == [
            ("공급계약 정정", "https://example.org/disclosures/fixture-1")
        ]
        assert client.get(EDITIONS_PATH, params={**STREAM, "trade_date": "2026-11-18"}).json()["status"] == "not_published"
        assert client.get(EDITIONS_PATH, params={**STREAM, "kind": "close"}).status_code == 400
        assert client.get(EDITIONS_PATH, params={**STREAM, "trade_date": "2026-02-30"}).status_code == 400
        assert client.get(EDITIONS_PATH, params="?market=KR&market=KR").status_code == 400
        assert client.get(f"{EDITIONS_PATH}/invalid").status_code == 404


def test_missing_comparison_reference_does_not_hide_intraday_detail(sample_profile, web_dist):
    # Simulate an incomplete stored record after the normal validated seeding.
    with closing(sqlite3.connect(sample_profile / "editions.sqlite")) as db, db:
        payload = json.loads(db.execute("SELECT payload FROM editions WHERE edition_id=?", (INTRADAY,)).fetchone()[0])
        del payload["baseline_edition_id"]
        db.execute("UPDATE editions SET payload=? WHERE edition_id=?", (json.dumps(payload).encode(), INTRADAY))
    with client_for(web_app(sample_profile, PORT, web_dist)) as client:
        assert login(client).status_code == 201
        detail = client.get(f"{EDITIONS_PATH}/{INTRADAY}")
        assert detail.status_code == 200
        assert detail.json()["kind"] == "intraday"
        assert "baseline_edition_id" not in detail.json()
        assert detail.json()["candidates"][0]["candidate_id"] == "KRX:000002"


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
