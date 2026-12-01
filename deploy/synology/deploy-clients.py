"""Apply an approved Synology Gemini HTTP and Codex SSH source release."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from release_common import CLIENTS, MAX_CLIENT_SOURCE, ReleaseError, require
from release_github import GitHub, NoRedirect

HTTP_UNIT = "investkitchen-gemini-mcp.service"
DEPENDENCIES = ("investkitchen-gemini-resources.service", "investkitchen-gemini-edge.service")
HTTP_MODULE = "protocol.v1.transport.mcp_http"
DROP_IN = Path("/etc/systemd/system", HTTP_UNIT + ".d", "90-investkitchen-clients.conf")
TOOLS = {"get_market_edition", "get_market_candidate_evidence"}
CODEX_TOOL_FLAGS = {
    "INVESTKITCHEN_CODEX_MONITOR_WRITES": {"preview_monitor_update", "apply_monitor_update"},
    "INVESTKITCHEN_CODEX_SESSION_MATERIALIZATION": {
        "preview_session_materialization", "apply_session_materialization",
    },
}
META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}
HTTP_PROBE_TIMEOUT = 120


def atomic(path, data, mode=0o600, uid=0, gid=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".ik-clients-", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(data)
            file.flush()
            os.fchown(file.fileno(), uid, gid)
            os.fchmod(file.fileno(), mode)
            os.fsync(file.fileno())
            os.replace(temporary, path)
            sync(path.parent)
        finally:
            temporary.unlink(missing_ok=True)


def sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def option(args, name):
    require(args.count(name) == 1, "gemini_option_missing_or_duplicate")
    value = args[args.index(name) + 1]
    require(value and not value.startswith("--"), "gemini_option_has_no_value")
    return value


def unit_quote(arg):
    require(not any(ord(c) < 32 or ord(c) == 127 for c in arg), "gemini_unsafe_unit_argument")
    return '"' + arg.replace("\\", "\\\\").replace('"', '\\"').replace("$", "$$").replace("%", "%%") + '"'


def extract(archive, destination, sha):
    destination.mkdir(mode=0o755)
    with tarfile.open(archive, mode="r:") as bundle:
        require(bundle.pax_headers.get("comment") == sha, "client_archive_revision_mismatch")
        for member in bundle:
            path = PurePosixPath(member.name)
            approved = path.parts and (path.parts[0] == "protocol" or path.parts in (
                ("deploy",), ("deploy", "synology"), ("deploy", "synology", "codex-mcp.sh"),
            ))
            require(approved and ".." not in path.parts and (member.isdir() or member.isfile())
                    and path.parts[:4] != ("protocol", "v1", "fixtures", "generated")
                    and member.size <= MAX_CLIENT_SOURCE, "client_archive_member_invalid")
            target = destination.joinpath(*path.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True, mode=0o755)
            else:
                target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
                with bundle.extractfile(member) as incoming, target.open("xb") as outgoing:
                    shutil.copyfileobj(incoming, outgoing)
                    os.fchmod(outgoing.fileno(), 0o644)
    require(all((destination / name).is_file() for name in (
        "protocol/v1/transport/mcp_http.py", "deploy/synology/codex-mcp.sh",
    )), "client_archive_incomplete")


def checked(argv, code, *, timeout=60, **kwargs):
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired:
        raise ReleaseError(code + "_timeout") from None
    require(result.returncode == 0, code)
    return result.stdout


def oauth_with_edition(oauth, writes, grant):
    existing, = oauth["grants"]
    writer, = writes["grants"]
    require(all(existing[key] == writer[key] for key in ("subject", "client_id")),
            "gemini_oauth_grant_identity_mismatch")
    scope = existing.get("market_edition_scope_id")
    require(scope in (None, grant["scope_id"]), "gemini_edition_scope_changed")
    if "market_edition.read" not in existing["permissions"]:
        existing["permissions"].append("market_edition.read")
    existing["market_edition_scope_id"] = grant["scope_id"]
    return json.dumps(oauth).encode("utf-8")


def codex_wrapper(baseline, release, database, grantfile, tools):
    lines = baseline.decode("utf-8").splitlines()
    repo, = (i for i, line in enumerate(lines) if line.startswith("REPO="))
    launch, = (i for i, line in enumerate(lines) if line.startswith("exec "))
    require(repo < launch and shlex.split(lines[launch]) == [
        "exec", "sh", "$REPO/deploy/synology/codex-mcp.sh", "$@",
    ], "codex_wrapper_entrypoint_changed")
    settings = {
        "INVESTKITCHEN_CODEX_MARKET_EDITION_READ": "enabled",
        "INVESTKITCHEN_CODEX_MARKET_EDITION_GRANT_HOST_FILE": str(grantfile),
        "INVESTKITCHEN_MARKET_EDITION_STATE_HOST": str(database.parent),
    }
    for name, enabled in CODEX_TOOL_FLAGS.items():
        if enabled <= tools:
            settings[name] = "enabled"
    lines[repo] = "REPO=" + shlex.quote(str(release))
    lines[launch:launch] = [f"export {name}={shlex.quote(value)}" for name, value in settings.items()]
    return ("\n".join(lines) + "\n").encode("utf-8")


SELECT_EDITION = """
import json,os,sqlite3,sys
from pathlib import Path
db = Path(sys.argv[1])
if not os.access(db,os.R_OK) or os.access(db,os.W_OK) or os.access(db.parent,os.W_OK):
    raise SystemExit(1)
with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=10) as conn:
    day, edition, payload = conn.execute(
        "SELECT trade_date,edition_id,payload FROM editions WHERE market='KR' AND kind='preopen' "
        "AND scope_id=? ORDER BY trade_date DESC,revision DESC LIMIT 1", (sys.argv[2],)
    ).fetchone()
    candidate = json.loads(payload)["report"]["candidates"][0]["candidate_id"]
    print(json.dumps([day,edition,candidate]))
"""


HTTP_READ = """
import json,sys,time
from mcp.server.auth.provider import AccessToken
from protocol.v1.transport import mcp_http

day,edition,candidate = json.loads(sys.argv[1])
def check(gateway, verifier, **opts):
    grant, = verifier.config.grants
    token = AccessToken(token="local-release-check", subject=grant.subject, client_id=grant.client_id,
                        scopes=list(verifier.config.required_scopes), resource=verifier.config.resource_url,
                        expires_at=int(time.time()) + 120)
    surface = mcp_http.RemoteReadSurface(gateway, verifier.config,
        strategy_drafts=opts.get("strategy_drafts"),market_edition_database=opts["market_edition_database"])
    names = {entry["name"] for entry in surface.list_tools(token)}
    assert {"get_market_edition","get_market_candidate_evidence"} <= names
    report = surface.call_tool(token,"get_market_edition",
        {"market":"KR","kind":"preopen","trade_date":day,"limit":1})
    detail = surface.call_tool(token,"get_market_candidate_evidence",
        {"edition_id":edition,"candidate_id":candidate,"limit":1})
    assert report["status"] == detail["status"] == "ok"
    assert report["edition_id"] == detail["edition_id"] == edition and detail["candidate_id"] == candidate
    if "--tunnel-draft-config" in sys.argv:
        assert opts["writes"].tunnel_drafts is not None
mcp_http.create_http_app = check
sys.argv = ["mcp_http",*sys.argv[2:],"--check-config"]
raise SystemExit(mcp_http.main())
"""


class Deployment:
    def __init__(self, config_path, *, private, trusted, trusted_executable, check_core_data):
        private(config_path)
        config = json.loads(Path(config_path).read_bytes())
        require(set(config) == {"core_config", "operator", "runtime_root"}, "invalid_clients_configuration")
        self.operator = pwd.getpwnam(config["operator"])
        require(self.operator.pw_uid > 0, "clients_require_nonroot_operator")
        private(config["core_config"])
        core = json.loads(Path(config["core_config"]).read_bytes())
        require(core["target"] == "core", "invalid_core_configuration")
        private(core["token_file"])
        private(core["env_file"])
        check_core_data(core["core_root"], core.get("core_data_owner_uid"))
        self.core = core
        self.wrapper = Path(core["core_root"]) / "codex-mcp.sh"
        self.runtime = Path(config["runtime_root"])
        trusted(str(self.runtime), directory=True)
        self.control = self.runtime / "control"
        private(str(self.control), directory=True)
        self.runtime_releases = self.runtime / "releases"
        trusted(str(self.runtime_releases), directory=True)
        self.state_path = self.control / "deployment.json"
        self.lock_path = self.control / "deploy.lock"
        private(str(self.lock_path))
        self.private = private
        self.trusted = trusted
        trusted(str(DROP_IN.parent), directory=True)
        self.systemctl = trusted_executable("/usr/bin/systemctl")
        self.env = trusted_executable("/usr/bin/env")
        self.github = GitHub(core["repository"], core["operator_ids"],
                             Path(core["token_file"]).read_text().strip())

    def system(self, *args, timeout=20):
        return checked([self.systemctl, *args], "gemini_systemd_operation_failed", timeout=timeout)

    def as_operator(self, argv, code, *, cwd="/", env=None, input=None, timeout=45):
        user = self.operator
        return checked(argv, code, timeout=timeout, input=input, cwd=cwd, user=user.pw_uid, group=user.pw_gid,
                       extra_groups=os.getgrouplist(user.pw_name, user.pw_gid), env={
                           "PATH": "/usr/bin:/bin:/usr/local/bin", "LC_ALL": "C", "HOME": user.pw_dir,
                           "USER": user.pw_name, "LOGNAME": user.pw_name, "PYTHONDONTWRITEBYTECODE": "1",
                           **(env or {}),
                       })

    def bindings(self, python):
        names = ("INVESTKITCHEN_MARKET_EDITION_READ", "INVESTKITCHEN_MARKET_EDITION_STATE_HOST",
                 "INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR")
        values = {}
        for line in Path(self.core["env_file"]).read_text().splitlines():
            name, _, value = line.partition("=")
            if name in names:
                require(name not in values, "core_edition_duplicate_binding")
                values[name], = shlex.split(value)
        enabled, directory, grant_dir = (values[name] for name in names)
        require(enabled == "enabled", "core_edition_read_not_enabled")
        db = Path(directory) / "editions.sqlite"
        require(db.is_absolute() and db == db.resolve(strict=True) and stat.S_ISREG(db.lstat().st_mode),
                "receiver_database_invalid")
        grantfile = Path(grant_dir, "read-grant.json")
        self.trusted(str(grantfile))
        grant = json.loads(grantfile.read_bytes())
        require(set(grant) == {"instance_id", "scope_id", "permissions"}
                and grant["permissions"] == ["market_edition.read"]
                and re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", grant["scope_id"]), "core_edition_grant_invalid")
        selection = json.loads(self.as_operator(
            [python, "-I", "-B", "-c", SELECT_EDITION, str(db), grant["scope_id"]],
            "receiver_readonly_edition_query_failed",
        ))
        return db, grant, selection

    def gemini(self):
        keys = ("User", "NoNewPrivileges", "RootDirectory", "MainPID", "FragmentPath", "DropInPaths",
                "WorkingDirectory")
        fields = dict(row.split("=", 1) for row in self.system(
            "show", HTTP_UNIT, *[arg for name in keys for arg in ("-p", name)],
        ).splitlines() if "=" in row)
        require(fields["User"] == self.operator.pw_name and fields["NoNewPrivileges"] == "yes"
                and not fields["RootDirectory"], "gemini_runtime_identity_changed")
        for file in (fields["FragmentPath"], *shlex.split(fields["DropInPaths"])):
            self.trusted(file)
        pid = int(fields["MainPID"])
        require(pid > 1, "gemini_runtime_not_active")
        proc = Path("/proc") / str(pid)
        require(proc.stat().st_uid == self.operator.pw_uid and HTTP_UNIT in (proc / "cgroup").read_text(),
                "gemini_runtime_process_mismatch")
        args = (proc / "cmdline").read_bytes().decode().rstrip("\0").split("\0")
        require(args[1:5] == ["-P", "-B", "-m", HTTP_MODULE] and Path(args[0]).is_absolute()
                and Path(args[0]).resolve(strict=True) == (proc / "exe").resolve(strict=True),
                "gemini_runtime_invocation_changed")
        return args, fields["WorkingDirectory"] or "/"

    def gemini_config(self, args, flag):
        path = Path(option(args, flag))
        require(path.is_absolute(), "gemini_config_path_invalid")
        # Read runtime-managed configuration with the runtime account's access.
        return json.loads(self.as_operator(
            [args[0], "-I", "-B", "-c",
             "from pathlib import Path; import sys; p=Path(sys.argv[1]); "
             "assert p.is_file() and p.stat().st_size<=262144; sys.stdout.write(p.read_text())", str(path)],
            "gemini_runtime_configuration_unreadable",
        ))

    def check_gemini(self, origin, runtime):
        for _ in range(8):
            try:
                self.system("is-active", "--quiet", HTTP_UNIT)
                for dependency in DEPENDENCIES:
                    self.system("is-active", "--quiet", dependency)
                args, _ = self.gemini()
                if option(args, "--runtime-root") == str(runtime) and approval_route(origin):
                    return
            except (OSError, ReleaseError, URLError, subprocess.SubprocessError):
                pass
            time.sleep(2)
        raise ReleaseError("gemini_approval_route_or_dependency_unready")

    def restart_gemini(self, origin, runtime):
        self.system("daemon-reload")
        self.system("restart", HTTP_UNIT, timeout=75)
        for dependency in DEPENDENCIES:
            self.system("start", dependency, timeout=75)
        self.check_gemini(origin, runtime)

    def codex(self, script, selection=None):
        requests = [("tools/list", {})]
        if selection:
            day, edition, candidate = selection
            requests += [
                ("tools/call", {"name": "get_market_edition", "arguments": {
                    "market": "KR", "kind": "preopen", "trade_date": day, "limit": 1,
                }}),
                ("tools/call", {"name": "get_market_candidate_evidence", "arguments": {
                    "edition_id": edition, "candidate_id": candidate, "limit": 1,
                }}),
            ]
        payload = "".join(json.dumps({"jsonrpc": "2.0", "id": index, "method": method,
                                      "params": {**params, "_meta": META}}) + "\n"
                          for index, (method, params) in enumerate(requests))
        stdout = self.as_operator(["/bin/sh", str(script)], "codex_stdio_probe_failed", input=payload)
        replies = {row["id"]: row["result"] for row in map(json.loads, stdout.splitlines())}
        require(set(replies) == set(range(len(requests))) and not any(r.get("isError") for r in replies.values()),
                "codex_stdio_probe_invalid")
        if selection:
            report, detail = (replies[i]["structuredContent"] for i in (1, 2))
            require(report["status"] == detail["status"] == "ok"
                    and report["edition_id"] == detail["edition_id"] == edition
                    and detail["candidate_id"] == candidate, "codex_edition_query_failed")
        return {item["name"] for item in replies[0]["tools"]}

    @contextmanager
    def lock(self):
        with self.lock_path.open("rb") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield

    def status(self):
        if not self.state_path.exists():
            return {"current": None, "previous": None, "pending": None, "retry": None}
        self.private(str(self.state_path))
        return json.loads(self.state_path.read_bytes())

    def save(self, state):
        atomic(self.state_path, json.dumps(state).encode("utf-8"))

    def prepare(self, package, source, release):
        extract(package / "source.tar", release, source)
        args, cwd = self.gemini()
        db, grant, selection = self.bindings(args[0])
        baseline_runtime = option(args, "--runtime-root")
        oauth = self.gemini_config(args, "--oauth-config")
        writes = self.gemini_config(args, "--write-config")
        resource = urlsplit(oauth["resource_url"])
        require(resource.scheme == "https" and resource.hostname and resource.username is None
                and resource.password is None and resource.path == "/mcp", "gemini_resource_invalid")
        origin = "https://" + resource.netloc
        self.check_gemini(origin, baseline_runtime)
        existing_tools = self.codex(self.wrapper)
        info = self.wrapper.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid in (0, self.operator.pw_uid)
                and info.st_size < 65536 and not info.st_mode & 0o022, "codex_host_wrapper_untrusted")
        before = self.wrapper.read_bytes()
        # The first successful release retains the operator's original launcher;
        # later releases start from it so options are never injected twice.
        original = self.control / "codex-original.sh"
        if original.exists():
            self.private(str(original))
            base = original.read_bytes()
        else:
            base = before
            atomic(original, base)
        uid, gid = self.operator.pw_uid, self.operator.pw_gid
        oauth_path = release / "gemini-oauth.json"
        atomic(oauth_path, oauth_with_edition(oauth, writes, grant), mode=0o400, uid=uid, gid=gid)
        grant_path = release / "codex-edition-read.json"
        atomic(grant_path, json.dumps(grant).encode("utf-8"), mode=0o400, uid=uid, gid=gid)
        candidate = codex_wrapper(base, release, db, grant_path, existing_tools)
        candidate_path = release / "launch-codex.sh"
        atomic(candidate_path, candidate, mode=0o755)
        require(existing_tools | TOOLS <= self.codex(candidate_path, selection), "codex_tool_parity_failed")
        opts = args[5:]
        for flag, value in (("--runtime-root", release), ("--oauth-config", oauth_path),
                            ("--market-edition-database", db)):
            if flag in opts:
                option(opts, flag)
                opts[opts.index(flag) + 1] = str(value)
            else:
                opts += [flag, str(value)]
        probe = [args[0], "-P", "-B", "-c", HTTP_READ, json.dumps(selection), *opts]
        self.verify_gemini_read(probe, cwd, release)
        command = [self.env, "PYTHONPATH=" + str(release), *args[:5], *opts]
        dropin = ("[Service]\nExecStart=\nExecStart=" + " ".join(map(unit_quote, command)) + "\n").encode("utf-8")
        return (before, info, origin, baseline_runtime, dropin, candidate, existing_tools, selection,
                oauth_path, db, probe, cwd)

    def verify_gemini_read(self, probe, cwd, release):
        result = self.as_operator(probe, "gemini_scoped_edition_query_failed", cwd=cwd,
                                  env={"PYTHONPATH": str(release)}, timeout=HTTP_PROBE_TIMEOUT)
        require("preflight: PASS" in result, "gemini_scoped_edition_query_unconfirmed")

    def apply(self, run_id):
        state = self.status()
        if state.get("last_run_id") == run_id and state.get("last_outcome") == "success":
            return
        selected = self.github.release_for_run(CLIENTS, run_id)
        _, source, baseline = selected
        require((state["current"] or "none") == baseline and state["current"] != source,
                "clients_release_baseline_mismatch")
        self.github.verify_source(selected)
        release = self.runtime_releases / f"run-{run_id}"
        if state["pending"] is not None:
            require(state["pending"] == source and state["last_run_id"] == run_id,
                    "clients_pending_recovery_requires_same_run")
            self.restore(state, release, run_id)
            raise ReleaseError("clients_interrupted_release_rolled_back")
        if release.exists() and state.get("last_run_id") == run_id and state.get("last_outcome") == "rolled_back":
            shutil.rmtree(release)
        require(not os.path.lexists(release), "clients_release_directory_already_exists")
        with tempfile.TemporaryDirectory(prefix="package-", dir=self.control) as directory:
            package = Path(directory)
            self.github.fetch(CLIENTS, selected, package)
            self.cutover(state, package, source, release, run_id)

    def cutover(self, state, package, source, release, run_id):
        pending = False
        try:
            before, info, origin, old_runtime, dropin, candidate, tools, selection, oauth, db, probe, cwd = (
                self.prepare(package, source, release)
            )
            old_dropin = None
            if os.path.lexists(DROP_IN):
                self.trusted(str(DROP_IN))
                old_dropin = DROP_IN.read_bytes()
            require(bool(old_dropin) == bool(state["current"]) and self.wrapper.read_bytes() == before,
                    "clients_baseline_changed")
            backup = self.control / f"rollback-{run_id}"
            if backup.exists():
                self.private(str(backup), directory=True)
                shutil.rmtree(backup)
            backup.mkdir(mode=0o700)
            atomic(backup / "codex.sh", before)
            atomic(backup / "candidate-codex.sh", candidate)
            atomic(backup / "candidate.conf", dropin)
            if old_dropin is not None:
                atomic(backup / "gemini.conf", old_dropin)
            atomic(backup / "baseline.json", json.dumps({
                "origin": origin, "runtime": old_runtime, "uid": info.st_uid, "gid": info.st_gid,
                "mode": stat.S_IMODE(info.st_mode), "tools": sorted(tools),
            }).encode("utf-8"))
            self.save({**state, "pending": source, "last_run_id": run_id, "last_action": "apply",
                       "last_outcome": "pending"})
            pending = True
            try:
                atomic(DROP_IN, dropin, mode=0o644)
                self.restart_gemini(origin, release)
                live, _ = self.gemini()
                require(option(live, "--oauth-config") == str(oauth)
                        and option(live, "--market-edition-database") == str(db), "gemini_live_binding_mismatch")
                self.verify_gemini_read(probe, cwd, release)
                require(self.wrapper.read_bytes() == before, "codex_host_wrapper_changed")
                atomic(self.wrapper, candidate, mode=stat.S_IMODE(info.st_mode), uid=info.st_uid, gid=info.st_gid)
                require(tools | TOOLS <= self.codex(self.wrapper, selection), "codex_live_tool_parity_failed")
                self.save({"current": source, "previous": state["current"], "pending": None, "retry": None,
                           "current_bundle": f"run-{run_id}", "last_run_id": run_id,
                           "last_action": "apply", "last_outcome": "success"})
                pending = False
            except BaseException:
                self.restore(self.status(), release, run_id)
                pending = False
                raise
        finally:
            if not pending and self.status().get("current") != source and release.exists():
                shutil.rmtree(release)

    def restore(self, state, release, run_id):
        backup = self.control / f"rollback-{run_id}"
        metadata = json.loads((backup / "baseline.json").read_bytes())
        before = (backup / "codex.sh").read_bytes()
        candidate = (backup / "candidate-codex.sh").read_bytes()
        old_conf = backup / "gemini.conf"
        old_dropin = old_conf.read_bytes() if old_conf.exists() else None
        observed = self.wrapper.read_bytes()
        require(observed in (before, candidate), "codex_wrapper_changed_during_rollback")
        if observed != before:
            atomic(self.wrapper, before, mode=metadata["mode"], uid=metadata["uid"], gid=metadata["gid"])
        observed_conf = DROP_IN.read_bytes() if DROP_IN.exists() else None
        require(observed_conf in (old_dropin, (backup / "candidate.conf").read_bytes()),
                "gemini_unit_changed_during_rollback")
        if old_dropin is None:
            DROP_IN.unlink(missing_ok=True)
            sync(DROP_IN.parent)
        else:
            atomic(DROP_IN, old_dropin, mode=0o644)
        self.restart_gemini(metadata["origin"], metadata["runtime"])
        require(self.codex(self.wrapper) == set(metadata["tools"]), "codex_rollback_unconfirmed")
        self.save({**state, "pending": None, "retry": state["pending"], "last_run_id": run_id,
                   "last_action": "apply", "last_outcome": "rolled_back"})
        shutil.rmtree(release)


def approval_route(origin):
    url = origin + "/approve/" + "A" * 43
    try:
        response = build_opener(ProxyHandler({}), NoRedirect()).open(
            Request(url, headers={"Accept": "text/html"}), timeout=8,
        )
    except HTTPError as error:
        response = error
    with response:
        location = urlsplit(response.headers.get("Location", ""))
        return response.status == 303 and (
            (location.scheme == "https" and location.netloc == urlsplit(origin).netloc)
            or (not location.scheme and not location.netloc and location.path.startswith("/"))
        )


def interrupted(_signum, _frame):
    raise InterruptedError("clients_apply_interrupted")


def main(**trust):
    os.umask(0o022)
    for number in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):
        signal.signal(number, interrupted)
    try:
        _, config, operation, *params = sys.argv
        deployment = Deployment(config, **trust)
        with deployment.lock():
            if operation == "apply":
                value, = params
                require(re.fullmatch(r"[1-9][0-9]{0,18}", value) and int(value) <= 2**63 - 1,
                        "invalid_clients_run_id")
                deployment.apply(int(value))
            else:
                require(operation == "status" and not params, "invalid_clients_operation")
            print(json.dumps(deployment.status()))
    except (OSError, ReleaseError, KeyError, TypeError, ValueError, IndexError, subprocess.SubprocessError) as error:
        code = str(error)
        if not re.fullmatch(r"[a-z0-9_]{1,64}", code):
            code = type(error).__name__
        print(json.dumps({"error": code}), flush=True)
        sys.exit(1)
