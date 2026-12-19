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
import tempfile

from protocol.v1.runtime.market_edition_store import MarketEditionStore
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants
from protocol.v1.security.read_grants import MARKET_EDITION_READ_PERMISSION

SUBJECT = "local"
SCOPE = "web-local"
DEFAULT_PORT = 8765
DATA_FILE = "web-data.sqlite"
PROFILE_FILE = "web-profile.json"
DOMAIN_DIRECTORIES = ("portfolio-checkpoints", "portfolio-writes", "knowledge-sources")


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


def require_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ProfileError("Use regular directories for the local profile data stores.")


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
        "subject": SUBJECT, "permissions": [MARKET_EDITION_READ_PERMISSION, "market_edition.import",
                                             "watchlist.read", "watchlist.update", "portfolio.read", "portfolio.update",
                                             "knowledge.read", "knowledge.write", "research_thesis.read", "research_thesis.write"],
        "market_edition_scope_id": SCOPE,
        "research_thesis_scope_id": SCOPE,
        "portfolio_account_scope": [{"portfolio_id": "manual-local", "account_id": "first-account"}],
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
        for name in DOMAIN_DIRECTORIES:
            (root / name).mkdir(mode=0o700)
        make_reviews(root, sessions, editions, [])
        if sample:
            from protocol.v1.deployment.local_web_sample import seed_sample_editions

            seed_sample_editions(editions, scope=SCOPE)
        with (root / PROFILE_FILE).open("x", encoding="utf-8") as manifest:
            json.dump({"version": 2, "grants": default_grants(), "sample": sample, "publishers": []}, manifest)


def read_manifest(root):
    require_file(root / PROFILE_FILE)
    manifest = json.loads((root / PROFILE_FILE).read_text(encoding="utf-8"))
    if (not isinstance(manifest, dict) or type(manifest.get("version")) is not int
            or manifest["version"] not in (1, 2) or type(manifest.get("sample")) is not bool):
        raise ProfileError("Invalid web profile configuration.")
    keys = {"version", "grants", "sample"}
    if manifest["version"] == 2:
        keys.add("publishers")
    if set(manifest) != keys:
        raise ProfileError("Invalid web profile configuration.")
    return manifest


def make_reviews(root, sessions, editions, publisher_rows):
    from protocol.v1.runtime.native_write_store import NativeWriteStore
    from protocol.v1.runtime.portfolio_checkpoint import PortfolioCheckpointStore
    from protocol.v1.runtime.research_thesis_store import ResearchThesisStore
    from protocol.v1.runtime.web_interest import InterestHandler, edition_catalog
    from protocol.v1.runtime.web_knowledge import KnowledgeSourceHandler, WebThesisHandler
    from protocol.v1.runtime.web_manual_portfolio import WebManualPortfolio
    from protocol.v1.runtime.web_market_import import WebMarketImport, publisher_policy
    from protocol.v1.runtime.web_reviews import WebReviews

    market_import = WebMarketImport(editions, publisher_policy(publisher_rows))
    market_import.initialize()
    interest = InterestHandler(lambda grant: edition_catalog(editions.database, grant))
    portfolio = WebManualPortfolio(PortfolioCheckpointStore(root / "portfolio-checkpoints"),
                                   NativeWriteStore(root / "portfolio-writes"), clock=sessions.clock)
    thesis_store = ResearchThesisStore(root / DATA_FILE, clock=sessions.clock)
    thesis_store.initialize()
    sources = KnowledgeSourceHandler(root / "knowledge-sources", clock=sessions.clock)
    theses = WebThesisHandler(thesis_store, sources)
    reviews = WebReviews(root / DATA_FILE, {"market-import": market_import, "watchlist": interest,
                                            "manual-portfolio": portfolio, "knowledge-source": sources,
                                            "web-thesis": theses}, clock=sessions.clock)
    reviews.initialize()
    with reviews.connect(write=True) as db:
        interest.initialize(db)
        theses.initialize(db)
    return reviews


def register_publisher(root, row):
    from protocol.v1.runtime.web_market_import import PERMISSION, publisher_policy

    with running_lock(root / "web.lock"):
        manifest = read_manifest(root)
        if manifest["version"] != 2:
            raise ProfileError("Publisher registration requires a profile initialized with import support.")
        grants = read_grants(manifest["grants"])
        if not any(grant.market_edition_scope_id == row["scope_id"] and PERMISSION in grant.permissions
                   for grant in grants.values()):
            raise ProfileError("The profile does not allow market import for this scope.")
        manifest["publishers"].append(row)
        publisher_policy(manifest["publishers"])
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=root, prefix=".publishers-",
                                             delete=False) as handle:
                temporary = Path(handle.name)
                json.dump(manifest, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, root / PROFILE_FILE)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def web_app(root, port, web_dist):
    from protocol.v1.transport.local_web_http import create_local_web_app

    for name in ("web-sessions.sqlite", "editions.sqlite"):
        require_file(root / name)
    if not (web_dist / "index.html").is_file() or not (web_dist / "assets").is_dir():
        raise ProfileError("Build the product web app and pass its dist directory.")
    manifest = read_manifest(root)
    sessions = LocalResearchSessions(root / "web-sessions.sqlite", read_grants(manifest["grants"]))
    if not sessions.has_credentials():
        raise ProfileError("The web profile has no registered credentials.")
    database = root / "editions.sqlite"
    reviews = None
    if manifest["version"] == 2:
        require_file(root / DATA_FILE)
        for name in DOMAIN_DIRECTORIES:
            require_directory(root / name)
        reviews = make_reviews(root, sessions, MarketEditionStore(database), manifest["publishers"])
    return create_local_web_app(sessions, port=port, web_dist=web_dist, editions=database,
                                sample=manifest["sample"], reviews=reviews)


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
    publisher = sub.add_parser("register-publisher", help="trust a market edition publisher in a stopped profile")
    publisher.add_argument("--profile", required=True, type=Path)
    publisher.add_argument("--scope", default=SCOPE)
    publisher.add_argument("--publisher", required=True)
    publisher.add_argument("--public-key", required=True, type=Path, help="file containing the 32-byte key in hex")
    publisher.add_argument("--kind", choices=("preopen", "intraday"), required=True, action="append")
    args = parser.parse_args(argv)

    try:
        if os.name != "nt":
            raise ProfileError("Use this entry point on Windows.")
        root = profile_path(args.profile)
        if args.operation == "register-publisher":
            with args.public_key.open(encoding="ascii") as handle:
                public_key = handle.read(128).strip()
                if handle.read(1):
                    raise ProfileError("Expected one hexadecimal Ed25519 public key.")
            register_publisher(root, {"scope_id": args.scope, "publisher_id": args.publisher,
                                      "public_key": public_key, "kinds": args.kind})
            return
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
