"""Regression tests for scoped Synology client releases."""

import io
import json
from pathlib import Path
import runpy
import stat
import sys
import tarfile
from types import SimpleNamespace

import pytest

SYNOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNOL))

import ik_release
from release_common import ReleaseError

CONTROLLER = runpy.run_path(str(SYNOL / "deploy-clients.py"))
SOURCE = "b" * 40


def test_gemini_scope_extends_existing_identity_only():
    oauth = {"grants": [{"subject": "subject", "client_id": "client", "permissions": ["portfolio.read"]}]}
    writes = {"grants": [{"subject": "subject", "client_id": "client", "permissions": ["portfolio.update"]}]}
    grant = {"scope_id": "scope"}
    result = json.loads(CONTROLLER["oauth_with_edition"](oauth, writes, grant))
    assert result["grants"] == [{
        "subject": "subject", "client_id": "client", "permissions": ["portfolio.read", "market_edition.read"],
        "market_edition_scope_id": "scope",
    }]
    with pytest.raises(ReleaseError, match="identity_mismatch"):
        CONTROLLER["oauth_with_edition"](oauth, {"grants": [{"subject": "other", "client_id": "client"}]}, grant)
    with pytest.raises(ReleaseError, match="scope_changed"):
        CONTROLLER["oauth_with_edition"](oauth, writes, {"scope_id": "other"})


@pytest.mark.skipif(sys.platform == "win32", reason="archive extraction uses POSIX file permissions")
@pytest.mark.parametrize("member", ("../escape", "/protocol/escape", "protocol/v1/fixtures/generated/secret"))
def test_source_extraction_rejects_unsafe_release_member(tmp_path, member):
    source = tmp_path / "source.tar"
    with tarfile.open(source, "w", pax_headers={"comment": SOURCE}) as archive:
        info = tarfile.TarInfo(member)
        info.size = 1
        archive.addfile(info, io.BytesIO(b"a"))
    with pytest.raises(ReleaseError, match="client_archive_member_invalid"):
        CONTROLLER["extract"](source, tmp_path / "release", SOURCE)


def test_codex_wrapper_preserves_present_operations_without_adding_new_writes(tmp_path):
    base = b'#!/bin/sh\nREPO=/old\nexport INVESTKITCHEN_CONNECTOR_WRITES=enabled\nexec sh "$REPO/deploy/synology/codex-mcp.sh" "$@"\n'
    tools = {"preview_monitor_update", "apply_monitor_update"}
    rendered = CONTROLLER["codex_wrapper"](
        base, tmp_path / "release", tmp_path / "editions.sqlite", tmp_path / "read.json", tools,
    )
    assert b"INVESTKITCHEN_CONNECTOR_WRITES=enabled" in rendered
    assert b"INVESTKITCHEN_CODEX_MONITOR_WRITES=enabled" in rendered
    assert b"INVESTKITCHEN_CODEX_SESSION_MATERIALIZATION" not in rendered


def test_apply_passes_exact_release_run_through_argument_free_wrapper():
    seen = []

    def command(args, **kwargs):
        seen.append((args, kwargs))

    ik_release.Nas("nas", command=command, target="clients").apply(421)
    (args, kwargs), = seen
    assert args[-4:] == ["nas", "sudo", "-n", "/usr/local/sbin/ik-deploy-clients-apply"]
    assert kwargs["body"] == b"421\n"


def test_client_package_records_initial_rollback_and_archive_digest(tmp_path, monkeypatch):
    package = runpy.run_path(str(SYNOL / "build-release.py"))["package"]
    monkeypatch.setitem(package.__globals__, "selection", lambda: SOURCE)
    for key, value in {
        "TARGET": "clients", "ROLLBACK_FROM": "none", "GITHUB_RUN_ID": "421",
        "GITHUB_REPOSITORY": "example/InvestKitchen", "GITHUB_SHA": "a" * 40,
    }.items():
        monkeypatch.setenv(key, value)

    def archive(args, *, check):
        assert check and args[-3:] == [SOURCE, "protocol", "deploy/synology/codex-mcp.sh"]
        Path(args[args.index("-o") + 1]).write_bytes(b"archive")

    monkeypatch.setattr(package.__globals__["subprocess"], "run", archive)
    output = tmp_path / "package"
    package(output)
    manifest = json.loads((output / "manifest.json").read_bytes())
    assert manifest["rollback_from"] == "none"
    assert manifest["source_sha"] == SOURCE
    assert manifest["source_sha256"] == package.__globals__["digest"](output / "source.tar")
    assert set(path.name for path in output.iterdir()) == {"manifest.json", "source.tar"}


def test_clients_cannot_apply_the_wrong_running_baseline():
    github = SimpleNamespace(
        run=lambda _: {"status": "completed", "conclusion": "success"},
        release_pair=lambda *args: (SOURCE, "none", SOURCE),
        require_ancestor=lambda *_: None,
        main_head=lambda: SOURCE,
    )
    nas = SimpleNamespace(status=lambda: {"pending": None, "current": "a" * 40})
    with pytest.raises(ReleaseError, match="baseline"):
        ik_release.apply_clients(github, nas, 421, 12)


def test_failed_live_codex_query_restores_both_launchers(tmp_path, monkeypatch):
    deployment_type = CONTROLLER["Deployment"]
    namespace = deployment_type.cutover.__globals__
    dropin = tmp_path / "gemini.conf"
    monkeypatch.setitem(namespace, "DROP_IN", dropin)

    def write(path, data, **kwargs):
        path.write_bytes(data)

    monkeypatch.setitem(namespace, "atomic", write)
    deployment = deployment_type.__new__(deployment_type)
    deployment.control = tmp_path
    deployment.state_path = tmp_path / "deployment.json"
    deployment.wrapper = tmp_path / "codex.sh"
    deployment.wrapper.write_bytes(b"baseline")
    deployment.private = lambda path: None
    release = tmp_path / "run-421"
    release.mkdir()
    oauth, database = release / "oauth.json", release / "editions.sqlite"
    approval = "https://example.test"
    operations = {"preview_monitor_update"}
    baseline = tmp_path / "original"
    runtime_sequence = []

    def codex(path, selection=None):
        if selection:
            raise ReleaseError("codex_edition_query_failed")
        assert path.read_bytes() == b"baseline"
        return operations

    monkeypatch.setattr(deployment, "prepare", lambda *args: (
        b"baseline", SimpleNamespace(st_mode=stat.S_IFREG | 0o700, st_uid=123, st_gid=123),
        approval, str(baseline), b"candidate dropin", b"candidate codex", operations,
        ("2026-11-20", "edition", "candidate"), oauth, database, ["python"], str(tmp_path),
    ))
    monkeypatch.setattr(deployment, "as_operator", lambda *args, **kwargs: "preflight: PASS")
    monkeypatch.setattr(deployment, "restart_gemini", lambda origin, runtime: runtime_sequence.append(Path(runtime)))
    monkeypatch.setattr(deployment, "gemini",
                        lambda: (["--oauth-config", str(oauth), "--market-edition-database", str(database)], "/"))
    monkeypatch.setattr(deployment, "codex", codex)
    with pytest.raises(ReleaseError, match="codex_edition_query_failed"):
        deployment.cutover(deployment.status(), tmp_path, SOURCE, release, 421)

    assert runtime_sequence == [release, baseline]
    assert deployment.wrapper.read_bytes() == b"baseline"
    assert not dropin.exists()
    assert not release.exists()
    assert deployment.status()["pending"] is None
    assert deployment.status()["last_outcome"] == "rolled_back"
