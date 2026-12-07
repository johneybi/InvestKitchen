"""Exercise T24 using the local profile and the real checkpoint journal."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from secrets import token_urlsafe
import sys
import time

import httpx2 as httpx
import pytest

from protocol.v1.runtime.native_write_store import NativeWriteStore
from protocol.v1.runtime.portfolio_checkpoint import PortfolioCheckpointStore, build_checkpoint, persist_checkpoint
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants
from protocol.v1.tests.test_local_research_service import OWNER, cli, free_port, init, login, preview, provision
from protocol.v1.tests.test_portfolio_update_service import _portfolio, _tp
from protocol.v1.transport.local_portfolio_http import API
from protocol.v1.transport.mcp_http import create_local_research_app

pytestmark = pytest.mark.skipif(sys.platform != "linux" or not hasattr(os, "pidfd_open"),
                                reason="local service requires Linux and pidfd support")
ACCOUNTS = ["account-alpha", "account-beta", "account-gamma"]
PORTFOLIO = "portfolio-alpha"
SCOPE = [{"portfolio_id": PORTFOLIO, "account_id": account} for account in ACCOUNTS]


def seed_manual_accounts(profile):
    state = profile / "state"
    for name in ("portfolio-journal", "portfolio-checkpoints"):
        (state / name).mkdir(mode=0o700)
    writes = NativeWriteStore(state / "portfolio-journal")
    checkpoints = PortfolioCheckpointStore(state / "portfolio-checkpoints")
    base = _portfolio()
    first = deepcopy(base)
    for row in [*base["positions"], *base["cash"]]:
        row["observed_at"] = _tp("2026-09-16T00:00:00Z")
    for account in ACCOUNTS[1:]:
        base["accounts"].append({**first["accounts"][0], "account_id": account, "display_name": account})
        for row in first["positions"]:
            base["positions"].append({**row, "account_id": account, "position_id": f'{account}:{row["position_id"]}',
                                      "observed_at": _tp("2026-09-16T01:00:00Z")})
        base["completeness"]["accounts"].append({**first["completeness"]["accounts"][0], "account_id": account})
    checkpoint = build_checkpoint(
        base, writes, snapshot_effective_at=_tp("2026-09-17T00:00:00Z"), through_commit_id=None,
        source_kind="manual_snapshot", source_ref="fixture:manual", cash_basis_refs=[],
        created_at=_tp("2026-09-17T00:01:00Z"),
    )
    persist_checkpoint(checkpoints, writes, checkpoint)
    return checkpoints


def test_account_scope_requires_read_and_explicit_accounts():
    for grant in ({"permissions": []},
                  {"permissions": ["portfolio.read"]},
                  {"permissions": ["portfolio.update"], "portfolio_account_scope": SCOPE},
                  {"permissions": ["knowledge.read"], "portfolio_account_scope": SCOPE},
                  {"permissions": ["portfolio.read"], "portfolio_account_scope": [SCOPE[0], SCOPE[0]]}):
        with pytest.raises(ValueError):
            read_grants([{"subject": OWNER, **grant}])


def test_local_portfolio_review_expires_before_the_session(tmp_path):
    async def exercise():
        current_time = time.time()
        state = tmp_path / "state"
        state.mkdir()
        checkpoints = seed_manual_accounts(tmp_path)
        sessions = LocalResearchSessions(state / "research.sqlite", read_grants([{
            "subject": OWNER, "permissions": ["portfolio.read", "portfolio.update"],
            "portfolio_account_scope": SCOPE[:1],
        }]), clock=lambda: current_time)
        sessions.initialize()
        password = token_urlsafe(32)
        sessions.set_password(OWNER, password)
        origin = "http://127.0.0.1:12345"
        app = create_local_research_app(sessions, port=12345, market_edition_database=state / "editions.sqlite",
                                        knowledge_for_scope={}.__getitem__,
                                        portfolio_stores=(checkpoints, NativeWriteStore(state / "portfolio-journal")))
        transport = httpx.ASGITransport(app=app, client=("127.0.0.1", 1234))
        async with httpx.AsyncClient(transport=transport, base_url=origin, trust_env=False) as client:
            auth = await client.post("/api/v1/local-session", headers={"Origin": origin},
                                     json={"subject": OWNER, "password": password})
            assert auth.status_code == 201
            headers = {"Origin": origin, "X-CSRF-Token": auth.json()["csrf"]}
            path = f"{API}/{PORTFOLIO}/{ACCOUNTS[0]}"
            initial = (await client.get(path)).json()
            response = await client.post(path + "/previews", headers=headers, json={
                "base_version": initial["version"], "source_id": "expiry", "batch": False,
                "snapshot_effective_at": {"value": "2026-09-19", "precision": "date_only"},
                "rows": [{"position_id": "position:005930", "quantity": 16}],
            })
            assert response.status_code == 201
            view = response.json()
            current_time = view["expires_at"]
            response = await client.post(view["review_path"], headers=headers,
                                         json={"action": "approve", "content_hash": view["content_hash"]})
            assert response.status_code == 410
            assert (await client.get("/api/v1/local-session")).status_code == 200
            assert (await client.get(path)).json() == initial
            assert len(checkpoints.read_all()) == 1

    asyncio.run(exercise())


def test_local_portfolio_write_and_restart(tmp_path):
    profile = tmp_path / "profile"
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    init(profile, port)
    config_path = profile / "config/profile.json"
    config = json.loads(config_path.read_text())
    config["grants"][0]["permissions"].extend(["portfolio.read", "portfolio.update"])
    config["grants"][0]["portfolio_account_scope"] = SCOPE[:2]
    config["grants"] += [
        {"subject": "reader", "permissions": ["portfolio.read"], "portfolio_account_scope": SCOPE[:1]},
        {"subject": "other", "permissions": ["portfolio.read", "portfolio.update"], "portfolio_account_scope": SCOPE[2:]},
    ]
    config_path.write_text(json.dumps(config))
    passwords = {subject: provision(profile, subject) for subject in (OWNER, "reader", "other")}
    checkpoints = seed_manual_accounts(profile)
    first, second, third = (f"{API}/{PORTFOLIO}/{account}" for account in ACCOUNTS)
    one = {"position_id": "position:005930", "quantity": 12}
    two = {"position_id": "position:000660", "quantity": 5}

    def client():
        return httpx.Client(base_url=origin, trust_env=False)

    def draft(state, rows, day, *, batch=False, source_id="statement"):
        return {"base_version": state["version"], "rows": rows, "batch": batch, "source_id": source_id,
                "snapshot_effective_at": {"value": f"2026-09-{day}", "precision": "date_only"}}

    def decide(http, view, csrf, *, action="approve", **override):
        return preview(http, view["review_path"], {"action": action, "content_hash": view["content_hash"], **override},
                       origin, csrf)

    try:
        cli(profile, "start")
        with client() as writer, client() as reader, client() as other, client() as another_session:
            assert writer.get(API).status_code == 401
            csrf = login(writer, OWNER, passwords[OWNER], origin)
            reader_csrf = login(reader, "reader", passwords["reader"], origin)
            other_csrf = login(other, "other", passwords["other"], origin)
            another_csrf = login(another_session, OWNER, passwords[OWNER], origin)
            assert writer.get(API).json() == {"accounts": SCOPE[:2], "can_update": True}
            assert writer.get(third).status_code == other.get(first).status_code == 404
            initial, beta = writer.get(first).json(), writer.get(second).json()
            request = draft(initial, [one], 18)
            assert preview(reader, first + "/previews", request, origin, reader_csrf).status_code == 403
            assert preview(writer, first + "/previews", {**request, "rows": [{
                "position_id": beta["positions"][0]["position_id"], "quantity": 99,
            }]}, origin, csrf).status_code == 404
            assert preview(writer, first + "/previews", request, origin, "bad").status_code == 403
            assert preview(writer, first + "/previews", request, "http://127.0.0.1:8090", csrf).status_code == 403
            assert writer.post(first + "/apply", json=request, headers={"Origin": origin}).status_code == 404
            cancelled = preview(writer, first + "/previews", request, origin, csrf).json()
            assert decide(writer, cancelled, csrf, action="cancel").status_code == 204
            assert decide(writer, cancelled, csrf).status_code == 410
            assert writer.get(first).json() == initial

            review = preview(writer, first + "/previews", request, origin, csrf).json()
            assert review["status"] == "review_required"
            assert len(review["differences"]) == 1
            assert writer.get(first).json() == initial
            assert decide(writer, review, csrf, content_hash="f" * 64).status_code == 409
            assert decide(other, review, other_csrf).status_code == 410
            assert decide(another_session, review, another_csrf).status_code == 410
            with ThreadPoolExecutor(2) as workers:
                receipts = list(workers.map(lambda _: decide(writer, review, csrf).json(), range(2)))
            assert receipts[0] == receipts[1]
            assert receipts[0]["status"] == "applied" and receipts[0]["read_back"]["matches"] is True
            changed = writer.get(first).json()
            assert changed["checkpoint_id"] == receipts[0]["checkpoint_id"]
            assert changed["positions"][0]["quantity"] == 12
            assert changed["positions"][1] == initial["positions"][1]
            assert writer.get(second).json()["positions"] == beta["positions"]
            assert len(checkpoints.read_all()) == 2
            assert preview(writer, first + "/previews", request, origin, csrf).status_code == 409
            repeat = preview(writer, first + "/previews", draft(changed, [one], 18), origin, csrf).json()
            assert repeat["status"] == "no_changes" and "review_id" not in repeat

            batch_rows = [{**one, "quantity": 14}, {**one, "quantity": 15}, two]
            batch_request = draft(changed, batch_rows, 19, batch=True)
            stale = preview(writer, first + "/previews", draft(changed, [two], 20), origin, csrf).json()
            batch = preview(writer, first + "/previews", batch_request, origin, csrf).json()
            assert [row["position_id"] for row in batch["differences"]] == [two["position_id"]]
            assert {(row["reason"], row.get("position_id") or row.get("cash_id")) for row in batch["unconfirmed"]} == {
                ("conflicting_values", one["position_id"]), ("not_observed", "cash-alpha"),
            }
            assert decide(writer, batch, csrf).status_code == 200
            assert decide(writer, stale, csrf).status_code == 409
            saved = writer.get(first).json()
            assert saved["positions"][0] == changed["positions"][0]
            assert saved["positions"][1]["quantity"] == 5
            assert saved["correction"]["rows"] == [{"position_id": one["position_id"]}]
            assert saved["cash"] == initial["cash"]
            correction = draft(saved, [{**one, "quantity": 14}], 19, batch=True)
            corrected = preview(writer, first + "/previews", correction, origin, csrf).json()
            assert corrected["resolved"] == [{"position_id": one["position_id"], "fields": ["quantity"]}]
            assert decide(writer, corrected, csrf).status_code == 200
            final = writer.get(first).json()
            assert final["positions"][1] == saved["positions"][1]
            assert final["positions"][0]["quantity"] == 14
            assert "correction" not in final
            pending = preview(writer, first + "/previews", draft(final, [one], 21), origin, csrf).json()
            cli(profile, "restart")
            assert decide(writer, pending, csrf).status_code == 410
        with client() as fresh:
            login(fresh, OWNER, passwords[OWNER], origin)
            assert fresh.get(first).json() == final
            assert fresh.get(second).json()["positions"] == beta["positions"]
            assert len(checkpoints.read_all()) == 4
    finally:
        cli(profile, "stop")
