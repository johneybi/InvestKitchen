"""Exercise the Windows product profile with synthetic account observations."""
import json

import pytest

from protocol.v1.deployment.local_web import DATA_FILE, init_profile, web_app
from protocol.v1.runtime.portfolio_checkpoint import PortfolioCheckpointStore
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants
from protocol.v1.tests.test_local_web import CREDENTIALS, ORIGIN, PORT, client_for, login, web_dist

pytestmark = pytest.mark.skipif(__import__("sys").platform != "win32", reason="uses the Windows profile lock")
ACCOUNT = "/api/v1/manual-portfolios/manual-local/first-account"
PREVIEW = "/api/v1/manual-portfolio/previews"
TARGET = "manual-local/first-account"


def at(value):
    return {"precision": "date_only", "value": value}


def decision(client, headers, review, action="approve"):
    key = review["request_id"]
    return client.post(f"/api/v1/reviews/{key}/decisions", headers=headers, json={
        "request_id": key, "content_hash": review["content_hash"], "action": action,
    })


def authenticate(client, subject="local"):
    response = login(client, subject)
    assert response.status_code == 201
    return {"Origin": ORIGIN, "X-CSRF-Token": response.json()["csrf"]}


def propose(client, headers, values):
    response = client.post(PREVIEW, headers=headers, json={"target": TARGET, "values": values})
    assert response.status_code == 201, response.text
    return response.json()


def test_first_account_selective_observations_and_restart(tmp_path, web_dist):
    root = tmp_path / "profile"
    init_profile(root, CREDENTIALS["password"])
    first = {"mode": "initial", "display_name": "합성 계좌", "observed_at": at("2026-11-18"), "rows": [
        {"symbol": "100001", "venue": "KRX", "name": "합성 주식", "quantity": 3, "selected": True},
        {"symbol": "100002", "venue": "KRX", "name": "보류 주식", "quantity": 7, "selected": False},
        {"currency": "KRW", "amount": 105, "selected": True},
    ]}
    with client_for(web_app(root, PORT, web_dist)) as client:
        headers = authenticate(client)
        assert client.get(ACCOUNT).status_code == 404
        assert client.get("/api/v1/manual-portfolios").json()["accounts"][0]["registered"] is False
        cancelled = propose(client, headers, first)
        assert client.get(ACCOUNT).status_code == 404
        assert decision(client, headers, cancelled, "cancel").json()["status"] == "cancelled"
        assert client.get(ACCOUNT).status_code == 404
        review = propose(client, headers, first)
        assert [row["selected"] for row in review["review"]["rows"]] == [True, False, True]
        accepted = decision(client, headers, review)
        assert accepted.status_code == 200, accepted.text
        assert decision(client, headers, review).json() == accepted.json()
        state = client.get(ACCOUNT).json()
        assert state["checkpoint_id"] == accepted.json()["result"]["checkpoint_id"]
        assert [(item["symbol"], item["quantity"]) for item in state["positions"]] == [("100001", 3)]
        assert [item["amount"] for item in state["cash"]] == [105]
        assert client.post(PREVIEW, headers=headers, json={"target": TARGET, "values": first}).status_code == 409
        change = {"mode": "update", "base_version": state["version"], "observed_at": at("2026-11-19"), "rows": [
            {"row_id": state["positions"][0]["position_id"], "value": 13, "selected": True},
            {"row_id": state["cash"][0]["cash_id"], "value": 111, "selected": False},
        ]}
        cancelled = propose(client, headers, change)
        assert decision(client, headers, cancelled, "cancel").json()["status"] == "cancelled"
        assert client.get(ACCOUNT).json() == state
        update = propose(client, headers, change)
        stale = propose(client, headers, change)
        assert [(row["before"], row["value"], row["selected"]) for row in update["review"]["rows"]] == [
            (3, 13, True), (105, 111, False),
        ]
        applied = decision(client, headers, update)
        assert applied.status_code == 200, applied.text
        assert decision(client, headers, stale).status_code == 409

    with client_for(web_app(root, PORT, web_dist)) as client:
        later_headers = authenticate(client)
        assert decision(client, later_headers, update).status_code == 410
        assert client.get(f'/api/v1/review-results/{update["request_id"]}').json() == applied.json()
        new = client.get(ACCOUNT).json()
        assert new["positions"][0]["quantity"] == 13 and new["cash"][0]["amount"] == 105
        assert new["checkpoint_id"] == applied.json()["result"]["checkpoint_id"]
    assert len(PortfolioCheckpointStore(root / "portfolio-checkpoints").read_all()) == 2


def test_account_scope_and_read_only(tmp_path, web_dist):
    root = tmp_path / "profile"
    init_profile(root, CREDENTIALS["password"])
    config = root / "web-profile.json"
    data = json.loads(config.read_text())
    data["grants"].extend([
        {"subject": "reader", "permissions": ["portfolio.read"],
         "portfolio_account_scope": data["grants"][0]["portfolio_account_scope"]},
        {"subject": "outside", "permissions": ["portfolio.read"],
         "portfolio_account_scope": [{"portfolio_id": "other", "account_id": "other"}]},
    ])
    config.write_text(json.dumps(data))
    sessions = LocalResearchSessions(root / "web-sessions.sqlite", read_grants(data["grants"]))
    for subject in ("reader", "outside"):
        sessions.set_password(subject, CREDENTIALS["password"])
    with client_for(web_app(root, PORT, web_dist)) as client:
        reader = authenticate(client, "reader")
        assert client.get("/api/v1/manual-portfolios").json()["can_update"] is False
        assert client.post(PREVIEW, headers=reader, json={"target": TARGET, "values": {}}).status_code == 403
        authenticate(client, "outside")
        assert client.get(ACCOUNT).status_code == 404
