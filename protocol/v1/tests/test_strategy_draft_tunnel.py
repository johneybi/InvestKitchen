from __future__ import annotations

import hashlib
import json
import os
import re
import select
import shlex
import subprocess
import sys
import time
from urllib.parse import urlsplit

import pytest
from starlette.testclient import TestClient

from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.native_write_store import NativeWriteStore
from protocol.v1.tests.test_advisory_plan_update import ROOT
from protocol.v1.tests.test_gemini_market_edition_http import SCOPE, STREAM, _data, _publish
from protocol.v1.tests.test_market_edition_ingest import edition, store
from protocol.v1.tests.test_mcp_confirmed_writes import _browser_form
from protocol.v1.tests.test_mcp_http import HEADERS, _config, _jwks, _jwt, _post, signing_key
from protocol.v1.tests.test_personal_data_migration import _synthetic_bundle, _write_json
from protocol.v1.tests.test_portfolio_update_service import _portfolio
from protocol.v1.tests.test_strategy_draft import ALPHA, BETA, update
from protocol.v1.transport import mcp_http
from protocol.v1.transport.mcp_confirmed_writes import WRITE_SCOPE, AutheliaBrowserIdentity
from protocol.v1.transport.strategy_draft_tools import APPLY_DRAFT, PREVIEW_DRAFT, READ_DRAFT


ORIGIN = "https://mcp.example.test"
MANIFEST = ROOT / "protocol/v1/fixtures/full-reference.instance.json"
ENTRYPOINT = ROOT / "deploy/synology/container-entrypoint.sh"
TUNNEL_TOOLS = {READ_DRAFT, PREVIEW_DRAFT, APPLY_DRAFT}
REPO_CONFIG = ROOT / "deploy/synology/account-bindings.example.json"


@pytest.fixture
def tunnel_config(tmp_path):
    raw = {"approval_origin": ORIGIN, "browser_username": "fixture-owner", "subject_user_id": "fixture-reader",
           "read_account_scope": [ALPHA], "save_account_scope": [ALPHA]}
    config = tmp_path / "access.json"
    _write_json(config, raw)
    personal = _synthetic_bundle(tmp_path / "personal")
    portfolio = _portfolio()
    portfolio["accounts"].append({**portfolio["accounts"][0], "account_id": BETA["account_id"], "display_name": "Synthetic Beta"})
    data = _write_json(personal / "portfolios/portfolio-alpha.json", portfolio)
    manifest = personal / "personal-data-manifest.json"
    value = json.loads(manifest.read_text())
    value["files"][0].update(sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data))
    _write_json(manifest, value)
    state = tmp_path / "state"
    return config, raw, personal, state


def _capture_entrypoint(tmp_path, config, personal, state, mode):
    stub = tmp_path / "tunnel-argv"
    stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
    stub.chmod(0o700)
    entrypoint = tmp_path / "entrypoint.sh"
    source = ENTRYPOINT.read_text(encoding="utf-8")
    entrypoint.write_text(source.replace("/usr/bin/tunnel-client-runtime", str(stub))
                         .replace("/app/protocol/v1/fixtures/full-reference.instance.json", str(MANIFEST))
                         .replace("/tmp/investkitchen-instance-manifest.json", str(tmp_path / "instance.json")))
    control_plane = tmp_path / "control-plane"
    control_plane.write_text("synthetic-key")
    return subprocess.run(["sh", str(entrypoint)], cwd=ROOT, text=True, capture_output=True, check=False, timeout=15,
                          env={**os.environ, "TRADEMIND_TUNNEL_ID": "tunnel_fixture", "CONTROL_PLANE_API_KEY_FILE": str(control_plane),
                               "TRADEMIND_PERSONAL_DATA_ROOT": str(personal), "TRADEMIND_STATE_ROOT": str(state),
                               "INVESTKITCHEN_STRATEGY_DRAFTS": mode, "INVESTKITCHEN_STRATEGY_DRAFT_CONFIG_FILE": str(config)})


def _mcp_command(captured):
    assert captured.returncode == 0, captured.stderr
    command = next(line for line in captured.stdout.splitlines() if line.startswith("command="))
    assert command.endswith(",channel=main") and "synthetic-key" not in command
    args = shlex.split(command.removeprefix("command=").removesuffix(",channel=main"))
    return [sys.executable, *(arg.replace("/app", str(ROOT), 1) if arg.startswith("/app") else arg for arg in args[1:])]


def _mcp(command, method, params=None):
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
    request = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"_meta": meta, **(params or {})}}
    result = subprocess.run(command, input=json.dumps(request) + "\n", cwd=ROOT, text=True, capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _call(command, name, arguments):
    result = _mcp(command, "tools/call", {"name": name, "arguments": arguments})
    return result["result"]["structuredContent"]


def _apply(command, preview):
    return _call(command, APPLY_DRAFT, {key: preview[key] for key in ("preview_id", "confirmation")})


@pytest.fixture
def approval_app(tunnel_config, tmp_path, monkeypatch, signing_key, store, edition):
    config, _, personal, state = tunnel_config
    resource_raw = _config().model_dump()
    resource_raw["grants"] = [resource_raw["grants"][0]]
    read_grant = resource_raw["grants"][0]
    read_grant["permissions"] = (*read_grant["permissions"], "plan.read", "market_edition.read")
    read_grant["market_edition_scope_id"] = SCOPE
    _publish(store, edition)
    oauth = tmp_path / "oauth.json"
    _write_json(oauth, resource_raw)
    jwks = tmp_path / "jwks.json"
    _write_json(jwks, _jwks(signing_key))
    write_config = tmp_path / "write.json"
    _write_json(write_config, {"authelia_authz_url": "http://127.0.0.1:19091/api/authz/forward-auth",
                               "approval_mode": "approve_and_apply",
                               "grants": [{"subject": "fixture-reader", "client_id": "gemini-fixture",
                                           "browser_username": "fixture-owner", "permissions": ["plan.update"],
                                           "portfolio_scope": [ALPHA["portfolio_id"]], "expires_at": "2099-01-01T00:00:00Z"}]})
    native = tmp_path / "native"
    NativeWriteStore(native).read_journal()
    NativeKnowledgeStore(native).read_journal()
    argv = ["mcp_http", "--oauth-config", str(oauth), "--public-jwks", str(jwks), "--manifest", str(MANIFEST),
            "--personal-data-root", str(personal), "--native-store-root", str(native),
            "--advisory-plan-root", str(tmp_path / "plans"), "--write-config", str(write_config),
            "--approval-store-root", str(tmp_path / "http-approvals"), "--write-input-format", "json-string",
            "--market-edition-database", str(store.database), "--tunnel-draft-config", str(config),
            "--tunnel-draft-review-root", str(state / "strategy-draft-reviews")]
    apps = []
    monkeypatch.setattr(mcp_http.uvicorn, "run", lambda app, **_: apps.append(app))
    monkeypatch.setattr(AutheliaBrowserIdentity, "__call__", lambda self, request: request.cookies.get("fixture-session"))
    monkeypatch.setattr(sys, "argv", argv)
    assert mcp_http.main() == 0
    with TestClient(apps.pop(), base_url=ORIGIN) as client:
        headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, scope="investkitchen.read " + WRITE_SCOPE)}
        yield client, headers


def test_tunnel_browser_approval_and_fresh_stdio_session(tmp_path, tunnel_config, approval_app, edition):
    config, _, personal, state = tunnel_config
    command = _mcp_command(_capture_entrypoint(tmp_path, config, personal, state, "enabled"))
    client, auth = approval_app
    http_tools = _post(client, "tools/list", headers=auth).json()["result"]["tools"]
    assert {"get_active_plans", "preview_plan_update", "apply_plan_update"} <= {row["name"] for row in http_tools}
    assert TUNNEL_TOOLS.isdisjoint(row["name"] for row in http_tools)
    assert _data(client, auth, "get_market_edition", STREAM)["edition_id"] == edition["edition_id"]
    tools = _mcp(command, "tools/list")["result"]["tools"]
    assert TUNNEL_TOOLS <= {row["name"] for row in tools}
    assert "preview_plan_update" not in {row["name"] for row in tools}
    assert _call(command, READ_DRAFT, ALPHA)["status"] == "not_found"
    assert _call(command, READ_DRAFT, BETA)["error_code"] == "strategy_draft_scope_denied"
    assert _call(command, PREVIEW_DRAFT, {"update": update(BETA)})["error_code"] == "strategy_draft_scope_denied"

    preview = _call(command, PREVIEW_DRAFT, {"update": update()})
    assert preview["approval_state"] == "awaiting_authenticated_browser_approval"
    assert preview["approval_requirement"]["model_may_approve"] is False
    path = urlsplit(preview["approval_url"]).path
    assert re.fullmatch(r"/approve/[A-Za-z0-9_-]{43}", path)
    assert _apply(command, preview)["error_code"] == "strategy_draft_browser_approval_required"
    assert client.get(path, follow_redirects=False).status_code == 303
    assert client.post(path, data={"decision": "approve"}, headers={**auth, "Origin": ORIGIN}).status_code == 401
    client.cookies.set("fixture-session", "different-owner")
    assert client.get(path).status_code == 404
    path, form = _browser_form(client, preview)
    page = client.get(path)
    assert preview["candidate_digest"] in page.text and ALPHA["account_id"] in page.text
    assert client.post(path, data=form, headers={"Origin": "https://elsewhere.example.test"}).status_code == 403
    assert client.post(path, data={**form, "csrf": "forged"}, headers={"Origin": ORIGIN}).status_code == 403
    assert client.post(path, data=form, headers={"Origin": ORIGIN}).status_code == 200
    assert not (state / "strategy-drafts").exists()
    assert client.post(path, data=form, headers={"Origin": ORIGIN}).status_code == 409
    approval_journal = state / "strategy-draft-reviews/trusted-approvals/approval-journal.jsonl"
    row = json.loads(approval_journal.read_text())
    assert row["approval"]["approval_method"] == "authenticated_browser_review"
    assert row["approval"]["approved_payload_digest"] == preview["candidate_digest"]
    assert row["approval"]["target"] == {**ALPHA, "topic_id": preview["update"]["topic_id"]}
    applied = _apply(command, preview)
    assert applied["status"] == "applied" and applied["read_back"] == {"matches": True}
    # A new stdio process represents a fresh web conversation with no preview state in memory.
    assert _call(command, READ_DRAFT, ALPHA)["saved"] == applied["saved"]
    assert _call(command, PREVIEW_DRAFT, {"update": update()})["status"] == "already_saved"
    assert _apply(command, preview)["error_code"] == "strategy_draft_preview_not_found_or_expired"
    assert _call(command, READ_DRAFT, BETA)["error_code"] == "strategy_draft_scope_denied"


def test_default_read_only_and_missing_access_config_fail_closed(tmp_path, tunnel_config):
    config, raw, personal, state = tunnel_config
    disabled = _mcp_command(_capture_entrypoint(tmp_path, REPO_CONFIG, personal, state, "disabled"))
    assert not any(arg.startswith("--strategy-draft-") for arg in disabled)
    assert TUNNEL_TOOLS.isdisjoint(row["name"] for row in _mcp(disabled, "tools/list")["result"]["tools"])
    for missing in (REPO_CONFIG, tmp_path / "missing.json"):
        rejected = _capture_entrypoint(tmp_path, missing, personal, state, "enabled")
        assert rejected.returncode == 2 and not rejected.stdout
    command = _mcp_command(_capture_entrypoint(tmp_path, config, personal, state, "enabled"))
    rejected = subprocess.run([*command, "--read-only-stores"], input="", cwd=ROOT, text=True,
                              capture_output=True, timeout=15)
    assert rejected.returncode == 2 and not rejected.stdout
    _write_json(config, {**raw, "save_account_scope": []})
    readonly = _mcp_command(_capture_entrypoint(tmp_path, config, personal, state, "enabled"))
    assert TUNNEL_TOOLS & {row["name"] for row in _mcp(readonly, "tools/list")["result"]["tools"]} == {READ_DRAFT}
    assert _call(readonly, READ_DRAFT, ALPHA)["status"] == "not_found"
    assert _mcp(readonly, "tools/call", {"name": PREVIEW_DRAFT, "arguments": {"update": update()}})["error"]
    assert not (state / "strategy-draft-reviews").exists()


def test_browser_rejection_and_changed_scope_do_not_authorize_apply(tmp_path, tunnel_config, approval_app):
    config, raw, personal, state = tunnel_config
    command = _mcp_command(_capture_entrypoint(tmp_path, config, personal, state, "enabled"))
    client, _ = approval_app
    rejected = _call(command, PREVIEW_DRAFT, {"update": update()})
    path, form = _browser_form(client, rejected)
    assert client.post(path, data={**form, "decision": "reject"}, headers={"Origin": ORIGIN}).status_code == 200
    assert _apply(command, rejected)["error_code"] == "strategy_draft_preview_not_found_or_expired"
    preview = _call(command, PREVIEW_DRAFT, {"update": update()})
    path, form = _browser_form(client, preview)
    assert client.post(path, data=form, headers={"Origin": ORIGIN}).status_code == 200
    _write_json(config, {**raw, "read_account_scope": [ALPHA, BETA], "save_account_scope": [BETA]})
    assert _apply(command, preview)["error_code"] == "strategy_draft_preview_not_found_or_expired"
    assert _call(command, READ_DRAFT, ALPHA)["status"] == "not_found"


def test_nas_backup_approval_requires_interactive_tty(tmp_path, tunnel_config):
    pty = pytest.importorskip("pty")
    config, _, personal, state = tunnel_config
    command = _mcp_command(_capture_entrypoint(tmp_path, config, personal, state, "enabled"))
    preview = _call(command, PREVIEW_DRAFT, {"update": update()})
    operator_command = [sys.executable, "-m", "protocol.v1.deployment.strategy_draft_tunnel", "approve", preview["preview_id"],
                        "--config", str(config), "--state-root", str(state)]
    non_tty = subprocess.run(operator_command, input=preview["confirmation"] + "\n", text=True,
                             capture_output=True, timeout=15, cwd=ROOT)
    assert non_tty.returncode == 2 and "requires_tty" in non_tty.stderr
    assert _apply(command, preview)["error_code"] == "strategy_draft_browser_approval_required"
    master, slave = pty.openpty()
    try:
        with subprocess.Popen(operator_command, stdin=slave, stdout=slave, stderr=slave, cwd=ROOT) as process:
            output = bytearray()
            deadline = time.monotonic() + 10
            try:
                while b"Type the exact confirmation" not in output and time.monotonic() < deadline:
                    if select.select([master], [], [], 0.2)[0]:
                        output.extend(os.read(master, 4096))
                assert preview["candidate_digest"].encode() in output
                assert b"Type the exact confirmation" in output
                os.write(master, (preview["confirmation"] + "\n").encode())
                assert process.wait(timeout=10) == 0
            finally:
                if process.poll() is None:
                    process.terminate()
    finally:
        os.close(master)
        os.close(slave)
    assert _apply(command, preview)["status"] == "applied"
