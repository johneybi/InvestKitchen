"""Exercise the Codex SSH launcher locally with synthetic operator inputs."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys

import pytest

from protocol.v1.runtime.market_edition_reader import EDITION_TOOLS
from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.runtime.portfolio_authority_seed import seed_initial_portfolio_authority
from protocol.v1.tests.test_market_edition_reader import STREAM, examples
from protocol.v1.tests.test_mcp_stdio import _request
from protocol.v1.tests.test_portfolio_authority_seed import _portfolio, _tp, _write_bundle


ROOT = Path(__file__).resolve().parents[3]
LAUNCHER = Path("protocol/v1/deployment/tunnel_stdio_launcher.py")
MANIFEST = ROOT / "protocol/v1/fixtures/full-reference.instance.json"
MODE_KEY = "INVESTKITCHEN_CODEX_MARKET_EDITION_READ"
GRANT_KEY = "INVESTKITCHEN_CODEX_MARKET_EDITION_GRANT_HOST_FILE"
STATE_KEY = "INVESTKITCHEN_MARKET_EDITION_STATE_HOST"
SUMMARY = "get_market_edition"
EVIDENCE = "get_market_candidate_evidence"


@pytest.fixture
def ssh(tmp_path):
    personal, state = tmp_path / "personal", tmp_path / "state"
    _write_bundle(personal, _portfolio())
    seed_initial_portfolio_authority(
        personal_data_root=personal, native_store_root=state / "native-write",
        checkpoint_root=state / "portfolio-checkpoints", generated_at=_tp("2026-09-16T12:00:00Z"),
    )
    command = ["sh", str(ROOT / "deploy/synology/codex-mcp.sh")]
    env_file = tmp_path / "runtime-deploy.env"
    env = {
        "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "TMPDIR": str(tmp_path),
        "TRADEMIND_SYNOLOGY_ROOT": str(tmp_path), "TRADEMIND_RUNTIME_REPO_ROOT": str(ROOT),
        "TRADEMIND_PERSONAL_DATA_ROOT": str(personal), "TRADEMIND_STATE_ROOT": str(state),
        "INVESTKITCHEN_PYTHON_BIN": sys.executable, "INVESTKITCHEN_INSTANCE_MANIFEST": str(MANIFEST),
    }
    return command, env, env_file


@pytest.fixture
def edition_access(tmp_path):
    receiver_state = tmp_path / "receiver state"
    receiver_state.mkdir()
    store = MarketEditionStore(receiver_state / "editions.sqlite")
    store.initialize()
    grant = tmp_path / "codex read grant.json"
    grant.write_text(json.dumps({
        "instance_id": json.loads(MANIFEST.read_text(encoding="utf-8"))["instance_id"],
        "scope_id": "research", "permissions": ["market_edition.read"],
    }), encoding="utf-8")
    return store, grant


def _config(path, values):
    path.write_text("".join(f"{key}={value}\n" for key, value in values.items()), encoding="utf-8")


def _call(name, arguments):
    return _request("tools/call", {"name": name, "arguments": arguments})


def _tool_names(reply):
    return {row["name"] for row in reply["result"]["tools"]}


def _run(command, env, *requests):
    return subprocess.run(command, env=env, input="".join(json.dumps(row) + "\n" for row in requests),
                          text=True, encoding="utf-8", capture_output=True, timeout=20)


@pytest.mark.parametrize("core_enabled", [False, True], ids=["default", "core-only"])
def test_codex_edition_tools_require_codex_opt_in(ssh, edition_access, core_enabled):
    command, env, env_file = ssh
    store, core_grant = edition_access
    if core_enabled:
        _config(env_file, {
            "INVESTKITCHEN_MARKET_EDITION_READ": "enabled",
            "INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR": core_grant.parent,
            STATE_KEY: store.database.parent,
        })
    result = _run(command, env, _request("tools/list"), _call(SUMMARY, STREAM),
                  _call(EVIDENCE, {"edition_id": "fixture", "candidate_id": "KRX:000002"}))
    assert result.returncode == 0, result.stderr
    listed, summary, evidence = map(json.loads, result.stdout.splitlines())
    assert "list_portfolios" in _tool_names(listed)
    assert _tool_names(listed).isdisjoint(EDITION_TOOLS)
    assert "error" in summary and "error" in evidence


@pytest.mark.parametrize("connector_writes", ["disabled", "enabled"])
def test_codex_retains_configured_operations_with_edition_reads(ssh, edition_access, connector_writes):
    command, env, env_file = ssh
    store, grant = edition_access
    (Path(env["TRADEMIND_STATE_ROOT"]) / "session-exchange").mkdir()
    _config(env_file, {
        MODE_KEY: "enabled", GRANT_KEY: grant, STATE_KEY: store.database.parent,
        "INVESTKITCHEN_CONNECTOR_WRITES": connector_writes,
        "INVESTKITCHEN_CODEX_MONITOR_WRITES": "enabled",
        "INVESTKITCHEN_CODEX_SESSION_MATERIALIZATION": "enabled",
    })
    result = _run(command, env, _request("tools/list"),
                  _call("resolve_krx_securities", {"names": ["삼성전자"]}))
    assert result.returncode == 0, result.stderr
    listed, resolved = map(json.loads, result.stdout.splitlines())
    names = _tool_names(listed)
    assert EDITION_TOOLS <= names
    operations = {"preview_monitor_update", "apply_monitor_update",
                  "preview_session_materialization", "apply_session_materialization"}
    assert names & operations == (operations if connector_writes == "enabled" else set())
    assert resolved["result"]["structuredContent"]["data"]["results"][0]["status"] == "resolved"


def test_ssh_passes_only_operator_argv_to_scrubbed_child(ssh, edition_access, tmp_path):
    command, env, env_file = ssh
    store, grant = edition_access
    _config(env_file, {MODE_KEY: "enabled", GRANT_KEY: f'"{grant}"', STATE_KEY: f"'{store.database.parent}'"})

    # Run the real shell and scrub launcher with a final child that records execve inputs.
    runtime = tmp_path / "synthetic runtime"
    launcher = runtime / LAUNCHER
    launcher.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / LAUNCHER, launcher)
    child = runtime / "protocol/v1/transport/mcp_stdio.py"
    child.parent.mkdir()
    child.write_text(
        "import json, os, sys\n"
        "from pathlib import Path\n"
        "options = dict(zip(sys.argv[1::2], sys.argv[2::2]))\n"
        "write_grant = json.loads(Path(options['--write-grant']).read_text())\n"
        "print(json.dumps({'argv': sys.argv[1:], 'env': dict(os.environ), 'write_grant': write_grant}))\n",
        encoding="utf-8",
    )
    env.update(TRADEMIND_RUNTIME_REPO_ROOT=str(runtime), CONTROL_PLANE_API_KEY="synthetic-secret")
    supplied = ["--market-edition-read-grant", "caller-grant", "--scope-id", "caller-scope"]
    result = _run([*command, *supplied], env)
    assert result.returncode == 0, result.stderr
    captured = json.loads(result.stdout)
    argv = captured["argv"]
    assert argv[-4:] == ["--market-edition-read-grant", str(grant), "--market-edition-database", str(store.database)]
    assert all(arg not in argv for arg in supplied[1:])
    assert argv.count("--market-edition-read-grant") == argv.count("--market-edition-database") == 1
    assert "CONTROL_PLANE_API_KEY" not in captured["env"]
    assert captured["write_grant"]["permissions"] == captured["write_grant"]["tool_allowlist"] == []
    assert captured["write_grant"]["portfolio_scope"] == ["portfolio-alpha"]


@pytest.mark.parametrize("problem", [
    "missing-codex-key", "missing-file", "unreadable-file", "wrong-instance", "wrong-permission", "malformed",
])
def test_enabled_ssh_fails_closed_for_invalid_grant(ssh, edition_access, problem):
    command, env, env_file = ssh
    store, grant = edition_access
    core_grant = grant.with_name("core grant.json")
    shutil.copyfile(grant, core_grant)
    values = {MODE_KEY: "enabled", GRANT_KEY: grant, STATE_KEY: store.database.parent,
              "INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR": core_grant.parent}
    if problem == "missing-codex-key":
        del values[GRANT_KEY]
    elif problem == "missing-file":
        grant.unlink()
    elif problem == "unreadable-file":
        grant.chmod(0o000)
        if os.access(grant, os.R_OK):
            pytest.skip("the test account can bypass read mode bits")
    else:
        raw = json.loads(grant.read_text(encoding="utf-8"))
        if problem == "wrong-instance":
            raw["instance_id"] = "other-instance"
        elif problem == "wrong-permission":
            raw["permissions"].append("market_edition.publish")
        grant.write_text("{" if problem == "malformed" else json.dumps(raw), encoding="utf-8")
    _config(env_file, values)
    result = _run(command, env, _request("tools/list"))
    if problem in {"missing-codex-key", "missing-file", "unreadable-file"}:
        assert result.returncode == 2
        assert not result.stdout
        assert "MCP configuration error" in result.stderr
    else:
        assert result.returncode == 0
        names = _tool_names(json.loads(result.stdout))
        assert names.isdisjoint(EDITION_TOOLS) and "list_portfolios" in names
    assert str(grant) not in result.stderr


def _publish(store, edition, scope="research"):
    raw = json.dumps(edition, ensure_ascii=False).encode("utf-8")
    status, _ = store.accept(edition["edition_id"], sha256(raw).hexdigest(), raw,
                             lambda: {"scope_id": scope, "publisher_id": "fixture-publisher"})
    assert status == 201


def test_ssh_keeps_displayed_second_candidate_and_grant_scope(ssh, edition_access, examples):
    command, env, env_file = ssh
    store, grant = edition_access
    core_grant = grant.with_name("core read grant.json")
    core_grant.write_text(json.dumps({**json.loads(grant.read_text(encoding="utf-8")), "scope_id": "other"}),
                          encoding="utf-8")
    _config(env_file, {
        "INVESTKITCHEN_MARKET_EDITION_READ": "enabled",
        "INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR": core_grant.parent,
        STATE_KEY: store.database.parent,
    })
    env.update({MODE_KEY: "enabled", GRANT_KEY: str(grant)})

    first = examples[0]
    second = deepcopy(first["report"]["candidates"][0])
    second.update(candidate_id="KRX:000002", name="Synthetic second candidate")
    second["evidence"][0]["text"] = "Evidence for the original second candidate"
    first["report"]["candidates"].append(second)
    _publish(store, first)
    private_id = first["edition_id"][:-1] + "3"
    _publish(store, {**first, "edition_id": private_id}, scope="other")

    with subprocess.Popen(command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, encoding="utf-8") as child:
        def rpc(request):
            child.stdin.write(json.dumps(request) + "\n")
            child.stdin.flush()
            assert select.select([child.stdout], [], [], 20)[0], "SSH launcher did not return an MCP response"
            return json.loads(child.stdout.readline())

        try:
            listed = rpc(_request("tools/list"))["result"]["tools"]
            reads = {row["name"]: row for row in listed if row["name"] in EDITION_TOOLS}
            assert set(reads) == EDITION_TOOLS
            assert all(row["annotations"]["readOnlyHint"] for row in reads.values())
            assert all("scope_id" not in row["inputSchema"]["properties"] for row in reads.values())
            summary = rpc(_call(SUMMARY, STREAM))["result"]["structuredContent"]
            pinned = {"edition_id": summary["edition_id"], "candidate_id": summary["candidates"][1]["candidate_id"]}
            assert pinned == {"edition_id": first["edition_id"], "candidate_id": second["candidate_id"]}

            correction = deepcopy(first)
            correction.update(edition_id=first["edition_id"][:-1] + "2", parent_edition_id=pinned["edition_id"])
            correction["snapshot"]["snapshot_id"] = first["snapshot"]["snapshot_id"][:-1] + "2"
            correction["snapshot"]["sources"][0]["excerpt"] = "Revised excerpt"
            correction["report"]["candidates"].reverse()
            _publish(store, correction)
            assert rpc(_call(SUMMARY, STREAM))["result"]["structuredContent"]["edition_id"] == correction["edition_id"]

            detail = rpc(_call(EVIDENCE, pinned))["result"]["structuredContent"]
            assert detail["edition_id"] == pinned["edition_id"]
            assert detail["candidate_id"] == pinned["candidate_id"]
            assert detail["revision"] == 1
            assert detail["evidence"][0]["text"] == second["evidence"][0]["text"]
            assert detail["evidence"][0]["sources"] == first["snapshot"]["sources"]

            missing_date = {**STREAM, "trade_date": "2026-11-23"}
            assert rpc(_call(SUMMARY, missing_date))["result"]["structuredContent"] == {
                "status": "not_published", **missing_date,
            }
            for name, args in ((SUMMARY, {"edition_id": private_id}), (EVIDENCE, {**pinned, "edition_id": private_id})):
                assert rpc(_call(name, args))["result"]["structuredContent"] == {"status": "not_found"}
                assert rpc(_call(name, {**args, "scope_id": "other"}))["result"]["isError"]

            grant.unlink()
            assert _tool_names(rpc(_request("tools/list"))).isdisjoint(EDITION_TOOLS)
            assert "error" in rpc(_call(EVIDENCE, pinned))
        finally:
            _, stderr = child.communicate(timeout=20)
        assert child.returncode == 0, stderr
