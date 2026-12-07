"""Synthetic Linux service subprocess tests using the supported local HTTP profile."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time

import httpx2 as httpx
import pytest

from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.research_thesis_store import ThesisError
from protocol.v1.security.local_research_sessions import IDLE_SECONDS, LocalResearchSessions, read_grants
from protocol.v1.tests.test_gemini_market_edition_http import _publish
from protocol.v1.tests.test_mentor_history import _write
from protocol.v1.tools.analysis_method_fixture import CUTOFF, METHOD_ID, proposal
from protocol.v1.tools.serve_research_thesis_fixture import orders_proposals
from protocol.v1.transport.analysis_method_http import API as METHODS
from protocol.v1.transport.local_session_http import API as SESSIONS
from protocol.v1.transport.research_thesis_http import API as THESES

pytestmark = pytest.mark.skipif(sys.platform != "linux" or not hasattr(os, "pidfd_open"),
                                reason="local service requires Linux and pidfd support")
MODULE = "protocol.v1.deployment.local_research"
OWNER = "synthetic-owner"
RESEARCH = "synthetic:research"
MARKET = "synthetic:market"


def cli(root, *args, input=None, expected=0):
    result = subprocess.run([sys.executable, "-m", MODULE, "--root", str(root), *args],
                            input=input, text=True, capture_output=True, timeout=35)
    codes = (expected,) if isinstance(expected, int) else expected
    assert result.returncode in codes, result.stderr or result.stdout
    return result


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def init(root, port):
    cli(root, "init", "--port", str(port), "--subject", OWNER,
        "--research-scope", RESEARCH, "--market-scope", MARKET)


def provision(root, subject):
    password = secrets.token_urlsafe(32)
    cli(root, "password", subject, "--password-stdin", input=password + "\n")
    return password


def login(client, subject, password, origin):
    response = client.post(SESSIONS, json={"subject": subject, "password": password},
                           headers={"Origin": origin})
    assert response.status_code == 201
    assert "HttpOnly" in response.headers["set-cookie"] and "SameSite=strict" in response.headers["set-cookie"]
    return response.json()["csrf"]


def preview(client, path, payload, origin, csrf):
    return client.post(path, json=payload, headers={"Origin": origin, "X-CSRF-Token": csrf})


def approval(client, review, origin, csrf, **overrides):
    return client.post(review["review_path"], headers={"Origin": origin, "Accept": "application/json"},
                       data={"action": "approve", "content_hash": review["content_hash"], "csrf": csrf, **overrides})


def seed_editions(root):
    contract = Path(__file__).resolve().parents[3] / "docs/preopen-market-edition-contract.ko.md"
    edition = json.loads(re.search(r"```json\n(.*?)\n```", contract.read_text(encoding="utf-8"), re.S)[1])
    _publish(MarketEditionStore(root / "state/editions.sqlite"), edition, MARKET)
    return "/api/v1/market-editions/" + edition["edition_id"]


def test_local_product_http_and_restart(tmp_path):
    root, recovered = tmp_path / "profile", tmp_path / "recovered"
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    init(root, port)
    config_path = root / "config/profile.json"
    config = json.loads(config_path.read_text())
    owner = config["grants"][0]
    config["grants"] += [
        {"subject": "reader", "permissions": ["research_thesis.read"], "research_thesis_scope_id": RESEARCH},
        {**owner, "subject": "other", "research_thesis_scope_id": "synthetic:other",
         "market_edition_scope_id": "synthetic:other-market"},
    ]
    config_path.write_text(json.dumps(config))
    prior = config_path.read_bytes()
    endpoint = json.loads(cli(root, "endpoint").stdout)
    assert endpoint == {"port": port, "profile_id": config["profile_id"]}
    assert re.fullmatch(r"[0-9a-f]{32}", endpoint["profile_id"])
    cli(root, "init", "--subject", OWNER, "--research-scope", RESEARCH, "--market-scope", MARKET, expected=2)
    assert config_path.read_bytes() == prior
    cli(root, "start", expected=2)
    passwords = {subject: provision(root, subject) for subject in (OWNER, "reader", "other")}
    try:
        with ThreadPoolExecutor(max_workers=2) as workers:
            # One invocation wins the controller lock regardless of launch order.
            starts = list(workers.map(
                lambda _: subprocess.run([sys.executable, "-m", MODULE, "--root", str(root), "start"],
                                         text=True, capture_output=True, timeout=30), range(2)))
        assert sorted(job.returncode for job in starts) == [0, 2], [job.stderr for job in starts]
        cli(root, "status")
        assert "already running" in cli(root, "start", expected=2).stderr
        try:
            config_path.write_text(json.dumps({**config, "profile_id": secrets.token_hex(16)}))
            assert "differs" in cli(root, "status", expected=2).stderr
            assert "differs" in cli(root, "start", expected=2).stderr
            assert "differs" in cli(root, "restart", expected=2).stderr
            config_path.write_text(json.dumps({**config, "port": free_port()}))
            assert "differs" in cli(root, "status", expected=2).stderr
            config_path.write_text(json.dumps({**config, "port": 8091}))
            assert "fixtures" in cli(root, "restart", expected=2).stderr
        finally:
            config_path.write_bytes(prior)
        cli(root, "status")
        init(recovered, port)
        provision(recovered, OWNER)
        assert "reserve" in cli(recovered, "start", expected=2).stderr

        with (httpx.Client(base_url=origin, trust_env=False) as writer,
              httpx.Client(base_url=origin, trust_env=False) as reader,
              httpx.Client(base_url=origin, trust_env=False) as other):
            assert writer.get("/healthz").json() == {"status": "ok", "profile": "local-research", **endpoint}
            assert writer.get("/healthz", headers={"Host": "127.0.0.1:8090"}).status_code == 400
            assert writer.get("/healthz", headers={"Origin": "http://127.0.0.1:8091"}).status_code == 403
            assert writer.get(THESES).status_code == 401
            assert writer.get(THESES, headers={"Host": f"localhost:{port}"}).status_code == 400
            assert writer.get(THESES, headers={"Origin": "http://127.0.0.1:18090"}).status_code == 403
            assert writer.post(SESSIONS, json={"subject": OWNER, "password": passwords[OWNER]}).status_code == 403
            assert writer.post(SESSIONS, headers={"Origin": origin},
                               json={"subject": OWNER, "password": "incorrect"}).status_code == 401
            csrf = login(writer, OWNER, passwords[OWNER], origin)
            assert reader.get("/login").status_code == 200
            browser_login = reader.post("/login", data={"subject": "reader", "password": passwords["reader"]},
                                        headers={"Origin": origin})
            assert browser_login.status_code == 303
            assert reader.get(browser_login.headers["location"]).status_code == 200
            reader_csrf = reader.get(SESSIONS).json()["csrf"]
            other_csrf = login(other, "other", passwords["other"], origin)
            assert writer.get(THESES).json() == {"items": [], "next_after": None}
            assert writer.get(THESES, headers={"Authorization": "Bearer invalid"}).status_code == 401
            assert writer.get("/mcp").status_code == 404

            edition = seed_editions(root)
            assert writer.get(edition).status_code == 200
            assert reader.get(edition).status_code == 403
            assert other.get(edition).status_code == 404

            proposals = list(orders_proposals())
            thesis_id, base = proposals[0]
            thesis = f"{THESES}/{thesis_id}"
            path = thesis + "/previews"
            assert writer.post(path, json=base, headers={"Origin": origin}).status_code == 403
            assert preview(reader, path, base, origin, reader_csrf).status_code == 403
            view = preview(writer, path, base, origin, csrf)
            assert view.status_code == 201
            view = view.json()
            assert writer.get(thesis).status_code == 404
            assert writer.get(view["review_path"]).status_code == 200
            assert other.get(view["review_path"]).status_code == 404
            assert approval(writer, view, origin, csrf, action="cancel").status_code == 400
            assert approval(writer, view, origin, csrf, content_hash="other").status_code == 409
            assert writer.get(thesis).status_code == 404
            assert writer.post(SESSIONS + "/refresh", headers={"Origin": origin}).status_code == 403
            refreshed = writer.post(SESSIONS + "/refresh", headers={"Origin": origin, "X-CSRF-Token": csrf})
            assert refreshed.status_code == 200 and refreshed.json()["csrf"] == csrf
            assert approval(writer, view, origin, csrf).json()["version"] == 1
            assert approval(writer, view, origin, csrf).json()["status"] == "already_applied"
            latest = preview(writer, path, proposals[1][1], origin, csrf).json()
            assert approval(writer, latest, origin, csrf).json()["version"] == 2
            second = reader.get(thesis + "?version=2").json()
            assert second != reader.get(thesis + "?version=1").json()
            assert other.get(thesis + "?version=2").status_code == 404
            assert reader.get(thesis + "?account_id=synthetic:holder").status_code == 404

            knowledge = NativeKnowledgeStore(root / "state/knowledge" / RESEARCH)
            method_payload = deepcopy(proposal())
            for index, case in enumerate(method_payload["definition"]["cases"]):
                case["claim_id"] = _write(
                    knowledge, case["subject_ref"], f"Synthetic mentor event {index}.",
                    "2026-02-02T09:00:00+09:00", speaker=f"mentor-{'abc'[index]}",
                    meta={"source_role": "original"},
                )
            mentor = "/api/v1/mentor-history"
            params = {"subject_ref": "synthetic:a", "as_of": CUTOFF}
            assert writer.get(mentor, params=params).json()["matched_count"] == 1
            assert reader.get(mentor, params=params).status_code == 403
            assert other.get(mentor, params=params).json()["matched_count"] == 0
            method = f"{METHODS}/{METHOD_ID}"
            assert preview(other, method + "/previews", method_payload, origin, other_csrf).status_code == 400
            review = preview(writer, method + "/previews", method_payload, origin, csrf)
            assert review.status_code == 201, review.text
            assert approval(writer, review.json(), origin, csrf).json()["version"] == 1
            assert other.get(method).status_code == 404

            saved_token = reader.cookies.get(f"investkitchen_local_session_{port}")
            assert reader.post(SESSIONS + "/logout", headers={"Origin": origin}).status_code == 403
            assert reader.post(SESSIONS + "/logout",
                               headers={"Origin": origin, "X-CSRF-Token": reader_csrf,
                                        "Content-Type": "application/x-www-form-urlencoded"}).status_code == 204
            assert reader.get(THESES, headers={"Cookie": f"investkitchen_local_session_{port}={saved_token}"}).status_code == 401

            cli(root, "stop")
            cli(root, "status", expected=1)
            with pytest.raises(httpx.ConnectError):
                writer.get("/healthz")
            cli(root, "restart")
            assert json.loads(cli(root, "endpoint").stdout) == endpoint
            assert writer.get("/healthz").json()["profile_id"] == endpoint["profile_id"]
            login(writer, OWNER, passwords[OWNER], origin)
            assert writer.get(thesis + "?version=2").json() == second
            assert writer.get(edition).status_code == writer.get(method).status_code == 200
            cli(root, "revoke-sessions", expected=2)

            pid = json.loads((root / "run/process.json").read_text())["pid"]
            os.kill(pid, signal.SIGKILL)
            deadline = time.monotonic() + 3
            while cli(root, "status", expected=(0, 1, 2)).returncode != 1:
                assert time.monotonic() < deadline
            cli(root, "start")
            assert writer.get(thesis + "?version=2").json() == second

            cli(root, "stop")
            # Restore the stopped snapshot into a distinct, empty private root.
            restored = tmp_path / "snapshot"
            restored.mkdir(mode=0o700)
            for name in ("config", "state"):
                shutil.copytree(root / name, restored / name)
            try:
                cli(restored, "revoke-sessions")
                cli(restored, "start")
                assert writer.get(THESES).status_code == 401
                login(writer, OWNER, passwords[OWNER], origin)
                assert writer.get(thesis + "?version=2").json() == second
                assert writer.get(edition).status_code == writer.get(method).status_code == 200
            finally:
                cli(restored, "stop")
    finally:
        cli(root, "stop")


@pytest.mark.parametrize("port", ["1023", "65536", "not-a-port", "8091", "18090"])
def test_init_rejects_invalid_and_fixture_ports(tmp_path, port):
    root = tmp_path / "profile"
    cli(root, "init", "--port", port, "--subject", OWNER,
        "--research-scope", RESEARCH, "--market-scope", MARKET, expected=2)
    assert not (root / "config/profile.json").exists()


def test_legacy_profile_keeps_its_config_and_can_export_endpoint(tmp_path):
    root = tmp_path / "profile"
    cli(root, "init", "--subject", OWNER, "--research-scope", RESEARCH, "--market-scope", MARKET)
    config_path = root / "config/profile.json"
    config = json.loads(config_path.read_text())
    assert config["port"] == 8090
    del config["profile_id"]
    config_path.write_text(json.dumps(config))
    assert json.loads(cli(root, "endpoint").stdout) == {"port": 8090, "profile_id": None}
    # Use an isolated listener for the legacy file, preserving the same old schema.
    config["port"] = free_port()
    config_path.write_text(json.dumps(config))
    previous = config_path.read_bytes()
    provision(root, OWNER)
    try:
        cli(root, "start")
        cli(root, "status")
        endpoint = json.loads(cli(root, "endpoint").stdout)
        with httpx.Client(trust_env=False) as client:
            health = client.get(f'http://127.0.0.1:{config["port"]}/healthz').json()
        assert health == {"status": "ok", "profile": "local-research", **endpoint}
        assert config_path.read_bytes() == previous
    finally:
        cli(root, "stop")


def test_local_session_absolute_expiry_and_password_reset(tmp_path):
    grants = read_grants([{"subject": OWNER, "permissions": ["research_thesis.read"],
                          "research_thesis_scope_id": RESEARCH}])
    current = 1_000_000
    store = LocalResearchSessions(tmp_path / "research.sqlite", grants, clock=lambda: current)
    store.initialize()
    first_password, next_password = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    store.set_password(OWNER, first_password)
    token, (session, _) = store.login(OWNER, first_password, "")
    assert session["expires_at"] == current + IDLE_SECONDS
    current += IDLE_SECONDS
    with pytest.raises(ThesisError, match="session_required"):
        store.update(token, session["csrf"], logout=False)
    token, (session, _) = store.login(OWNER, first_password, "")
    while current + IDLE_SECONDS - 50 < session["absolute_expiry"]:
        current += IDLE_SECONDS - 50
        session, _ = store.update(token, session["csrf"], logout=False)
    assert session["expires_at"] == session["absolute_expiry"]
    current = session["absolute_expiry"]
    with pytest.raises(ThesisError, match="session_required"):
        store.update(token, session["csrf"], logout=False)
    token, _ = store.login(OWNER, first_password, "")
    store.set_password(OWNER, next_password)
    with pytest.raises(ThesisError, match="session_required"):
        store.identity(token)
    with pytest.raises(ThesisError, match="invalid_credentials"):
        store.login(OWNER, first_password, "")
    store.login(OWNER, next_password, "")
