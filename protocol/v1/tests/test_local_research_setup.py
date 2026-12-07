"""Exercise local onboarding, data admission and recovery with synthetic data only."""
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import socket
import sys

import httpx2 as httpx
import pytest

from protocol.v1.deployment import local_research, local_research_setup
from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.tests.test_local_portfolio_http import ACCOUNTS, PORTFOLIO, SCOPE, seed_manual_accounts
from protocol.v1.tests.test_local_research_service import (
    MARKET, OWNER, RESEARCH, SESSIONS, THESES, approval, cli, free_port, init, login, preview,
    provision, seed_editions,
)
from protocol.v1.tools.serve_research_thesis_fixture import orders_proposals
from protocol.v1.transport.local_portfolio_http import API


pytestmark = pytest.mark.skipif(sys.platform != "linux" or not hasattr(os, "pidfd_open"),
                                reason="local service requires Linux and pidfd support")


def readiness(profile, code, state):
    details = json.loads(cli(profile, "readiness", expected=code).stdout)
    assert details["state"] == state
    return details


def test_first_use_preserves_the_profile(tmp_path, monkeypatch):
    root = tmp_path / "profile"
    assert readiness(root, 3, "user_input_required")["profile"] == "unconfigured"
    cli(root, "prepare")
    cli(root, "prepare")
    assert root.stat().st_mode & 0o777 == 0o700
    assert readiness(root, 3, "user_input_required")["login"] == "unregistered"
    port = free_port()
    setup = ["--root", str(root), "setup", "--port", str(port)]
    entries = iter([OWNER, RESEARCH, MARKET])
    monkeypatch.setattr(local_research_setup, "local_input", lambda _: next(entries))
    mask = os.umask(0o077)
    try:
        assert local_research.main(setup) == 0
        config = root / "config/profile.json"
        original = config.read_bytes()
        assert local_research.main(setup) == 0
        assert config.read_bytes() == original
    finally:
        os.umask(mask)
    assert config.stat().st_mode & 0o777 == 0o600
    assert readiness(root, 3, "user_input_required")["login"] == "unregistered"
    provision(root, OWNER)
    entries = iter([OWNER])
    credentials = root / "state/research.sqlite"
    prior_credentials = credentials.read_bytes()
    mask = os.umask(0o077)
    try:
        assert local_research.main(["--root", str(root), "password"]) == 0
    finally:
        os.umask(mask)
    assert credentials.read_bytes() == prior_credentials
    assert readiness(root, 1, "stopped")["editions"] == "unregistered"
    name = cli(root, "backup").stdout.strip()
    assert (root / "backups" / name / "config/profile.json").read_bytes() == original


def test_desktop_start_requires_matching_prepared_profile(tmp_path):
    root = tmp_path / "profile"
    port = free_port()
    init(root, port)
    endpoint = json.loads(cli(root, "endpoint").stdout)
    start = ["desktop-start", "--port", str(port), "--profile-id", endpoint["profile_id"]]
    cli(root, *start, expected=3)
    provision(root, OWNER)
    cli(root, *start, expected=3)
    cli(root, *start[:-1], "f" * 32, expected=6)
    cli(root, "status", expected=1)

    # Prepare and stop a valid data set. A WSL-only listener must survive a failed bind.
    setup_source = tmp_path / "approved"
    db = setup_source / "state" / "editions.sqlite"
    db.parent.mkdir(parents=True)
    MarketEditionStore(db).initialize()
    seed_editions(setup_source)
    seed_manual_accounts(setup_source)
    (setup_source / "state" / local_research_setup.JOURNAL).touch()
    selection = {"editions": str(db), "portfolio": {
        "backup": str(setup_source / "state"), "subject": OWNER,
        "accounts": SCOPE[:1], "update": True,
    }}
    cli(root, "attach", "--stdin", input=json.dumps(selection))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", port))
        listener.listen()
        cli(root, *start, expected=4)
        assert listener.getsockname()[1] == port
        cli(root, "status", expected=1)
    try:
        cli(root, *start)
        cli(root, *start, expected=7)
        assert readiness(root, 0, "ready")["service"] == "running"
    finally:
        cli(root, "stop")


def test_attach_checks_scope_and_can_resume_without_overwriting(tmp_path, monkeypatch):
    root = tmp_path / "profile"
    approved = tmp_path / "approved"
    (approved / "state").mkdir(parents=True)
    edition_database = approved / "state/editions.sqlite"
    MarketEditionStore(edition_database).initialize()
    edition_api = seed_editions(approved)
    checkpoints = seed_manual_accounts(approved)
    portfolio = approved / "state"
    journal = portfolio / local_research_setup.JOURNAL
    journal.touch()
    original_portfolio = checkpoints.journal_path.read_bytes()
    port = free_port()
    init(root, port)
    password = provision(root, OWNER)
    config = root / "config/profile.json"
    before = config.read_bytes()
    original_research = (root / "state/research.sqlite").read_bytes()
    selection = {
        "editions": str(edition_database),
        "portfolio": {"backup": str(portfolio), "subject": OWNER, "accounts": SCOPE[:1], "update": True},
    }
    bad_account = {**selection["portfolio"], "accounts": [{**SCOPE[0], "account_id": "unknown"}]}
    cli(root, "attach", "--stdin", input=json.dumps({**selection, "portfolio": bad_account}), expected=2)
    journal.write_text('{"invalid":"no commit id"}\n')
    cli(root, "attach", "--stdin", input=json.dumps(selection), expected=2)
    journal.write_text("")
    unapproved = tmp_path / "unapproved"
    init(unapproved, free_port())
    unrelated = unapproved / "config/profile.json"
    other_config = json.loads(unrelated.read_text())
    other_config["grants"][0]["market_edition_scope_id"] = "unapproved"
    unrelated.write_text(json.dumps(other_config))
    cli(unapproved, "attach", "--stdin", input=json.dumps({"editions": selection["editions"]}), expected=2)
    assert not (unapproved / "state/editions.sqlite").exists()
    assert config.read_bytes() == before

    link = os.link

    def interrupt(source, destination, *args, **kwargs):
        if Path(destination) == root / "state" / local_research_setup.CHECKPOINT:
            raise OSError("simulated interruption")
        return link(source, destination, *args, **kwargs)

    mask = os.umask(0o077)
    try:
        with monkeypatch.context() as mock:
            mock.setattr(sys, "stdin", StringIO(json.dumps(selection)))
            mock.setattr(os, "link", interrupt)
            args = ["--root", str(root), "attach", "--stdin"]
            assert local_research.main(args) == 2
    finally:
        os.umask(mask)
    assert (root / "state/editions.sqlite").exists()
    assert config.read_bytes() == before
    readiness(root, 2, "error")
    cli(root, "start", expected=2)
    cli(root, "attach", "--resume")
    assert readiness(root, 1, "stopped")["portfolio"] == "registered"
    cli(root, "attach", "--stdin", input=json.dumps(selection), expected=2)
    assert (root / "state/research.sqlite").read_bytes() == original_research
    assert checkpoints.journal_path.read_bytes() == original_portfolio
    assert journal.read_bytes() == b""
    (previous,) = (root / "backups").glob("backup-*")
    assert (previous / "config/profile.json").read_bytes() == before
    assert (previous / "state/research.sqlite").read_bytes() == original_research
    origin = f"http://127.0.0.1:{port}"
    archive = tmp_path / "restored"
    try:
        cli(root, "start")
        cli(root, "start", expected=2)
        assert readiness(root, 0, "ready")["service"] == "running"
        with httpx.Client(base_url=origin, trust_env=False) as http:
            login(http, OWNER, password, origin)
            assert http.get(edition_api).status_code == 200
            assert http.get(API).json() == {"accounts": SCOPE[:1], "can_update": True}
            assert http.get(f"{API}/{PORTFOLIO}/{ACCOUNTS[0]}").status_code == 200
            assert http.get(f"{API}/{PORTFOLIO}/{ACCOUNTS[1]}").status_code == 404
        cli(root, "stop")
        backup = root / "backups" / cli(root, "backup").stdout.strip()
        shutil.copytree(backup, archive)
        cli(archive, "revoke-sessions")
        cli(archive, "start")
        assert readiness(archive, 0, "ready")["service"] == "running"
        with httpx.Client(base_url=origin, trust_env=False) as http:
            login(http, OWNER, password, origin)
            assert http.get(edition_api).status_code == 200
            assert http.get(API).json()["accounts"] == SCOPE[:1]
    finally:
        if archive.exists():
            cli(archive, "stop")
        cli(root, "stop")


def test_attach_research_preserves_approved_versions_and_requires_a_new_login(tmp_path):
    source = tmp_path / "source"
    target = tmp_path / "target"
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    init(source, port)
    init(target, port)
    prior_password = provision(source, OWNER)
    identifier, proposal = next(iter(orders_proposals()))
    thesis = f"{THESES}/{identifier}"
    try:
        cli(source, "start")
        running = readiness(source, 3, "user_input_required")
        assert running["service"] == "running"
        with httpx.Client(base_url=origin, trust_env=False) as http:
            csrf = login(http, OWNER, prior_password, origin)
            view = preview(http, thesis + "/previews", proposal, origin, csrf)
            assert view.status_code == 201
            assert approval(http, view.json(), origin, csrf).status_code == 200
            approved = http.get(thesis).json()
    finally:
        cli(source, "stop")
    backup = source / "backups" / cli(source, "backup").stdout.strip()
    database = backup / "state/research.sqlite"
    original = database.read_bytes()
    cli(target, "attach", "--stdin", input=json.dumps({"research": str(database)}))
    initial = readiness(target, 3, "user_input_required")
    assert initial["research"] == "registered" and initial["login"] == "unregistered"
    assert database.read_bytes() == original
    cli(target, "start", expected=2)
    password = provision(target, OWNER)
    try:
        cli(target, "start")
        with httpx.Client(base_url=origin, trust_env=False) as http:
            old = http.post(SESSIONS, json={"subject": OWNER, "password": prior_password}, headers={"Origin": origin})
            assert old.status_code == 401
            login(http, OWNER, password, origin)
            assert http.get(thesis).json() == approved
    finally:
        cli(target, "stop")
