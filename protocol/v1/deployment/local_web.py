"""Foreground Windows-native product web CLI with a dedicated local profile."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from getpass import getpass
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys

from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants
from protocol.v1.security.read_grants import MARKET_EDITION_READ_PERMISSION

SUBJECT = "local"
SCOPE = "web-local"
DEFAULT_PORT = 8765


class ProfileError(RuntimeError):
    pass


def port_number(value):
    try:
        port = int(value)
    except ValueError:
        port = 0
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError("choose a port from 1024 to 65535")
    return port


def profile_path(value):
    root = Path(os.path.abspath(value))
    for path in (root, *root.parents):
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ProfileError("The profile path must not use a Windows reparse point.")
        if (path / ".git").exists():
            raise ProfileError("Choose a dedicated profile outside Git.")
    return root


def require_file(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ProfileError("A profile file is not a regular file owned by this profile.")


@contextmanager
def running_lock(path):
    import msvcrt

    require_file(path)
    with path.open("r+b") as lock:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ProfileError("This web profile is already running or its lock is unavailable.") from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def default_grants():
    return [{
        "subject": SUBJECT, "permissions": [MARKET_EDITION_READ_PERMISSION],
        "market_edition_scope_id": SCOPE,
    }]


def init_profile(root, password, *, sample=False):
    grants = read_grants(default_grants())
    if not 16 <= len(password) <= 512 or not password.strip():
        raise ProfileError("Use a passphrase of 16 to 512 characters.")
    try:
        root.mkdir(mode=0o700)
    except FileExistsError as exc:
        raise ProfileError("Choose a new directory for the web profile.") from exc
    lock = root / "web.lock"
    lock.write_bytes(b"0")
    with running_lock(lock):
        sessions = LocalResearchSessions(root / "web-sessions.sqlite", grants)
        sessions.initialize()
        sessions.set_password(SUBJECT, password)
        editions = MarketEditionStore(root / "editions.sqlite")
        editions.initialize()
        if sample:
            from protocol.v1.deployment.local_web_sample import seed_sample_editions

            seed_sample_editions(editions, scope=SCOPE)
        with (root / "web-profile.json").open("x", encoding="utf-8") as manifest:
            json.dump({"version": 1, "grants": default_grants(), "sample": sample}, manifest)


def web_app(root, port, web_dist):
    from protocol.v1.transport.local_web_http import create_local_web_app

    for name in ("web-profile.json", "web-sessions.sqlite", "editions.sqlite"):
        require_file(root / name)
    if not (web_dist / "index.html").is_file() or not (web_dist / "assets").is_dir():
        raise ProfileError("Build the product web app and pass its dist directory.")
    manifest = json.loads((root / "web-profile.json").read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or set(manifest) != {"version", "grants", "sample"}
            or type(manifest["version"]) is not int or manifest["version"] != 1
            or type(manifest["sample"]) is not bool):
        raise ProfileError("Invalid web profile configuration.")
    sessions = LocalResearchSessions(root / "web-sessions.sqlite", read_grants(manifest["grants"]))
    if not sessions.has_credentials():
        raise ProfileError("The web profile has no registered credentials.")
    return create_local_web_app(sessions, port=port, web_dist=web_dist, editions=root / "editions.sqlite",
                                sample=manifest["sample"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    setup = sub.add_parser("init", help="create a new web profile and set its local passphrase")
    setup.add_argument("--profile", required=True, type=Path)
    setup.add_argument("--sample", action="store_true", help="seed only contract-validated synthetic market editions")
    serve = sub.add_parser("serve", help="run in the foreground on 127.0.0.1")
    serve.add_argument("--profile", required=True, type=Path)
    serve.add_argument("--web-dist", required=True, type=Path)
    serve.add_argument("--port", type=port_number, default=DEFAULT_PORT)
    args = parser.parse_args(argv)

    try:
        if os.name != "nt":
            raise ProfileError("Use this entry point on Windows.")
        root = profile_path(args.profile)
        if args.operation == "init":
            print(f"Local username: {SUBJECT}")
            if not sys.stdin.isatty():
                raise ProfileError("Initialize the profile in an interactive terminal.")
            password = getpass("Local passphrase: ")
            if password != getpass("Repeat passphrase: "):
                raise ProfileError("Passphrases do not match.")
            init_profile(root, password, sample=args.sample)
            return
        import uvicorn

        with running_lock(root / "web.lock"):
            app = web_app(root, args.port, args.web_dist.resolve())
            uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False,
                        ws="none", access_log=False, log_level="info")
    except ProfileError as exc:
        parser.exit(1, f"{exc}\n")
    except (ValueError, OSError, sqlite3.Error):
        parser.exit(1, "Could not open or initialize the local web profile. Check its location and permissions.\n")


if __name__ == "__main__":
    main()
