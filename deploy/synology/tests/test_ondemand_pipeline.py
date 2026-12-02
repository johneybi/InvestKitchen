"""Regression coverage for the Core on-demand release workflow."""

import ast
import errno
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pytest

SYNOL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYNOL))

from release_tier import classify_paths, git_paths


@pytest.mark.parametrize("path", [
    "README.md",
    "docs/배포 안내.md",
    "skills/example/SKILL.md",
    "protocol/v1/providers/example.py",
    "protocol/v1/adapters/example.py",
    "protocol/v1/runtime/account_state.py",
    "protocol/v1/workflows/example.md",
    "protocol/v1/data/example.json",
    "protocol/v1/tests/test_example.py",
    "protocol/v1/fixtures/example.json",
])
def test_tier_one_allowlist(path):
    assert classify_paths([path]).tier == 1


@pytest.mark.parametrize("path", [
    ".github/workflows/test.yml",
    "deploy/synology/compose.yml",
    "AGENTS.md",
    "SECURITY.md",
    "pyproject.toml",
    ".dockerignore",
    ".gitignore",
    "protocol/v1/security/example.py",
    "protocol/v1/schemas/example.json",
    "protocol/v1/deployment/example.json",
    "protocol/v1/session_authority/example.py",
    "protocol/v1/transport/example.py",
    "protocol/v1/runtime/new_reader.py",
    "protocol/v1/fixtures/generated/example.json",
    "docs/../../deploy/synology/compose.yml",
    "docs\\example.md",
    "docs//example.md",
    "docs/example\n.md",
    "/docs/example.md",
    "README.md.extra",
    "README.MD",
    "docs",
    "docs/",
    "",
])
def test_tier_two_for_any_unlisted_or_malformed_path(path):
    assert classify_paths(["docs/example.md", path]).tier == 2


def test_tier_two_when_changed_paths_are_unavailable():
    assert classify_paths([]).tier == 2
    assert classify_paths("README.md").tier == 2


@pytest.mark.skipif(shutil.which("git") is None, reason="Git is required")
def test_ci_diff_checks_both_paths_in_a_rename(tmp_path, monkeypatch):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=tmp_path, text=True).strip()

    git("init", "--quiet")
    git("config", "user.name", "Test Operator")
    git("config", "user.email", "test@example.invalid")
    old_file = tmp_path / "deploy" / "config.yml"
    old_file.parent.mkdir()
    old_file.write_text("value: example\n", encoding="utf-8")
    git("add", ".")
    git("commit", "--quiet", "-m", "base")
    base = git("rev-parse", "HEAD")

    (tmp_path / "docs").mkdir()
    git("mv", "deploy/config.yml", "docs/config.yml")
    git("commit", "--quiet", "-m", "rename")
    head = git("rev-parse", "HEAD")

    monkeypatch.chdir(tmp_path)
    paths = git_paths(base, head)
    assert set(paths) == {"deploy/config.yml", "docs/config.yml"}
    assert classify_paths(paths).tier == 2


def load_release_cli():
    spec = importlib.util.spec_from_file_location("ik_release", SYNOL / "ik_release.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BASE = "a" * 40
HEAD = "b" * 40
SOURCE = "c" * 40
OTHER = "d" * 40
REPO = "example/InvestKitchen"
CI = 101
RELEASE = 102
CI_RUN = 201
RELEASE_RUN = 202
PR_CI_RUN = 203
STAMP = "2026-01-01T12:00:00Z"


class ReleaseServices:
    def __init__(self):
        self.pr_path = "docs/example.md"
        self.merged = False
        self.dispatched = False
        self.pending = None
        self.current = BASE
        self.poll_source = SOURCE
        self.pr_ci_conclusion = "success"
        self.mutations = []
        self.requests = []
        self.repository = {"full_name": REPO, "id": 15}

    def run(self, run_id):
        pr_ci = run_id == PR_CI_RUN
        ci = run_id in (CI_RUN, PR_CI_RUN)
        return {
            "id": run_id,
            "workflow_id": CI if ci else RELEASE,
            "path": ".github/workflows/" + ("test.yml" if ci else "synology-release.yml"),
            "head_branch": "feature" if pr_ci else "main",
            "event": "pull_request" if pr_ci else ("push" if ci else "workflow_dispatch"),
            "repository": self.repository,
            "head_repository": self.repository,
            "head_sha": HEAD if pr_ci else SOURCE,
            "pull_requests": [],
            "run_attempt": 1,
            "actor": {"id": 4},
            "display_title": "CI" if ci else f"Synology core {SOURCE} from {BASE}",
            "created_at": STAMP,
            "status": "completed",
            "conclusion": self.pr_ci_conclusion if pr_ci else "success",
        }

    def pull(self):
        return {
            "number": 42,
            "base": {"sha": BASE, "ref": "main", "repo": self.repository},
            "head": {"sha": HEAD, "ref": "feature", "repo": self.repository},
            "state": "closed" if self.merged else "open",
            "draft": False,
            "merged": self.merged,
            "changed_files": 1,
            "commits": 1,
            "mergeable_state": "clean",
            "merge_commit_sha": SOURCE,
        }

    def file(self):
        return {"filename": self.pr_path, "status": "modified"}

    def github(self, method, path, body):
        self.requests.append((method, path))
        route = path.partition("?")[0]
        if route == "pulls/42":
            return self.pull()
        if route == "pulls/42/files":
            return [self.file()]
        if route == "pulls/42/merge":
            assert method == "PUT" and body["sha"] == HEAD
            self.mutations.append("merge")
            self.merged = True
            return {"merged": True, "sha": SOURCE}
        if route == "branches/main":
            return {"name": "main", "protected": True, "commit": {"sha": SOURCE if self.merged else BASE}}
        if route.startswith("compare/"):
            base, head = route.removeprefix("compare/").split("...")
            assert base == BASE and head in (HEAD, SOURCE)
            return {"status": "ahead", "behind_by": 0, "ahead_by": 1, "total_commits": 1,
                    "merge_base_commit": {"sha": BASE}, "commits": [{"sha": head}], "files": [self.file()]}
        if route == "actions/workflows/test.yml":
            return {"id": CI, "path": ".github/workflows/test.yml", "state": "active"}
        if route == "actions/workflows/synology-release.yml":
            return {"id": RELEASE, "path": ".github/workflows/synology-release.yml", "state": "active"}
        if route == f"actions/workflows/{CI}/runs":
            run_id = PR_CI_RUN if "event=pull_request" in path else CI_RUN
            return {"total_count": 1, "workflow_runs": [self.run(run_id)]}
        if route == f"actions/workflows/{RELEASE}/runs":
            runs = [self.run(RELEASE_RUN)] if self.dispatched else []
            return {"total_count": len(runs), "workflow_runs": runs}
        if route in (f"actions/runs/{CI_RUN}", f"actions/runs/{RELEASE_RUN}", f"actions/runs/{PR_CI_RUN}"):
            return self.run(int(route.rsplit("/", 1)[1]))
        if route == f"actions/workflows/{RELEASE}/dispatches":
            assert method == "POST" and body["ref"] == "main"
            assert body["inputs"] == {"target": "core", "source_sha": SOURCE, "rollback_from": BASE}
            self.mutations.append("dispatch")
            self.dispatched = True
            return {"workflow_run_id": RELEASE_RUN}
        raise AssertionError(f"Unexpected request {method} {path}")

    def command(self, args, *, label, timeout, limit, body=None):
        if args[:3] == ["gh", "pr", "view"]:
            assert args[3:6] == ["42", "--repo", f"github.com/{REPO}"]
            rollup = {
                "number": 42, "baseRefName": "main", "baseRefOid": BASE,
                "headRefName": "feature", "headRefOid": HEAD, "isCrossRepository": False,
                "statusCheckRollup": [
                    {"detailsUrl": f"https://github.com/{REPO}/actions/runs/{PR_CI_RUN}/job/300"},
                    {"detailsUrl": f"https://github.com/{REPO}/actions/runs/{CI_RUN}/job/301"},
                ],
            }
            return json.dumps(rollup).encode("utf-8")
        if args[0] == "gh":
            prefix = f"repos/{REPO}/"
            assert args[-1].startswith(prefix)
            result = self.github(args[args.index("--method") + 1], args[-1][len(prefix):], body)
        else:
            assert args[0] == "ssh" and "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
            wrapper = args[-1]
            assert args[-3:] in (["sudo", "-n", wrapper], ["/usr/bin/sudo", "-n", wrapper])
            if wrapper == "/usr/local/sbin/ik-deploy-core-poll":
                self.mutations.append("poll")
                self.current = self.poll_source
                return b""
            assert wrapper == "/usr/local/sbin/ik-deploy-core-status"
            result = {"current": self.current, "pending": self.pending, "retry": None,
                      "previous": None if self.current == BASE else BASE,
                      "current_bundle": "baseline" if self.current == BASE else f"run-{RELEASE_RUN}",
                      "last_action": None if self.current == BASE else "poll",
                      "last_outcome": None if self.current == BASE else "success",
                      "last_run_id": None if self.current == BASE else RELEASE_RUN,
                      "last_message": None if self.current == BASE else "verified",
                      "updated_at": None if self.current == BASE else "2026-01-01T12:00:00+00:00"}
        return json.dumps(result).encode("utf-8")


@pytest.fixture
def release_services(monkeypatch):
    cli = load_release_cli()
    services = ReleaseServices()
    github = cli.GitHub(REPO, command=services.command)
    nas = cli.Nas("test-nas", command=services.command)
    monkeypatch.setattr(cli, "GitHub", lambda repo: github)
    monkeypatch.setattr(cli, "Nas", lambda alias: nas)
    monkeypatch.setattr(cli, "utc_now", lambda: cli.timestamp(STAMP))

    def run(*args):
        cli.main(["--repo", REPO, "--nas", "test-nas", *args])

    return run, services


def test_ship_merges_dispatches_polls_once_and_verifies(release_services, capsys):
    run, services = release_services
    run("ship", "42")
    assert services.mutations == ["merge", "dispatch", "poll"]
    assert f"Verified Core {SOURCE} from release run {RELEASE_RUN}" in capsys.readouterr().out


def test_ship_dry_run_never_mutates(release_services):
    run, services = release_services
    run("ship", "42", "--dry-run")
    assert services.mutations == []


def test_ship_blocks_tier_two_before_mutations(release_services, capsys):
    run, services = release_services
    services.pr_path = "deploy/synology/compose.yml"
    with pytest.raises(SystemExit) as error:
        run("ship", "42")
    assert error.value.code == 1 and "manual Tier 2 review" in capsys.readouterr().err
    assert services.mutations == []


def test_ship_blocks_pending_cutover_before_mutations(release_services, capsys):
    run, services = release_services
    services.pending = OTHER
    with pytest.raises(SystemExit) as error:
        run("ship", "42")
    assert error.value.code == 1 and "pending" in capsys.readouterr().err
    assert services.mutations == []


def test_apply_skips_source_already_running(release_services, capsys):
    run, services = release_services
    services.merged = True
    services.current = SOURCE
    run("apply", "--run-id", str(RELEASE_RUN))
    assert services.mutations == []
    assert "No poll issued" in capsys.readouterr().out


def test_apply_stops_after_one_poll_if_another_release_was_selected(release_services, capsys):
    run, services = release_services
    services.merged = True
    services.poll_source = OTHER
    with pytest.raises(SystemExit) as error:
        run("apply", "--run-id", str(RELEASE_RUN))
    report = capsys.readouterr()
    assert error.value.code == 1 and "did not confirm" in report.err and OTHER in report.out
    assert services.mutations == ["poll"]


def test_status_preserves_the_public_phase_and_timestamp(release_services, capsys):
    run, services = release_services
    services.current = SOURCE
    run("status")
    status = json.loads(capsys.readouterr().out)
    assert status["last_message"] == "verified"
    assert status["updated_at"] == "2026-01-01T12:00:00+00:00"


@pytest.fixture
def installer_source():
    return (SYNOL / "install-ondemand-wrappers.sh").read_text(encoding="utf-8")


@pytest.fixture
def installer_namespace(installer_source):
    embedded = installer_source.split("<<'PYTHON'\n", 1)[1].rsplit("\nPYTHON", 1)[0]
    trust, = (node.value for node in ast.parse(embedded).body
              if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
              and node.targets[0].id == "trust_checks")
    namespace = {}
    exec(ast.literal_eval(trust), namespace)
    return namespace


@pytest.fixture
def installer_trust(installer_namespace, tmp_path, monkeypatch):
    namespace = installer_namespace
    original_lstat = Path.lstat
    owners = {}

    def lstat(path):
        values = list(original_lstat(path))
        # Exercise the same policy without requiring a privileged pytest user.
        values[4] = owners.get(path, 0)
        if path in tmp_path.parents:
            values[0] &= ~0o022
        return os.stat_result(values)

    monkeypatch.setattr(Path, "lstat", lstat)
    monkeypatch.setitem(namespace, "is_dsm", lambda: False)
    monkeypatch.setitem(namespace, "path_attributes", lambda path: ())
    return namespace, owners


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX path permissions")
def test_system_executables_use_only_the_validated_absolute_target(installer_trust, tmp_path):
    trust, _ = installer_trust
    directory = tmp_path / "system"
    directory.mkdir()
    target = directory / "docker"
    target.touch(mode=0o755)
    intermediate = tmp_path / "manager"
    intermediate.symlink_to(directory)
    entry = tmp_path / "docker"
    entry.symlink_to("manager/docker")
    assert trust["trusted_executable"](str(entry)) == str(target)
    with pytest.raises(ValueError, match="absolute"):
        trust["trusted_executable"]("docker")
    directory.chmod(0o777)
    trust["trusted"].cache_clear()
    with pytest.raises(ValueError, match="Unsafe ownership"):
        trust["trusted_executable"](str(entry))


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX path permissions")
def test_release_environment_requires_root_control(installer_trust, tmp_path):
    trust, owners = installer_trust
    env = tmp_path / "release.env"
    env.touch(mode=0o600)
    token = tmp_path / "token"
    token.touch(mode=0o600)
    tmp_path.chmod(0o700)
    assert trust["private"](str(env)) is None
    trust["trusted"].cache_clear()
    owners[env] = 1026
    with pytest.raises(ValueError, match="Unsafe ownership"):
        trust["validate_config"]({
            "target": "core", "control_dir": str(tmp_path),
            "token_file": str(token), "env_file": str(env),
        })


DSM_ACL_HEADER = "ACL version: 1 \nArchive: has_ACL,is_support_ACL \nOwner: [root(user)] \n----- \n"
DSM_ACL_OWNERS = (
    "\t [0] group:administrators:allow:rwxpdDaARWc--:fd-- (level:0)\n"
    "\t [1] user:ContainerManager:allow:rwxpdDaARWc--:fd-- (level:0)\n"
    "\t [2] owner::allow:rwxpdDaARWcCo:fd-- (level:0)\n"
)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX path permissions")
def test_dsm_data_uses_effective_acl_and_pinned_owner(installer_trust, tmp_path, monkeypatch):
    trust, owners = installer_trust
    monkeypatch.setitem(trust, "is_dsm", lambda: True)
    monkeypatch.setattr(trust["pwd"], "getpwuid", lambda uid: SimpleNamespace(pw_name="data-owner"))
    shared = tmp_path / "docker"
    root = shared / "core"
    for directory in (shared, root, root / "runtime-data", root / "runtime-data/personal",
                      root / "runtime-data/state", root / "secrets"):
        directory.mkdir()
        directory.chmod(0o777 if directory in (shared, root) else 0o700)
        if directory != shared:
            owners[directory] = 1026

    def acl(item):
        if item not in (shared, root):
            return SimpleNamespace(returncode=255, stdout="(synoacltool.c, 596)It's Linux mode\n")
        owner = "\t [4] user:data-owner:allow:rwxpdDaARWcCo:---- (level:1)\n" if item == root else ""
        return SimpleNamespace(returncode=0, stdout=DSM_ACL_HEADER + DSM_ACL_OWNERS + public + owner)

    monkeypatch.setitem(trust, "dsm_acl", acl)
    public = "\t [3] everyone::allow:r-x---a-R-c--:fd-- (level:0)\n"
    trust["check_core_data"](str(root), 1026)
    with pytest.raises(ValueError, match="Unsafe owner"):
        trust["check_core_data"](str(root), 1027)
    public = "\t [3] everyone::allow:rwx---a-R-c--:fd-- (level:0)\n"
    with pytest.raises(ValueError, match="Unapproved write access"):
        trust["check_core_data"](str(root), 1026)
    public = "unrecognized ACL output\n"
    with pytest.raises(ValueError, match="Unrecognized DSM"):
        trust["check_core_data"](str(root), 1026)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX path permissions")
def test_installer_xattr_fallback_requires_dsm_acl_verification(installer_namespace, monkeypatch):
    namespace = installer_namespace

    def unsupported(*args, **kwargs):
        raise OSError(errno.ENOTSUP, "unsupported")

    monkeypatch.setattr(os, "listxattr", unsupported)
    monkeypatch.setitem(namespace, "is_dsm", lambda: True)
    monkeypatch.setitem(namespace, "dsm_acl", lambda path: SimpleNamespace(stdout="unknown"))
    with pytest.raises(ValueError, match="DSM did not confirm"):
        namespace["trusted"]("/", directory=True)
    monkeypatch.setitem(namespace, "is_dsm", lambda: False)
    with pytest.raises(OSError, match="unsupported"):
        namespace["trusted"]("/", directory=True)


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("sh") is None,
                    reason="The NAS installer requires a POSIX shell")
@pytest.mark.parametrize("options, expected", [
    ((), "install /usr/sbin/visudo"),
    (("--verify", "--visudo", "/usr/local/sbin/ik-visudo"), "verify /usr/local/sbin/ik-visudo"),
])
def test_installer_selects_validator(installer_source, options, expected):
    parser = installer_source.split("# The installer and the generated wrappers", 1)[0]
    parser += '\nprintf "%s %s\\n" "$action" "$visudo"\n'
    result = subprocess.run(
        ["sh", "-s", "--", *options, "operator", "/python", "/release", "/config"],
        input=parser, text=True, capture_output=True, check=True,
    )
    assert result.stdout.strip() == expected


@pytest.mark.parametrize("argument_result", (1, 64))
def test_sudo_verification_checks_noninteractive_execution(installer_source, argument_result):
    embedded = installer_source.split("<<'PYTHON'\n", 1)[1].rsplit("\nPYTHON", 1)[0]
    verifier, = (node for node in ast.parse(embedded).body if isinstance(node, ast.FunctionDef)
                 and node.name == "check_policy")
    status = Path("/usr/local/sbin/ik-deploy-core-status")
    poll = Path("/usr/local/sbin/ik-deploy-core-poll")
    policy = Path("/etc/sudoers.d/investkitchen-deploy-core")
    sudo = "/usr/bin/sudo"
    visudo = "/usr/local/sbin/ik-visudo"
    as_operator = (sudo, "-n", "-u", "operator", "--", sudo, "-n", "-k", "-u", "root")
    denied_attempts = []

    def run(*args):
        if args == (visudo, "-cf", "/etc/sudoers"):
            return SimpleNamespace(returncode=0, stdout=f"{policy}: parsed OK\n")
        if args[0] in (str(status), str(poll)):
            assert args[1:] in (("--verify-denied",), ("",))
            return SimpleNamespace(returncode=64)
        assert args[:len(as_operator)] == as_operator
        command = args[len(as_operator):]
        if command[0] == "-l":
            # A password-backed administrator can list even the command with arguments.
            return SimpleNamespace(returncode=0)
        if command[-1] == "--verify-denied":
            assert command[:2] in (("--", str(status)), ("--", str(poll)))
            denied_attempts.append(command[1])
            return SimpleNamespace(returncode=argument_result)
        assert command == ("--", str(status))
        return SimpleNamespace(returncode=0)

    def require(condition, message):
        if not condition:
            raise ValueError(message)

    namespace = {
        "run": run, "require": require, "sudoers": "/etc/sudoers", "policy": policy,
        "wrappers": {"status": status, "poll": poll},
    }
    exec(compile(ast.Module(body=[verifier], type_ignores=[]), "<sudo policy fixture>", "exec"), namespace)
    if argument_result == 1:
        namespace["check_policy"]("operator", sudo, visudo)
        assert denied_attempts == [str(status), str(poll)]
    else:
        with pytest.raises(ValueError, match="did not reject"):
            namespace["check_policy"]("operator", sudo, visudo)
        assert denied_attempts == [str(status)]


@pytest.mark.skipif(sys.platform == "win32" or shutil.which("sh") is None,
                    reason="The NAS wrappers require a POSIX shell")
@pytest.mark.parametrize("target,action", (
    ("core", "status"), ("core", "poll"), ("clients", "apply"),
    ("market-edition", "status"), ("market-edition", "apply"),
))
def test_generated_wrappers_reject_all_arguments(tmp_path, target, action, installer_source):
    installer = SYNOL / "install-ondemand-wrappers.sh"
    # Load only the renderer so this test never runs the root installer.
    embedded = installer_source.split("<<'PYTHON'\n", 1)[1].rsplit("\nPYTHON", 1)[0]
    functions = ast.parse(embedded).body
    renderer, = (node for node in functions if isinstance(node, ast.FunctionDef)
                 and node.name == "wrapper_content")
    namespace = {
        "shlex": shlex,
        "target": target,
        "wrappers": {action: Path(f"/usr/local/sbin/ik-deploy-{target}-{action}")},
        "trust_checks": "",
        "run_release": "",
    }
    exec(compile(ast.Module(body=[renderer], type_ignores=[]), str(installer), "exec"), namespace)
    wrapper = tmp_path / "core-wrapper"
    wrapper.write_bytes(namespace["wrapper_content"](
        "exit 99", "/trusted/python3.11", "/trusted/release-tools", "/private/core.json", action,
    ))

    assert subprocess.run(["sh", str(wrapper)], input="123\n", text=True, check=False).returncode == 99
    if action == "apply":
        for invalid in ("", "0\n", "123; true\n", "1" * 20 + "\n"):
            result = subprocess.run(["sh", str(wrapper)], input=invalid, text=True, check=False)
            assert result.returncode == 64
    for arguments in (["--run-id", "1"], [""], ["poll"]):
        result = subprocess.run(["sh", str(wrapper), *arguments], check=False, capture_output=True)
        assert result.returncode == 64


def test_receiver_wrapper_translates_only_a_pinned_apply_to_poll(installer_source, tmp_path, monkeypatch):
    embedded = installer_source.split("<<'PYTHON'\n", 1)[1].rsplit("\nPYTHON", 1)[0]
    loader, = (node.value for node in ast.parse(embedded).body
               if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
               and node.targets[0].id == "run_release")
    for name in ("release_common", "release_github"):
        (tmp_path / (name + ".py")).touch()
        monkeypatch.setitem(sys.modules, name, importlib.import_module(name))
    program = tmp_path / "deploy-release.py"
    program.write_text("import sys\ndef main(*, validate_config):\n    sys.argv[0] = repr(sys.argv[1:])\n",
                       encoding="utf-8")
    namespace = {
        "sys": sys, "Path": Path, "re": re,
        "check_entrypoints": lambda *args: None,
        "require": sys.modules["release_common"].require,
    }
    monkeypatch.setattr(sys, "argv", ["loader", "/python", str(tmp_path), "/private/receiver.json",
                                     "apply", "market-edition", "421"])
    exec(ast.literal_eval(loader), namespace)
    assert ast.literal_eval(sys.argv[0]) == ["/private/receiver.json", "poll", "--run-id", "421"]


def test_ship_waits_for_successful_hosted_pr_ci_before_merge(release_services, capsys):
    run, services = release_services
    services.pr_ci_conclusion = "failure"
    with pytest.raises(SystemExit) as error:
        run("ship", "42")
    assert error.value.code == 1 and "PR CI completed without success" in capsys.readouterr().err
    assert services.mutations == []
