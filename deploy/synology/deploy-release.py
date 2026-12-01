"""Pull and activate an approved InvestKitchen release on a Synology host."""

import argparse
import errno
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from zipfile import BadZipFile

from release_common import COMPOSE_FILES, IMAGE_ID, SHA, ReleaseError, digest, require
from release_github import GitHub

HERE = Path(__file__).resolve().parent
INSPECT_IMAGE = '{{.Id}} {{.Os}}/{{.Architecture}} {{index .Config.Labels "org.opencontainers.image.revision"}}'
INSPECT_CONTAINER = '{{.Image}} {{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}'
CORE_EDITION_MODE = "INVESTKITCHEN_MARKET_EDITION_READ"
CORE_EDITION_MOUNTS = {
    "INVESTKITCHEN_MARKET_EDITION_STATE_HOST": "/var/lib/trademind/state/market-edition",
    "INVESTKITCHEN_MARKET_EDITION_GRANT_HOST_DIR": "/run/investkitchen/market-edition",
}
CORE_DRAFT_MODE = "INVESTKITCHEN_STRATEGY_DRAFTS"
CORE_DRAFT_GRANT = "INVESTKITCHEN_STRATEGY_DRAFT_CONFIG_HOST_FILE"
CORE_DRAFT_SECRET = "strategy_draft_access"
STATUS_ACTIONS = ("poll", "adopt", "retry", "rollback", "recover")
STATUS_MESSAGES = {
    "success": ("verified", "adopted", "interrupted_cutover_recovered"),
    "noop": ("no_approved_release", "already_current", "retry_available"),
    "pending": ("cutover_pending",),
    "error": (
        "invalid_options", "github_configuration_failed", "run_selection_failed",
        "no_compatible_release", "source_verification_failed", "artifact_verification_failed",
        "bundle_staging_failed", "environment_verification_failed", "active_verification_failed",
        "image_verification_failed", "compose_verification_failed", "core_preflight_failed",
        "adoption_failed", "no_retry", "no_predecessor", "state_write_failed",
        "cutover_failed", "cutover_recovered", "recovery_failed",
    ),
}
STATUS_DEPLOYMENT_KEYS = ("current", "previous", "retry", "pending", "current_bundle")
STATUS_EVENT_KEYS = ("last_action", "last_outcome", "last_run_id", "last_message", "updated_at")
STATUS_BUNDLE = re.compile(r"baseline|run-[1-9][0-9]{0,18}")
STATUS_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\+00:00")
RELEASE_INPUT_ERRORS = (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, BadZipFile)
MARKET_PROBE = r"""
from datetime import datetime, timezone
from pathlib import Path
import socket
import ssl

from cryptography.x509 import load_pem_x509_certificate

# The listener starts after DB initialization. Require its pinned leaf and a
# TLS 1.3 certificate-required alert without loading a publisher credential.
pem = Path("/trust/nas.pem").read_text().split("-----END CERTIFICATE-----")[0]
pem = pem.strip() + "\n-----END CERTIFICATE-----"
leaf = ssl.PEM_cert_to_DER_cert(pem)
cert = load_pem_x509_certificate(pem.encode())
if not cert.not_valid_before_utc <= datetime.now(timezone.utc) < cert.not_valid_after_utc:
    raise SystemExit(1)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
tls.check_hostname = False
tls.verify_mode = ssl.CERT_NONE
tls.minimum_version = ssl.TLSVersion.TLSv1_3
with socket.create_connection(("127.0.0.1", 8443), timeout=3) as connection:
    with tls.wrap_socket(connection) as channel:
        if channel.getpeercert(binary_form=True) != leaf:
            raise SystemExit(1)
        try:
            channel.recv(1)
        except ssl.SSLError as error:
            if error.reason == "TLSV13_ALERT_CERTIFICATE_REQUIRED":
                raise SystemExit(0)
raise SystemExit(1)
"""


def private(path, directory=False):
    require(path.is_absolute(), "control and configuration paths must be absolute")
    info = path.lstat()
    require(info.st_uid == 0 and not info.st_mode & 0o077
            and (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)),
            "release configuration, control directory and token must be root-owned and private")
    return path


def validated_text(value, pattern):
    return value if isinstance(value, str) and pattern.fullmatch(value) else None


def status_run_id(value):
    return value if type(value) is int and 0 < value < 2**63 else None


def status_bundle(value):
    bundle = validated_text(value, STATUS_BUNDLE)
    if bundle == "baseline" or (bundle and status_run_id(int(bundle[4:]))):
        return bundle
    return None


def record_run_id(record):
    if not isinstance(record, dict):
        return None
    bundle = status_bundle(record.get("directory"))
    if not bundle or bundle == "baseline":
        return None
    run_id = int(bundle[4:])
    saved_id = record.get("run_id", run_id)
    return run_id if status_run_id(saved_id) == run_id else None


def status_event(action=None, outcome=None, run_id=None, message=None, updated_at=None):
    return dict(zip(STATUS_EVENT_KEYS, (action, outcome, status_run_id(run_id), message, updated_at)))


def validated_event(event):
    if not isinstance(event, dict):
        return status_event()
    action, outcome, run_id, message, timestamp = (event.get(key) for key in STATUS_EVENT_KEYS)
    if (action not in STATUS_ACTIONS or not isinstance(outcome, str)
            or message not in STATUS_MESSAGES.get(outcome, ())
            or not validated_text(timestamp, STATUS_TIMESTAMP)):
        return status_event()
    try:
        datetime.fromisoformat(timestamp)
    except ValueError:
        return status_event()
    return status_event(action, outcome, run_id, message, timestamp)


def trusted_status_owner(info):
    return info.st_uid == 0


def check_status_directory(info):
    require(stat.S_ISDIR(info.st_mode) and trusted_status_owner(info) and not info.st_mode & 0o022,
            "public status requires root-owned directories without group or other write access")


def check_status_acl(fd, path, dsm):
    try:
        attributes = os.listxattr(fd)
    except OSError as error:
        if not dsm or error.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP):
            raise
        attributes = ()
    require(not any("acl" in attribute.lower() for attribute in attributes),
            "public status requires paths without extended ACLs")
    if dsm:
        try:
            result = subprocess.run(["/usr/syno/bin/synoacltool", "-get", str(path)], timeout=5,
                                    env={"PATH": os.defpath, "LC_ALL": "C"},
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        except subprocess.TimeoutExpired as error:
            raise ReleaseError("could not verify public status path permissions") from error
        require(re.fullmatch(r"\(synoacltool\.c, [0-9]+\)It's Linux mode\n?", result.stdout),
                "public status requires DSM paths in Linux permission mode")


@contextmanager
def status_directory(path):
    # Anchor each lookup and reject symlinks in every component.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    dsm = Path("/etc.defaults/VERSION").exists() or Path("/usr/syno").is_dir()
    location = Path("/")
    fd = os.open(location, flags)
    try:
        check_status_directory(os.fstat(fd))
        check_status_acl(fd, location, dsm)
        for part in path.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            location /= part
            check_status_directory(os.fstat(fd))
            check_status_acl(fd, location, dsm)
        yield fd, dsm
    finally:
        os.close(fd)


def check_status_destination(fd, path, dsm):
    name = path.name
    try:
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    require(stat.S_ISREG(info.st_mode) and trusted_status_owner(info) and info.st_nlink == 1
            and stat.S_IMODE(info.st_mode) == 0o644,
            "public status destination must be a root-owned status file with mode 0644")
    try:
        with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as file:
            check_status_acl(file.fileno(), path, dsm)
            content = file.read(4097)
        require(len(content) <= 4096, "public status destination is occupied by an unrelated file")
        existing = json.loads(content)
        require(isinstance(existing, dict)
                and existing == {
                    **{key: validated_text(existing.get(key), SHA) for key in STATUS_DEPLOYMENT_KEYS[:-1]},
                    "current_bundle": status_bundle(existing.get("current_bundle")),
                    **validated_event(existing),
                }
                and (existing["last_run_id"] is None or status_run_id(existing["last_run_id"]) is not None),
                "public status destination is occupied by an unrelated file")
    except (ValueError, RecursionError) as error:
        raise ReleaseError("public status destination is occupied by an unrelated file") from error


def configured_status_path(config, config_path):
    if "status_file" not in config:
        return None
    value = config["status_file"]
    require(isinstance(value, str) and "\0" not in value, "public status_file must be an absolute file path")
    path = Path(value)
    require(path.anchor == "/" and str(path) == value and ".." not in path.parts and path.parent != Path("/"),
            "public status_file must be an absolute file path in a dedicated directory")
    protected = [HERE, config_path]
    protected.extend(Path(config[key]) for key in ("control_dir", "env_file", "token_file", "docker",
                                                  "manual_repo", "core_root") if key in config)
    try:
        for entry in protected:
            for location in (Path(os.path.abspath(entry)), entry.resolve()):
                require(path.parent not in (location, *location.parents) and location not in path.parents,
                        "public status directory must be separate from deployment files and control material")
    except RuntimeError as error:
        raise ReleaseError("could not validate public status directory separation") from error
    with status_directory(path.parent) as (fd, dsm):
        check_status_destination(fd, path, dsm)
    return path


def write_public_status(path, status):
    with status_directory(path.parent) as (fd, dsm):
        check_status_destination(fd, path, dsm)
        name = f".release-status-{secrets.token_hex(16)}"
        file_fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(file_fd, "w", encoding="utf-8") as file:
                json.dump(status, file)
                file.write("\n")
                file.flush()
                os.fchmod(file.fileno(), 0o644)
                os.fsync(file.fileno())
            os.replace(name, path.name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                pass


def write_state(path, state):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        json.dump(state, file)
        file.flush()
        os.fsync(file.fileno())
    os.replace(file.name, path)
    sync_directory(path.parent)


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def locked(root):
    with (root / "deploy.lock").open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ReleaseError("another deployment is running") from error
        yield lock.fileno()


class Deployment:
    def __init__(self, config, root, lock_fd):
        self.config = config
        self.root = root
        self.lock_fd = lock_fd
        self.target = config["target"]
        require(self.target in COMPOSE_FILES, "unknown deployment target")
        self.core = self.target == "core"
        self.service = "runtime" if self.core else "market-edition"
        self.key = "TRADEMIND_RUNTIME_IMAGE_REF" if self.core else "MARKET_EDITION_IMAGE"
        self.project = config["project"]
        require(re.fullmatch(r"[a-z0-9][a-z0-9_-]*", self.project), "invalid Compose project name")
        self.docker = config["docker"]
        require(Path(self.docker).is_absolute() and os.access(self.docker, os.X_OK),
                "configure an absolute executable Docker CLI path")
        self.state_file = root / "deployment.json"
        self.state = self.read_state()
        scope = [self.target, self.project, config["repository"].lower()]
        require(self.state.get("scope", scope) == scope, "deployment directory belongs to another service")
        self.state["scope"] = scope
        self.env = {"PATH": os.defpath + ":/usr/local/bin:/usr/syno/bin",
                    "HOME": str(Path.home()), "LANG": "C", "COMPOSE_PROJECT_NAME": self.project}
        self.status_file = None
        self.status_action = None
        self.status_candidate_id = None
        self.failure_code = None

    def read_state(self):
        if self.state_file.exists():
            state = json.loads(self.state_file.read_text(encoding="utf-8"))
            require(isinstance(state, dict), "deployment state must be a JSON object")
            return state
        return {"handled": 0, "current": None, "previous": None, "pending": None, "retry": None}

    def save(self):
        write_state(self.state_file, self.state)

    def status_snapshot(self):
        pending = self.state.get("pending")
        records = {key: self.state.get(key) for key in ("current", "previous", "retry")}
        records["pending"] = pending.get("candidate") if isinstance(pending, dict) else None
        records = {key: value if isinstance(value, dict) else {} for key, value in records.items()}
        return {
            **{key: validated_text(records[key].get("source_sha"), SHA) for key in STATUS_DEPLOYMENT_KEYS[:-1]},
            "current_bundle": status_bundle(records["current"].get("directory")),
            **validated_event(self.state.get("last_status")),
        }

    def publish_status(self):
        if self.status_file is not None:
            write_public_status(self.status_file, self.status_snapshot())

    def save_status(self, outcome, message):
        self.state["last_status"] = status_event(
            self.status_action, outcome, self.status_candidate_id, message,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        self.save()
        try:
            self.publish_status()
        except Exception:
            # The private journal drives verification and recovery. A later
            # status call can republish it after the public destination is fixed.
            print("public release status could not be published", file=sys.stderr)

    @contextmanager
    def command_status(self, action, run_id):
        self.status_action = action
        self.status_candidate_id = run_id
        self.failure_code = "invalid_options"
        try:
            yield
        except Exception:
            if self.status_action != "status" and self.failure_code:
                try:
                    # A failed state write may leave self.state ahead of the
                    # durable current, previous or pending records.
                    scope = self.state["scope"]
                    self.state = self.read_state()
                    self.state.setdefault("scope", scope)
                    self.save_status("error", self.failure_code)
                except Exception:
                    print("release error status could not be saved", file=sys.stderr)
            raise

    def mark_handled(self, *numbers):
        handled = self.state["handled"]
        handled_runs = set(self.state.get("handled_runs", ()))
        handled_runs.update(number for number in numbers if number > handled)
        # The legacy watermark stays a replay floor. Only a contiguous set of
        # handled runs can advance it without discarding an unhandled run.
        while handled + 1 in handled_runs:
            handled += 1
            handled_runs.remove(handled)
        self.state.update(handled=handled, handled_runs=sorted(handled_runs))

    def run(self, phase, args, *, env=None, timeout=120, capture=False, check=True):
        try:
            result = subprocess.run(args, env=self.env if env is None else env,
                                    stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, text=True, timeout=timeout,
                                    pass_fds=(self.lock_fd,))
        except (OSError, subprocess.TimeoutExpired) as error:
            raise ReleaseError(f"{phase} failed or timed out") from error
        require(not check or result.returncode == 0, f"{phase} failed (exit {result.returncode})")
        return result.stdout.strip() if capture else result.returncode

    def directory(self, record):
        return self.root / record["directory"]

    def compose(self, directory, *args, capture=False, env_file=None):
        return self.run("Compose " + args[0], [
            self.docker, "compose", "--project-name", self.project,
            "--env-file", str(directory / "deploy.env" if env_file is None else env_file),
            "-f", str(directory / COMPOSE_FILES[self.target][0]), *args,
        ], capture=capture)

    def source_env(self, image=None, path=None):
        text = (Path(self.config["env_file"]) if path is None else path).read_text(encoding="utf-8")
        assignment = re.compile(rf"^[ \t]*(?:export[ \t]+)?{self.key}[ \t]*=.*$", re.MULTILINE)
        base = assignment.sub("", text).strip()
        if image is None:
            return base
        return f"{base}\n{self.key}={image}\n"

    def image_metadata(self, image):
        result = self.run("image identity", [self.docker, "image", "inspect", "--format",
                                             INSPECT_IMAGE, image], capture=True)
        parts = result.split()
        require(len(parts) == 3 and IMAGE_ID.fullmatch(parts[0])
                and parts[1] == "linux/amd64" and SHA.fullmatch(parts[2]), "unexpected image identity")
        return parts[0], parts[2]

    def ensure_image(self, record):
        expected = record["image_id"], record["source_sha"]
        try:
            loaded = self.image_metadata(record["image"])
        except ReleaseError:
            archive = self.directory(record) / "image.tar"
            require(archive.is_file(), "verified image unavailable locally")
            require(digest(archive) == record["image_sha256"], "retained image archive SHA-256 mismatch")
            self.run("Docker image load", [self.docker, "load", "-i", str(archive)], timeout=300)
            loaded = self.image_metadata(record["image"])
        require(loaded == expected, "loaded image ID or revision differs from the verified release")

    def container(self, directory):
        ids = self.compose(directory, "ps", "--all", "--quiet", self.service, capture=True).split()
        require(len(ids) <= 1, "expected one container in the target Compose project")
        return ids[0] if ids else None

    def readiness(self, record, wait):
        directory = self.directory(record)
        deadline = time.monotonic() + (120 if wait else 0)
        while True:
            container = self.container(directory)
            if container:
                identity = self.run("container inspection", [
                    self.docker, "inspect", "--format", INSPECT_CONTAINER, container,
                ], capture=True).split()
                require(len(identity) == 2 and identity[0] == record["image_id"],
                        "running container does not use the verified image")
                status = identity[1]
                if self.core and status == "healthy":
                    return
                if not self.core and status in ("running", "healthy"):
                    result = self.run("receiver TLS readiness", [
                        self.docker, "exec", container, "python", "-c", MARKET_PROBE,
                    ], timeout=8, check=False)
                    if result == 0:
                        return
                require(status not in ("unhealthy", "restarting", "exited", "dead"), "service failed readiness")
            require(time.monotonic() < deadline, "service did not become ready")
            time.sleep(2)

    def core_script(self, script, record, *args):
        directory = self.directory(record)
        self.run(f"Core {script}", ["sh", str(HERE / script), *args], timeout=420, env={
            **self.env, "INVESTKITCHEN_DOCKER_BIN": self.docker, "INVESTKITCHEN_RELEASE_MODE": "1",
            "INVESTKITCHEN_PREFLIGHT_IMAGE_ID": record["image_id"],
            "TRADEMIND_SYNOLOGY_ROOT": self.config["core_root"],
            "TRADEMIND_RUNTIME_REPO_ROOT": str(directory),
            "TRADEMIND_RUNTIME_ENV_FILE": str(directory / "deploy.env"),
        })

    def activate(self, record):
        self.ensure_image(record)
        if self.core:
            self.core_script("cutover.sh", record)
        else:
            self.compose(self.directory(record), "up", "-d", "--no-build", "--pull", "never", self.service)
        self.readiness(record, wait=not self.core)

    def recover(self, outcome="success", message="interrupted_cutover_recovered"):
        pending = self.state["pending"]
        current = self.state["current"]
        candidate = pending["candidate"]
        self.status_candidate_id = record_run_id(candidate)
        self.failure_code = "recovery_failed"
        if current:
            self.activate(current)
            print(f"Restored {self.target} {current['source_sha']}.", flush=True)
        else:
            self.compose(self.directory(candidate), "stop", self.service)
            print(f"Stopped first {self.target} deployment. State was retained.", flush=True)
        if pending["operation"] == "release":
            self.mark_handled(candidate["number"], *candidate.get("superseded_runs", ()))
            self.state["retry"] = candidate
        self.state["pending"] = None
        self.save_status(outcome, message)
        self.failure_code = None

    def switch(self, candidate, operation):
        self.status_candidate_id = record_run_id(candidate)
        self.state["pending"] = {"operation": operation, "candidate": candidate}
        self.failure_code = "state_write_failed"
        self.save_status("pending", "cutover_pending")
        self.failure_code = "cutover_failed"
        try:
            self.activate(candidate)
        except ReleaseError as error:
            print(f"{self.target} cutover failed. {error}", flush=True)
            self.recover("error", "cutover_recovered")
            raise ReleaseError(f"{self.target} cutover failed and recovery completed") from error
        self.state["previous"], self.state["current"] = self.state["current"], candidate
        if operation == "release":
            self.mark_handled(candidate["number"], *candidate.get("superseded_runs", ()))
        self.state["retry"] = None
        self.state["pending"] = None
        self.failure_code = "state_write_failed"
        self.save_status("success", "verified")
        self.failure_code = None
        print(f"Verified {self.target} {candidate['source_sha']}.", flush=True)

    def verify_transition_env(self, current, candidate, *, allow_core_edition_env=False, allow_core_draft_env=False):
        current_dir, candidate_dir = self.directory(current), self.directory(candidate)
        current_env = self.source_env(path=current_dir / "deploy.env")
        candidate_path = candidate_dir / "deploy.env"
        candidate_env = self.source_env(path=candidate_path)
        if candidate_env == current_env:
            return
        require(self.core and (allow_core_edition_env != allow_core_draft_env),
                "deployment environment changed since the verified version")

        mode_key = CORE_DRAFT_MODE if allow_core_draft_env else CORE_EDITION_MODE
        feature = "draft" if allow_core_draft_env else "edition"
        keys = {mode_key, CORE_DRAFT_GRANT} if allow_core_draft_env else {mode_key, *CORE_EDITION_MOUNTS}
        additions, retained = {}, []
        for line in candidate_env.split("\n"):
            key, _, value = line.partition("=")
            if key in keys:
                require(key not in additions, f"duplicate Core {feature} environment setting")
                additions[key] = value
            else:
                retained.append(line)
        require("\n".join(retained).strip() == current_env and additions.keys() == keys
                and additions[mode_key] in ("enabled", "'enabled'", '"enabled"'),
                ("only the two Core draft enablement settings may be added" if allow_core_draft_env
                 else "only the three Core edition enablement settings may be added"))

        # Re-render the retained Compose file using the staged configuration and
        # the retained image. Both archived environments stay untouched.
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.root) as staged:
            staged.write(self.source_env(current["image"], path=candidate_path))
            staged.flush()
            baseline = self.compose(current_dir, "config", capture=True)
            require(baseline == self.compose(current_dir, "config", capture=True, env_file=Path(staged.name)),
                    f"Core {feature} settings changed the retained Compose configuration")

        rendered = json.loads(self.compose(candidate_dir, "config", "--format", "json", capture=True))
        service = rendered["services"][self.service]
        if allow_core_draft_env:
            self.verify_draft_access_file(rendered, service, additions[CORE_DRAFT_GRANT])
            return

        mounts = {mount["target"]: mount for mount in service["volumes"]}
        require(service["environment"].get(CORE_EDITION_MODE) == "enabled",
                "candidate does not enable Core edition reads")
        for key, target in CORE_EDITION_MOUNTS.items():
            mount = mounts.get(target, {})
            require(mount.get("type") == "bind" and mount.get("read_only") is True
                    and Path(mount.get("source", "")).is_absolute()
                    and mount["source"] == additions[key].strip("'\""),
                    "candidate Core edition bind mount does not match the read-only configuration")

    def verify_draft_access_file(self, rendered, service, configured_path):
        path = Path(configured_path.strip("'\""))
        user = re.fullmatch(r"([1-9][0-9]*):([1-9][0-9]*)", service.get("user", ""))
        mounts = [mount for mount in service.get("secrets", []) if mount.get("target") == CORE_DRAFT_SECRET]
        require(user and path.is_absolute() and path == path.resolve(strict=True) and len(mounts) == 1
                and service["environment"].get(CORE_DRAFT_MODE) == "enabled"
                and service["environment"].get("INVESTKITCHEN_STRATEGY_DRAFT_CONFIG_FILE") == f"/run/secrets/{CORE_DRAFT_SECRET}",
                "candidate Core draft secret binding is invalid")
        uid, gid = user.groups()
        mount = mounts[0]
        require(mount.get("source") == CORE_DRAFT_SECRET
                and str(mount.get("uid")) == uid and str(mount.get("gid")) == gid
                and mount.get("mode") in ("0400", 0o400)
                and rendered.get("secrets", {}).get(CORE_DRAFT_SECRET, {}).get("file") == str(path),
                "candidate Core draft secret does not match the verified access file")
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_uid == int(uid)
                and stat.S_IMODE(info.st_mode) in (0o400, 0o600),
                "Core draft access file must be private to the runtime user")

    def install(self, candidate, *, allow_core_edition_env=False, allow_core_draft_env=False):
        self.status_candidate_id = record_run_id(candidate)
        current = self.state["current"]
        directory = self.directory(candidate)
        self.failure_code = "active_verification_failed"
        if current:
            require(candidate["rollback_from"] == current["source_sha"],
                    "release rollback SHA does not match the verified active version")
            self.failure_code = "environment_verification_failed"
            self.verify_transition_env(current, candidate, allow_core_edition_env=allow_core_edition_env,
                                       allow_core_draft_env=allow_core_draft_env)
            self.failure_code = "active_verification_failed"
            self.ensure_image(current)
            self.readiness(current, wait=False)
        else:
            require(not self.core and candidate["rollback_from"] == "none", "adopt the live service first")
            container = self.container(directory)
            if container:
                failed = self.state["retry"]
                stopped = self.run("stopped receiver inspection", [
                    self.docker, "inspect", "--format", INSPECT_CONTAINER, container,
                ], capture=True)
                require(failed and stopped in (f"{failed['image_id']} exited", f"{failed['image_id']} created"),
                        "adopt the existing receiver before a release")
        self.failure_code = "image_verification_failed"
        self.ensure_image(candidate)
        self.failure_code = "compose_verification_failed"
        self.compose(directory, "config", "--quiet")
        if self.core:
            self.failure_code = "core_preflight_failed"
            self.core_script("install-image.sh", candidate, str(directory / "image.tar"))
        self.switch(candidate, "release")

    def adopt(self):
        self.failure_code = "adoption_failed"
        require(self.state["current"] is None, "a verified deployment is already recorded")
        source = Path(self.config["manual_repo"])
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            directory = Path(temp)
            for index, name in enumerate(COMPOSE_FILES[self.target]):
                if index and not (source / name).is_file():
                    continue
                path = directory / name
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source / name, path)
            shutil.copyfile(self.config["env_file"], directory / "deploy.env")
            container = self.container(directory)
            require(container, "no running service to adopt")
            image = self.run("running image reference", [
                self.docker, "inspect", "--format", "{{.Config.Image}}", container,
            ], capture=True)
            require(re.fullmatch(r"[a-z0-9][a-z0-9._/-]*:[a-zA-Z0-9_.-]+", image)
                    and not image.startswith("sha256:"),
                    "adoption requires a locally retained tagged image")
            image_id, source_sha = self.image_metadata(image)
            record = {"directory": "baseline", "image": image, "image_id": image_id, "source_sha": source_sha}
            (directory / "deploy.env").write_text(self.source_env(image), encoding="utf-8")
            self.keep_bundle(directory, record)
            self.readiness(record, wait=False)
            self.state["current"] = record
            self.failure_code = "state_write_failed"
            self.save_status("success", "adopted")
            self.failure_code = None
        print(f"Adopted verified {self.target} {source_sha}.")

    def keep_bundle(self, directory, record):
        for path in directory.rglob("*"):
            if path.is_file():
                with path.open("rb") as file:
                    os.fsync(file.fileno())
        for path, _, _ in os.walk(directory, topdown=False):
            sync_directory(path)
        final = self.directory(record)
        # Only an unreferenced staging directory can be replaced on a poll retry.
        require(all(not entry or entry["directory"] != record["directory"]
                    for entry in (self.state["current"], self.state["previous"], self.state["retry"])),
                "release directory already belongs to a recorded deployment")
        if final.exists():
            shutil.rmtree(final)
        directory.rename(final)
        sync_directory(self.root)

    def poll(self, github, run_id=None, *, allow_core_edition_env=False, allow_core_draft_env=False):
        self.status_candidate_id = run_id
        self.failure_code = "run_selection_failed"
        current = self.state["current"]
        baseline = current["source_sha"] if current else "none"
        handled_runs = set(self.state.get("handled_runs", ()))
        if run_id is None:
            runs, retired = github.releases_after(self.target, self.state["handled"], handled_runs)
            if retired:
                self.mark_handled(*retired)
                self.failure_code = "state_write_failed"
                self.save()
                self.failure_code = "run_selection_failed"
        else:
            selection = github.release_for_run(self.target, run_id)
            number = selection[0]["run_number"]
            runs = [selection] if number > self.state["handled"] and number not in handled_runs else []
        runs.sort(key=lambda entry: entry[0]["run_number"])
        transitions = [selection for selection in runs if selection[1] != baseline]
        compatible = [selection for selection in transitions if selection[2] == baseline]
        if compatible:
            # Preserve transition order; a fresh dispatch for the same pair can replace its artifact.
            first_source = compatible[0][1]
            *superseded, selection = [entry for entry in compatible if entry[1] == first_source]
        else:
            failed = self.state["retry"]
            hint = f" To reapply {failed['source_sha']}, use retry." if failed else ""
            if transitions:
                self.failure_code = "no_compatible_release"
                self.status_candidate_id = transitions[0][0]["id"]
                require(current or not self.core, "adopt the live service first")
                raise ReleaseError(f"No eligible {self.target} release with rollback_from={baseline}."
                                   f" Wait for or dispatch a compatible predecessor.{hint}")
            if not runs or failed:
                if failed and self.status_candidate_id is None:
                    self.status_candidate_id = record_run_id(failed)
                self.failure_code = "state_write_failed"
                self.save_status("noop", "retry_available" if failed else "no_approved_release")
                print(f"No new approved {self.target} release.{hint}")
                return
            selection = runs[-1]
            superseded = []

        run, source, _ = selection
        self.status_candidate_id = status_run_id(run["id"])
        require(self.status_candidate_id is not None, "invalid GitHub workflow run ID")
        self.failure_code = "source_verification_failed"
        github.verify_source(selection)
        if source == baseline:
            self.failure_code = "active_verification_failed"
            self.readiness(current, wait=False)
            self.mark_handled(run["run_number"])
            self.failure_code = "state_write_failed"
            self.save_status("noop", "already_current")
            print(f"Already verified {self.target} {source}.")
            return
        self.failure_code = "bundle_staging_failed"
        with tempfile.TemporaryDirectory(dir=self.root) as temp:
            directory = Path(temp)
            self.failure_code = "artifact_verification_failed"
            candidate = github.fetch(self.target, selection, directory)
            self.failure_code = "bundle_staging_failed"
            candidate["directory"] = f"run-{run['id']}"
            candidate["superseded_runs"] = [entry[0]["run_number"] for entry in superseded]
            (directory / "deploy.env").write_text(self.source_env(candidate["image"]), encoding="utf-8")
            self.keep_bundle(directory, candidate)
            self.install(candidate, allow_core_edition_env=allow_core_edition_env,
                         allow_core_draft_env=allow_core_draft_env)


def execute_command(deployment, args):
    config = deployment.config
    with deployment.command_status(args.command, args.run_id):
        require(not args.allow_core_edition_env
                or (deployment.core and (args.run_id is not None or args.command == "retry")),
                "--allow-core-edition-env requires an explicit Core release or retry")
        require(not args.allow_core_draft_env
                or (deployment.core and (args.run_id is not None or args.command == "retry")),
                "--allow-core-draft-env requires an explicit Core release or retry")
        if args.command == "status":
            deployment.publish_status()
            print(json.dumps(deployment.status_snapshot()))
            return
        if deployment.state["pending"]:
            deployment.status_action = "recover"
            deployment.recover()
            raise ReleaseError("interrupted cutover recovered; review status before retrying")
        if args.command == "adopt":
            deployment.adopt()
        elif args.command == "rollback":
            deployment.failure_code = "no_predecessor"
            previous = deployment.state["previous"]
            require(previous, "no compatible verified predecessor")
            deployment.switch(previous, "rollback")
        elif args.command == "retry":
            deployment.failure_code = "no_retry"
            failed = deployment.state["retry"]
            require(failed, "no failed cutover is recorded")
            deployment.status_candidate_id = record_run_id(failed)
            deployment.failure_code = "environment_verification_failed"
            require(deployment.source_env(path=deployment.directory(failed) / "deploy.env")
                    == deployment.source_env(), "deployment environment changed since failed cutover")
            deployment.install(failed, allow_core_edition_env=args.allow_core_edition_env,
                               allow_core_draft_env=args.allow_core_draft_env)
        else:
            deployment.failure_code = "github_configuration_failed"
            repository = config["repository"]
            operators = config["operator_ids"]
            require(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
                    and operators and all(type(operator) is int and operator > 0 for operator in operators),
                    "configure the GitHub repository and trusted operator IDs")
            token = private(Path(config["token_file"])).read_text(encoding="utf-8").strip()
            require(token and not any(value.isspace() for value in token), "invalid GitHub read token")
            deployment.poll(GitHub(repository, operators, token), args.run_id,
                            allow_core_edition_env=args.allow_core_edition_env,
                            allow_core_draft_env=args.allow_core_draft_env)


def main(*, validate_config=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("command", choices=("poll", "adopt", "retry", "rollback", "status"))
    parser.add_argument("--run-id", type=int, help="poll one approved GitHub run when listing is unavailable")
    transition = parser.add_mutually_exclusive_group()
    transition.add_argument("--allow-core-edition-env", action="store_true",
                            help="verify three additive edition settings for an explicit Core release or retry")
    transition.add_argument("--allow-core-draft-env", action="store_true",
                            help="verify two additive strategy draft settings for an explicit Core release or retry")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        require(args.run_id is None or (args.command == "poll" and args.run_id > 0),
                "--run-id requires poll and a positive GitHub run ID")
        require(os.geteuid() == 0, "run the deployment command as root")
        config = json.loads(private(args.config).read_text(encoding="utf-8"))
        require(isinstance(config, dict), "deployment configuration must be a JSON object")
        if validate_config is not None:
            validate_config(config)
        root = private(Path(config["control_dir"]), directory=True)
        status_file = configured_status_path(config, args.config)
        with locked(root) as lock_fd:
            deployment = Deployment(config, root, lock_fd)
            deployment.status_file = status_file
            execute_command(deployment, args)
    except ReleaseError as error:
        parser.exit(1, f"{error}\n")
    except RELEASE_INPUT_ERRORS:
        parser.exit(1, "release configuration, deployment state, or artifact could not be read\n")
    except Exception:
        parser.exit(1, "unexpected release failure\n")


if __name__ == "__main__":
    main()
