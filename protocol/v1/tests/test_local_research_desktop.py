"""Exercise the desktop setup pipe without accessing the real WSL profile."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys

import httpx2 as httpx
import pytest

from protocol.v1.deployment import local_research, local_research_setup as setup
from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.tests.test_local_portfolio_http import ACCOUNTS, PORTFOLIO, SCOPE, seed_manual_accounts
from protocol.v1.tests.test_local_research_service import MARKET, OWNER, RESEARCH, cli, free_port, init, login, provision, seed_editions
from protocol.v1.transport.local_portfolio_http import API

pytestmark = pytest.mark.skipif(sys.platform != "linux" or not hasattr(os, "pidfd_open"),
                                reason="desktop setup requires Linux and pidfd support")


def wizard(profile, action, **data):
    return json.loads(cli(profile, "desktop-setup", action, input=json.dumps(data)).stdout)


def plan(port, **changes):
    return {"subject": OWNER, "port": port, "market_scope": None, "research_scope": None,
            "sources": {}, "accounts": [], "update": False, **changes}


def test_empty_profile_can_resume_and_log_in_without_materials(tmp_path):
    profile = tmp_path / "profile"
    port = free_port()
    assert wizard(profile, "status")["configured"] is False
    assert not profile.exists()
    proposed = plan(port)
    review = wizard(profile, "preview", plan=proposed)
    assert review["research_scope"] == "local-research"
    assert not (profile / "config/profile.json").exists()
    assert wizard(profile, "apply", plan=proposed, token="wrong")["error"] == "review_changed"
    first = wizard(profile, "apply", plan=proposed, token=review["token"])
    assert first["materials_required"] is False
    assert not first["users"][0]["password_registered"]
    assert wizard(profile, "apply", plan=proposed, token=review["token"])["error"] == "profile_changed"
    assert wizard(profile, "status")["profile_id"] == first["profile_id"]

    password = "synthetic local passphrase"
    mismatch = wizard(profile, "password", subject=OWNER, password=password, confirmation="wrong")
    assert mismatch == {"error": "invalid_password", "field": "password"}
    assert not (profile / "state/research.sqlite").exists()
    assert wizard(profile, "password", subject="unapproved", password=password, confirmation=password)["error"] == "invalid_subject"
    registered = wizard(profile, "password", subject=OWNER, password=password, confirmation=password)
    assert registered["users"][0]["password_registered"]
    database = profile / "state/research.sqlite"
    original = database.read_bytes()
    wizard(profile, "password", subject=OWNER, password="synthetic alternative", confirmation="synthetic alternative")
    assert database.read_bytes() == original
    start = ["desktop-start", "--port", str(port), "--profile-id", first["profile_id"]]
    cli(profile, *start[:-1], "f" * 32, expected=6)
    try:
        cli(profile, *start)
        cli(profile, *start, expected=7)
        assert wizard(profile, "status")["service"] == "running"
        origin = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=origin, trust_env=False) as client:
            login(client, OWNER, password, origin)
            assert client.get(API).status_code == 403
    finally:
        cli(profile, "stop")


def test_backup_inspection_conflicts_and_attachment_resume(tmp_path, monkeypatch, capsys):
    profile, approved = tmp_path / "profile", tmp_path / "approved"
    state = approved / "state"
    state.mkdir(parents=True)
    editions = state / "editions.sqlite"
    MarketEditionStore(editions).initialize()
    seed_editions(approved)
    seed_manual_accounts(approved)
    journal = state / setup.JOURNAL
    journal.touch()
    with socket.socket() as occupied:
        occupied.bind(("127.0.0.1", 0))
        occupied.listen()
        assert wizard(profile, "preview", plan=plan(occupied.getsockname()[1]))["error"] == "port_conflict"
    port = free_port()
    assert wizard(profile, "inspect", kind="editions", path=str(editions)) == {"scopes": [MARKET]}
    assert wizard(profile, "inspect", kind="editions", path=str(state / "wrong.sqlite"))["field"] == "editions"
    assert wizard(profile, "inspect", kind="research", path=str(editions))["error"] == "invalid_backup"
    accounts = wizard(profile, "inspect", kind="portfolio", path=str(state))["accounts"]
    assert {(row["portfolio_id"], row["account_id"]) for row in accounts} == {(PORTFOLIO, account) for account in ACCOUNTS}
    journal.write_text('{"invalid":true}\n')
    assert wizard(profile, "inspect", kind="portfolio", path=str(state))["error"] == "invalid_backup"
    journal.write_text("")
    selected = {"editions": str(editions), "portfolio": str(state)}
    proposed = plan(port, market_scope=MARKET, sources=selected, accounts=SCOPE[:1])
    assert wizard(profile, "preview", plan={**proposed, "market_scope": "wrong"})["field"] == "editions"
    assert wizard(profile, "preview", plan={**proposed, "accounts": [{**SCOPE[0], "account_id": "wrong"}]})["field"] == "portfolio"
    review = wizard(profile, "preview", plan=proposed)
    with closing(sqlite3.connect(editions)) as db:
        db.execute("PRAGMA user_version=8")
    assert wizard(profile, "apply", plan=proposed, token=review["token"])["error"] == "review_changed"
    review = wizard(profile, "preview", plan=proposed)

    link = os.link

    def interrupt(source, target, *args, **kwargs):
        if Path(target) == profile / "state" / setup.CHECKPOINT:
            raise OSError("simulated interruption")
        return link(source, target, *args, **kwargs)

    mask = os.umask(0o077)
    try:
        with monkeypatch.context() as isolated:
            payload = json.dumps({"plan": proposed, "token": review["token"]}).encode()
            isolated.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload)))
            isolated.setattr(os, "link", interrupt)
            assert local_research.main(["--root", str(profile), "desktop-setup", "apply"]) == 0
    finally:
        os.umask(mask)
    assert json.loads(capsys.readouterr().out)["error"] == "profile_error"
    assert wizard(profile, "status") == {"pending": True}
    assert (profile / "state/editions.sqlite").is_file()
    assert wizard(profile, "apply", plan=proposed, token=review["token"])["error"] == "resume_required"
    result = wizard(profile, "resume")
    assert result["users"][0]["accounts"] == SCOPE[:1]
    assert result["users"][0]["update"] is False
    assert wizard(profile, "resume") == result
    assert wizard(profile, "inspect", kind="editions", path=str(editions))["error"] == "existing_data"


def test_existing_profile_keeps_scopes_and_registered_credentials(tmp_path):
    profile = tmp_path / "existing"
    port = free_port()
    init(profile, port)
    provision(profile, OWNER)
    original = (profile / "config/profile.json").read_bytes()
    resumed = wizard(profile, "status")
    assert resumed["materials_required"]
    assert resumed["users"][0]["password_registered"]
    proposed = plan(port, market_scope=MARKET, research_scope=RESEARCH)
    assert wizard(profile, "preview", plan=proposed)["error"] == "required_backup"
    assert wizard(profile, "preview", plan={**proposed, "market_scope": "other"})["error"] == "profile_changed"
    assert (profile / "config/profile.json").read_bytes() == original
