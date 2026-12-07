"""Manage a persistent, loopback-only InvestKitchen research service under Linux/WSL."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import signal
import socket
import sqlite3
import subprocess
import sys
from tempfile import NamedTemporaryFile
import time
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from uuid import uuid4

from protocol.v1.deployment import local_research_setup as setup
from protocol.v1.security.local_research_sessions import LocalResearchSessions, OWNER_PERMISSIONS, read_grants

MODULE = "protocol.v1.deployment.local_research"
DEFAULT_PORT = 8090
FIXTURE_PORTS = {8091, 18090}


class ServiceError(RuntimeError):
    pass


class PortInUse(ServiceError):
    pass


class StartupTimedOut(ServiceError):
    pass


class EndpointChanged(ServiceError):
    pass


class Profile:
    def __init__(self, path):
        if path.is_symlink():
            raise ServiceError("The profile root must be a real directory.")
        self.root = path.resolve()
        if any((parent / ".git").exists() for parent in (self.root, *self.root.parents)):
            raise ServiceError("The profile must be outside Git.")
        self.config = self.root / "config" / "profile.json"
        self.state = self.root / "state"
        self.control = self.root / "run"
        self.pid = self.control / "process.json"
        self.lock = self.control / "service.lock"
        self.research = self.state / "research.sqlite"
        self.editions = self.state / "editions.sqlite"
        self.knowledge = self.state / "knowledge"

    def prepare(self, *, initialize=False):
        if initialize:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        private_directory(self.root)
        for path in (self.config.parent, self.state, self.control, self.knowledge):
            if initialize or path == self.control:
                path.mkdir(mode=0o700, exist_ok=True)
            private_directory(path)
        for path in (self.config, self.research, self.editions, self.pid, self.lock,
                     self.control / "control.lock", self.control / "service.log"):
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise ServiceError("Profile files must be regular files inside the profile.")

    def settings(self):
        config = json.loads(self.config.read_text(encoding="utf-8"))
        if (not isinstance(config, dict) or set(config) - {"port", "grants", "profile_id", "materials_optional"}
                or type(config.get("materials_optional", False)) is not bool):
            raise ValueError("Invalid profile config")
        port = config["port"]
        validate_port(port)
        profile_id = config.get("profile_id")
        if "profile_id" in config and (not isinstance(profile_id, str) or not re.fullmatch(r"[0-9a-f]{32}", profile_id)):
            raise ServiceError("Invalid profile identifier in config/profile.json.")
        return {"port": port, "profile_id": profile_id}, read_grants(config["grants"])

    def materials_optional(self):
        return json.loads(self.config.read_text(encoding="utf-8")).get("materials_optional", False)

    def prepare_knowledge(self, scope):
        path = self.knowledge / scope
        path.mkdir(mode=0o700, exist_ok=True)
        private_directory(path)
        if any((path / name).is_symlink() for name in ("knowledge-journal.jsonl", ".knowledge-journal.lock")):
            raise ServiceError("Knowledge must be stored inside its own scope directory.")
        return path

    def portfolio_stores(self):
        from protocol.v1.runtime.native_write_store import NativeWriteStore
        from protocol.v1.runtime.portfolio_checkpoint import PortfolioCheckpointStore

        checkpoints = PortfolioCheckpointStore(self.state / "portfolio-checkpoints")
        writes = NativeWriteStore(self.state / "portfolio-journal")
        for name, store in (("portfolio-checkpoints", checkpoints), ("portfolio-journal", writes)):
            directory = self.state / name
            directory.mkdir(mode=0o700, exist_ok=True)
            private_directory(directory)
            for path in (store.journal_path, store.lock_path):
                if path.is_symlink() or (path.exists() and not path.is_file()):
                    raise ServiceError("Portfolio journals must be regular files inside the profile.")
        return checkpoints, writes

    def init(self, args):
        if self.config.exists():
            raise ServiceError("Profile already initialized. Its configuration was preserved.")
        grant = {
            "subject": args.subject, "permissions": list(OWNER_PERMISSIONS),
            "research_thesis_scope_id": args.research_scope, "market_edition_scope_id": args.market_scope,
        }
        read_grants([grant])
        validate_port(args.port)
        self.prepare_knowledge(args.research_scope)
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.config.parent) as handle:
                json.dump({"port": args.port, "profile_id": uuid4().hex, "grants": [grant]},
                          handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
                os.link(handle.name, self.config)
        except FileExistsError:
            raise ServiceError("Profile already initialized. Its configuration was preserved.") from None
        print("Profile initialized. Register its owner's passphrase with password.")

    def password(self, args):
        self.require_stopped()
        _, grants = self.settings()
        subject = args.subject
        if subject is None and not args.password_stdin:
            subject = setup.local_input("Local login name: ")
        if subject not in grants:
            raise ServiceError("Add the subject to the local profile grants first.")
        if args.subject is None and not args.replace and setup.has_password(self.research, {subject}):
            print("Passphrase already registered. Existing credentials were preserved.")
            return
        if args.password_stdin:
            password = sys.stdin.readline(514).rstrip("\r\n")
        else:
            if not sys.stdin.isatty():
                raise ServiceError("Use an interactive WSL terminal or supply a private pipe with --password-stdin.")
            password = setup.local_input("Passphrase: ")
            if password != setup.local_input("Repeat passphrase: "):
                raise ServiceError("Passphrases did not match.")
        self.register_password(subject, password, grants)
        print("Passphrase registered. Previous sessions for this subject were revoked.")

    def register_password(self, subject, password, grants):
        if subject not in grants or not 16 <= len(password) <= 512 or not password.strip():
            raise ValueError("A registered subject and a passphrase of 16–512 characters are required.")
        sessions = LocalResearchSessions(self.research, grants)
        sessions.initialize()
        sessions.set_password(subject, password)

    def revoke_sessions(self):
        self.require_stopped()
        _, grants = self.settings()
        if self.research.exists():
            sessions = LocalResearchSessions(self.research, grants)
            sessions.initialize()
            sessions.revoke_sessions()
        print("Local sessions revoked.")

    def require_stopped(self):
        if self.running() is not None:
            raise ServiceError("Stop the service before changing credentials or revoking sessions.")

    def running(self):
        with self.lock.open("a+b") as handle:
            if try_lock(handle):
                return None
            try:
                record = json.loads(self.pid.read_text(encoding="ascii"))
                if process_start(record["pid"]) == record["start"]:
                    return record
            except FileNotFoundError:
                pass
            if try_lock(handle):
                return None
            raise ServiceError("Service lock is held without a matching process.")


def private_directory(path):
    if path.is_symlink() or not path.is_dir():
        raise ServiceError("The profile and state directories must be real directories.")
    info = path.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ServiceError("Profile directories must be owned by the WSL user with mode 0700.")


def try_lock(handle):
    import fcntl

    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def process_start(pid):
    # The command name is enclosed in parentheses and can contain spaces.
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


def url(port):
    return f"http://127.0.0.1:{port}"


def validate_port(port):
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ServiceError("Use an integer port between 1024 and 65535.")
    if port in FIXTURE_PORTS:
        raise ServiceError("Ports 8091 and 18090 are reserved for synthetic fixtures.")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def ready(endpoint, *, legacy_running=False):
    port = endpoint["port"]
    health = {"status": "ok", "profile": "local-research"}
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(url(port) + "/healthz", timeout=0.5) as response:
            if response.status != 200:
                return False
            body = response.read(1025)
            if len(body) > 1024:
                return False
            data = json.loads(body)
            return data == {**health, **endpoint} or (
                legacy_running and endpoint["profile_id"] is None and data == health
            )
    except (URLError, OSError, ValueError):
        return False


def check_running_endpoint(record, endpoint):
    if any(record.get(key) != value for key, value in endpoint.items()):
        raise EndpointChanged("Running service differs from config/profile.json. Check the config before restarting.")


def start(profile, *, expected=None):
    setup.require_complete(profile)
    endpoint, grants = profile.settings()
    if expected is not None and endpoint != expected:
        raise EndpointChanged("Configured endpoint changed before startup.")
    record = profile.running()
    if record is not None:
        check_running_endpoint(record, endpoint)
        raise ServiceError("Service is already running for this profile.")
    port = endpoint["port"]
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener, profile.lock.open("a+b") as lock:
        if not try_lock(lock):
            raise ServiceError("Service is already running for this profile.")
        if not setup.has_password(profile.research, grants):
            raise ServiceError("Register a passphrase before starting the service.")
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind(("127.0.0.1", port))
            listener.listen(128)
        except OSError:
            raise PortInUse(f"Could not reserve {url(port)}. Check the configured port for another listener.") from None
        with (profile.control / "service.log").open("ab") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", MODULE, "--root", str(profile.root), "_serve",
                 str(listener.fileno()), str(lock.fileno())],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                pass_fds=(listener.fileno(), lock.fileno()),
            )
        try:
            record = {"pid": process.pid, "start": process_start(process.pid), **endpoint}
            profile.pid.write_text(json.dumps(record), encoding="ascii")
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline and process.poll() is None:
                if ready(endpoint) and process.poll() is None:
                    print(f"Running {url(port)}")
                    return
                time.sleep(0.1)
            if process.poll() is None:
                raise StartupTimedOut("Service startup timed out. See run/service.log.")
            raise ServiceError("Service failed its startup check. See run/service.log.")
        except BaseException:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            raise


def desktop_start(profile, port, profile_id):
    endpoint, grants = profile.settings()
    if endpoint != {"port": port, "profile_id": profile_id}:
        return 6
    record = profile.running()
    if record is not None:
        if any(record.get(key) != value for key, value in endpoint.items()):
            return 6
        return 7
    details = setup.readiness_details(profile, endpoint, grants, running=False)
    if details["login"] != "registered" or setup.missing_materials(details):
        return 3
    try:
        start(profile, expected=endpoint)
    except PortInUse:
        return 4
    except StartupTimedOut:
        return 5
    except EndpointChanged:
        return 6
    return 0


def stop(profile):
    record = profile.running()
    if record is None:
        print("Stopped")
        return
    with process_handle(record) as handle:
        if handle is not None:
            try:
                signal.pidfd_send_signal(handle, signal.SIGTERM)
            except ProcessLookupError:
                pass
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if profile.running() is None:
            print("Stopped")
            return
        time.sleep(0.1)
    raise ServiceError("Service is still stopping. Check status and run/service.log before retrying.")


@contextmanager
def process_handle(record):
    try:
        handle = os.pidfd_open(record["pid"])
    except ProcessLookupError:
        yield None
        return
    try:
        try:
            same_process = process_start(record["pid"]) == record["start"]
        except FileNotFoundError:
            same_process = False
        yield handle if same_process else None
    finally:
        os.close(handle)


def serve(profile, args):
    import uvicorn

    from protocol.v1.runtime.market_edition_store import MarketEditionStore
    from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
    from protocol.v1.transport.mcp_http import create_local_research_app

    endpoint, grants = profile.settings()
    port = endpoint["port"]
    with socket.socket(fileno=args.socket_fd) as listener, os.fdopen(args.lock_fd, "a+b") as lock:
        inherited, expected = os.fstat(lock.fileno()), profile.lock.stat()
        if (listener.getsockname() != ("127.0.0.1", port)
                or (inherited.st_dev, inherited.st_ino) != (expected.st_dev, expected.st_ino) or not try_lock(lock)):
            raise ServiceError("Service requires the controller's pre-bound loopback listener and lock.")
        sessions = LocalResearchSessions(profile.research, grants)
        sessions.initialize()
        MarketEditionStore(profile.editions).initialize()
        knowledge = {}
        for scope in {grant.research_thesis_scope_id for grant in grants.values()} - {None}:
            store = NativeKnowledgeStore(profile.prepare_knowledge(scope))
            store.read_journal()
            knowledge[scope] = store
        app = create_local_research_app(sessions, port=port, market_edition_database=profile.editions,
                                        knowledge_for_scope=knowledge.__getitem__,
                                        portfolio_stores=profile.portfolio_stores(),
                                        profile_id=endpoint["profile_id"])
        config = uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning",
                                 proxy_headers=False, ws="none", timeout_graceful_shutdown=8)
        uvicorn.Server(config).run(sockets=[listener])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.home() / ".local/share/investkitchen")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("--subject", required=True)
    init.add_argument("--research-scope", required=True)
    init.add_argument("--market-scope", required=True)
    init.add_argument("--port", type=int, default=DEFAULT_PORT)
    first_use = commands.add_parser("setup", help="Enter the local username and approved scope IDs privately")
    first_use.add_argument("--port", type=int, default=28090)
    password = commands.add_parser("password")
    password.add_argument("subject", nargs="?")
    password.add_argument("--password-stdin", action="store_true")
    password.add_argument("--replace", action="store_true", help="Replace an existing passphrase using hidden input")
    attach = commands.add_parser("attach", help="Attach selected approved backups to a stopped profile")
    source = attach.add_mutually_exclusive_group()
    source.add_argument("--stdin", action="store_true", help="Read a private JSON selection from stdin")
    source.add_argument("--resume", action="store_true", help="Complete an interrupted attachment")
    commands.add_parser("backup", help="Back up the stopped profile to its private backups directory")
    commands.add_parser("prepare", help="Create the private profile directories without assigning scopes")
    commands.add_parser("readiness", help="Report onboarding and service status without private identifiers")
    for command in ("endpoint", "start", "status", "stop", "restart", "revoke-sessions"):
        commands.add_parser(command)
    desktop = commands.add_parser("desktop-start", help="Start only the prepared profile expected by Analyst")
    desktop.add_argument("--port", type=int, required=True)
    desktop.add_argument("--profile-id", required=True)
    wizard = commands.add_parser("desktop-setup", help="Run one local onboarding operation over a private JSON pipe")
    wizard.add_argument("action", choices=("status", "inspect", "preview", "apply", "resume", "password"))
    worker = commands.add_parser("_serve")
    worker.add_argument("socket_fd", type=int)
    worker.add_argument("lock_fd", type=int)
    args = parser.parse_args(argv)
    if sys.platform != "linux" or not hasattr(os, "pidfd_open"):
        parser.error("Use Linux/WSL2 with Python 3.11+ and pidfd support.")
    os.umask(0o077)
    try:
        profile = Profile(args.root)
        if args.command == "desktop-setup":
            from protocol.v1.deployment.local_research_desktop import run

            return run(profile, args.action)
        if args.command == "readiness" and not profile.root.exists():
            return setup.unconfigured()
        profile.prepare(initialize=args.command in {"init", "setup", "prepare"})
        if args.command == "setup" and not profile.config.exists():
            if any(path.is_symlink() or path.is_file()
                   for folder in (profile.state, profile.config.parent) for path in folder.rglob("*")):
                raise ServiceError("Existing profile data requires its original configuration.")
            validate_port(args.port)
            args.subject = setup.local_input("Local login name: ")
            args.research_scope = setup.local_input("Approved research scope ID: ")
            args.market_scope = setup.local_input("Approved market edition scope ID: ")
        if args.command == "_serve":
            serve(profile, args)
            return 0
        with (profile.control / "control.lock").open("a+b") as controller:
            import fcntl

            try:
                mode = fcntl.LOCK_EX
                if args.command == "readiness":
                    mode = fcntl.LOCK_SH | fcntl.LOCK_NB
                elif args.command == "desktop-start":
                    mode |= fcntl.LOCK_NB
                fcntl.flock(controller, mode)
            except BlockingIOError:
                if args.command == "desktop-start":
                    return 7
                return setup.result("error", 2, reason="busy")
            if args.command not in {"readiness", "attach", "stop"}:
                setup.require_complete(profile)
            if args.command == "init":
                profile.init(args)
            elif args.command == "prepare":
                if profile.config.exists():
                    profile.settings()
                print("Private profile directories are ready.")
            elif args.command == "setup":
                if profile.config.exists():
                    profile.settings()
                    print("Existing profile preserved.")
                else:
                    profile.init(args)
            elif args.command == "password":
                profile.password(args)
            elif args.command == "backup":
                profile.require_stopped()
                profile.settings()
                print(setup.backup(profile))
            elif args.command == "attach":
                profile.require_stopped()
                setup.attach(profile, args)
            elif args.command == "revoke-sessions":
                profile.revoke_sessions()
            elif args.command == "endpoint":
                endpoint, _ = profile.settings()
                print(json.dumps(endpoint))
            elif args.command == "start":
                start(profile)
            elif args.command == "desktop-start":
                validate_port(args.port)
                if not re.fullmatch(r"[0-9a-f]{32}", args.profile_id):
                    raise ServiceError("Invalid desktop profile identifier.")
                if not profile.config.is_file():
                    return 3
                return desktop_start(profile, args.port, args.profile_id)
            elif args.command == "stop":
                stop(profile)
            elif args.command == "restart":
                endpoint, _ = profile.settings()
                record = profile.running()
                if record is not None:
                    check_running_endpoint(record, endpoint)
                stop(profile)
                start(profile)
            elif args.command == "readiness":
                if not profile.config.exists():
                    return setup.unconfigured()
                endpoint, grants = profile.settings()
                record = profile.running()
                if record is not None:
                    check_running_endpoint(record, endpoint)
                    if not ready(endpoint, legacy_running=True):
                        raise ServiceError("Running service did not return health for the configured endpoint.")
                return setup.readiness(profile, endpoint, grants, running=record is not None)
            else:
                endpoint, _ = profile.settings()
                record = profile.running()
                if record is None:
                    print("Stopped")
                    return 1
                check_running_endpoint(record, endpoint)
                if not ready(endpoint, legacy_running=True):
                    raise ServiceError("Running service did not return health for the configured endpoint.")
                print(f'Running {url(endpoint["port"])}')
    except (ServiceError, setup.SetupError) as exc:
        if args.command == "readiness":
            print(json.dumps({"state": "error"}))
        print(str(exc), file=sys.stderr)
        return 2
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error, EOFError):
        if args.command == "readiness":
            print(json.dumps({"state": "error"}))
        print("Local service configuration or state error. Check the private profile and run/service.log.",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
