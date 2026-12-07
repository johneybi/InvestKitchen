"""Inspect and admit explicitly selected backups to a stopped local profile."""
from contextlib import closing
from getpass import GetPassWarning, getpass
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import mkdtemp
import warnings

from protocol.v1.security.local_research_sessions import read_grants


CHECKPOINT = Path("portfolio-checkpoints/checkpoints.jsonl")
JOURNAL = Path("portfolio-journal/write-journal.jsonl")
DATA_FILES = (Path("editions.sqlite"), Path("research.sqlite"), CHECKPOINT, JOURNAL)


class SetupError(Exception):
    pass


def local_input(prompt):
    if not sys.stdin.isatty():
        raise SetupError("Enter this value in an interactive WSL terminal.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", GetPassWarning)
        try:
            return getpass(prompt)
        except GetPassWarning:
            raise SetupError("A terminal with hidden input is required.") from None


def result(state, code, **details):
    print(json.dumps({"state": state, **details}))
    return code


def unconfigured():
    return result("user_input_required", 3, service="stopped", profile="unconfigured",
                  login="unregistered", editions="unregistered", research="unregistered", portfolio="unregistered")


def pending(profile):
    return profile.root / ".attachment-pending"


def require_complete(profile):
    path = pending(profile)
    if path.exists() or path.is_symlink():
        raise SetupError("An attachment is incomplete. Run attach --resume before starting or editing the profile.")


def readonly(path):
    return closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True))


def has_password(path, grants):
    if not path.is_file():
        return False
    with readonly(path) as db:
        if "local_research_credentials" not in table_names(db):
            return False
        return any(subject in grants for subject, in db.execute("SELECT subject FROM local_research_credentials"))


def table_names(db):
    return {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def data_scopes(path, *, research):
    if not path.is_file():
        return set()
    with readonly(path) as db:
        if not research:
            return {scope for scope, in db.execute("SELECT DISTINCT scope_id FROM editions")}
        scopes = {scope for scope, in db.execute("SELECT DISTINCT scope FROM thesis_editions")}
        if "method_editions" in table_names(db):
            scopes.update(scope for scope, in db.execute("SELECT DISTINCT scope FROM method_editions"))
        return scopes


def readiness_details(profile, endpoint, grants, *, running):
    require_complete(profile)
    registered = has_password(profile.research, grants)
    market_scopes = {row.market_edition_scope_id for row in grants.values()} - {None}
    research_scopes = {row.research_thesis_scope_id for row in grants.values()} - {None}
    editions = bool(data_scopes(profile.editions, research=False) & market_scopes)
    research = bool(data_scopes(profile.research, research=True) & research_scopes)
    pairs = account_pairs(grants)
    portfolio = bool(pairs) and (profile.state / CHECKPOINT).is_file()
    if portfolio:
        check_portfolio(profile.state, pairs)
    return dict(service="running" if running else "stopped", profile="configured", port=endpoint["port"],
                login="registered" if registered else "unregistered",
                editions="registered" if editions else "unregistered",
                research="registered" if research else "unregistered",
                portfolio="registered" if portfolio else "unregistered",
                materials_required=not profile.materials_optional())


def missing_materials(details):
    return details["materials_required"] and any(
        details[key] != "registered" for key in ("editions", "portfolio"))


def readiness(profile, endpoint, grants, *, running):
    details = readiness_details(profile, endpoint, grants, running=running)
    if details["login"] != "registered":
        return result("user_input_required", 3, **details)
    if not running:
        return result("stopped", 1, **details)
    if missing_materials(details):
        return result("user_input_required", 3, **details)
    return result("ready", 0, **details)


def private_directory(path):
    if (path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid()
            or path.stat().st_mode & 0o077):
        raise SetupError("Use real private directories owned by this WSL user.")


def source_file(path):
    if path.is_symlink() or not path.is_file() or path.resolve() != path:
        raise SetupError("Each selected backup file must be a regular file without symlinks.")
    return path


def copy_file(source, destination):
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with source.open("rb") as original, destination.open("xb") as copied:
        shutil.copyfileobj(original, copied)
        copied.flush()
        os.fsync(copied.fileno())


def write_file(path, value):
    with path.open("xb") as handle:
        handle.write(value)
        handle.flush()
        os.fsync(handle.fileno())


def sync_dir(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def copy_tree(source, destination):
    private_directory(source)
    destination.mkdir(mode=0o700)
    for entry in source.iterdir():
        if entry.is_dir() and not entry.is_symlink():
            copy_tree(entry, destination / entry.name)
        else:
            copy_file(source_file(entry), destination / entry.name)
    sync_dir(destination)


def backup(profile):
    parent = profile.root / "backups"
    parent.mkdir(mode=0o700, exist_ok=True)
    private_directory(parent)
    staging = Path(mkdtemp(prefix=".backup-", dir=parent))
    try:
        copy_tree(profile.config.parent, staging / "config")
        copy_tree(profile.state, staging / "state")
        sync_dir(staging)
        complete = staging.with_name(staging.name[1:])
        staging.rename(complete)
        sync_dir(parent)
        return complete.name
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def selected_path(value):
    path = Path(value).expanduser().absolute()
    if path.resolve() != path or any((parent / ".git").exists() for parent in (path, *path.parents)):
        raise SetupError("Select an approved backup outside Git using a path without symlinks.")
    return path


def copy_database(source, destination):
    source_file(source)
    if any(source.with_name(source.name + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise SetupError("Select a standalone SQLite backup without sidecar files.")
    copy_file(source, destination)
    with closing(sqlite3.connect(destination)) as db, db:
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise SetupError("The selected SQLite backup failed its integrity check.")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise SetupError("The selected SQLite backup has inconsistent references.")


def admit_database(destination, scopes, *, research):
    present = data_scopes(destination, research=research)
    if not present or not present <= scopes:
        raise SetupError("Approved data must match the scope IDs already configured for this profile.")
    if research:
        with closing(sqlite3.connect(destination)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            if "local_research_credentials" in table_names(db):
                db.execute("DELETE FROM local_research_credentials")
            db.execute("DELETE FROM thesis_sessions")
            db.commit()
            db.execute("VACUUM")


def checked_database(source, destination, scopes, *, research):
    copy_database(source, destination)
    admit_database(destination, scopes, research=research)


def account_pairs(grants):
    return {(scope.portfolio_id, scope.account_id)
            for grant in grants.values() for scope in grant.portfolio_account_scope}


def portfolio_projections(state, portfolio_ids=None):
    from protocol.v1.runtime.native_write_store import NativeWriteStore
    from protocol.v1.runtime.portfolio_checkpoint import (
        PortfolioCheckpointStore, project_from_latest_checkpoint, validate_checkpoint_journal_rows,
    )

    checkpoints = PortfolioCheckpointStore((state / CHECKPOINT).parent)
    writes = NativeWriteStore((state / JOURNAL).parent)
    for relative, store in ((CHECKPOINT, checkpoints), (JOURNAL, writes)):
        directory = (state / relative).parent
        directory.mkdir(mode=0o700, exist_ok=True)
        private_directory(directory)
        for path in (state / relative, store.lock_path):
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise SetupError("Portfolio journals and locks must be regular files.")
    rows = checkpoints.read_all()
    validate_checkpoint_journal_rows(rows, writes.read_journal())
    if portfolio_ids is None:
        portfolio_ids = {row["portfolio_id"] for row in rows}
    for portfolio_id in sorted(portfolio_ids):
        projection = project_from_latest_checkpoint(checkpoints, writes, portfolio_id=portfolio_id)
        yield portfolio_id, projection["materialization"]["portfolio"]["accounts"]


def check_portfolio(state, pairs):
    for portfolio_id, rows in portfolio_projections(state, {target for target, _ in pairs}):
        accounts = {row["account_id"] for row in rows}
        if any(account_id not in accounts for target, account_id in pairs if target == portfolio_id):
            raise SetupError("A selected account is missing from the approved Portfolio backup.")


def with_portfolio_grant(config, choice):
    if (not isinstance(choice, dict) or set(choice) != {"backup", "subject", "accounts", "update"}
            or type(choice["update"]) is not bool):
        raise SetupError("Portfolio attachment requires an explicit backup, user, account pairs and update choice.")
    row = next((row for row in config["grants"] if row["subject"] == choice["subject"]), None)
    if row is None:
        raise SetupError("Select an existing local user.")
    permissions = ["portfolio.read", *(["portfolio.update"] if choice["update"] else [])]
    existing = {item for item in row["permissions"] if item in {"portfolio.read", "portfolio.update"}}
    if existing:
        if row["portfolio_account_scope"] != choice["accounts"] or existing != set(permissions):
            raise SetupError("Existing Portfolio permissions were preserved. Select the already authorized grant.")
    else:
        row["permissions"].extend(permissions)
        row["portfolio_account_scope"] = choice["accounts"]
    return selected_path(choice["backup"])


def finish_attachment(profile, stage, *, quiet=False):
    private_directory(stage)
    before = source_file(stage / "before.json").read_bytes()
    after = source_file(stage / "after.json")
    current = profile.config.read_bytes() if profile.config.exists() else b""
    if current not in (before, after.read_bytes()):
        raise SetupError("Profile grants changed during attachment. Restore the prior config before resuming.")
    files = []
    for relative in DATA_FILES:
        source = stage / relative
        if not source.exists() and not source.is_symlink():
            continue
        destination = profile.state / relative
        destination.parent.mkdir(mode=0o700, exist_ok=True)
        private_directory(destination.parent)
        source_file(source)
        if destination.is_symlink() or (destination.exists() and not destination.samefile(source)):
            raise SetupError("An existing destination was preserved. Attachments never overwrite data.")
        files.append((source, destination))
    for source, destination in files:
        if not destination.exists():
            os.link(source, destination)
        sync_dir(destination.parent)
    sync_dir(profile.state)
    if current != after.read_bytes():
        # Keep the staged config for retry until both data and config have been published.
        replacement = profile.config.with_name(".attachment-config")
        replacement.unlink(missing_ok=True)
        os.link(after, replacement)
        replacement.replace(profile.config)
        sync_dir(profile.config.parent)
    done = Path(mkdtemp(prefix=".attachment-done-", dir=profile.root))
    stage.rename(done)
    sync_dir(profile.root)
    shutil.rmtree(done)
    if not quiet:
        print("Selected approved backups attached.")


def attach(profile, args):
    stage = pending(profile)
    if args.resume:
        if not stage.exists():
            raise SetupError("There is no pending attachment to resume.")
        finish_attachment(profile, stage)
        return
    require_complete(profile)
    _, grants = profile.settings()
    selection = sys.stdin.read(32769) if args.stdin else local_input("Approved backup selection (JSON): ")
    if len(selection) > 32768:
        raise SetupError("Backup selection is too large.")
    data = json.loads(selection)
    if not isinstance(data, dict) or not data or set(data) - {"editions", "research", "portfolio"}:
        raise SetupError("Select editions, research or Portfolio backups explicitly.")
    working = Path(mkdtemp(prefix=".attachment-", dir=profile.root))
    try:
        original = profile.config.read_bytes()
        config = json.loads(original)
        if "portfolio" in data:
            root = with_portfolio_grant(config, data["portfolio"])
            grants = read_grants(config["grants"])
            for relative in (CHECKPOINT, JOURNAL):
                copy_file(source_file(root / relative), working / relative)
            check_portfolio(working, account_pairs(grants))
        for kind, path, attr in (("editions", profile.editions, "market_edition_scope_id"),
                                 ("research", profile.research, "research_thesis_scope_id")):
            if kind in data:
                scopes = {getattr(grant, attr) for grant in grants.values()} - {None}
                checked_database(selected_path(data[kind]), working / path.name, scopes, research=kind == "research")
        after = config_bytes(config) if "portfolio" in data else original
        print(f"Pre-change backup: {stage_attachment(profile, working, original, after)}")
    finally:
        if working.exists():
            shutil.rmtree(working)
    finish_attachment(profile, stage)


def config_bytes(config):
    return json.dumps(config, ensure_ascii=False, indent=2).encode() + b"\n"


def conflicting_destination(profile, *paths):
    return any((profile.state / path).exists() or (profile.state / path).is_symlink() for path in paths)


def stage_attachment(profile, working, before, after):
    changes = [path for path in DATA_FILES if (working / path).is_file()]
    if conflicting_destination(profile, *changes):
        raise SetupError("An existing destination was preserved. Attachments never overwrite data.")
    write_file(working / "before.json", before)
    write_file(working / "after.json", after)
    for directory in working.iterdir():
        if directory.is_dir():
            sync_dir(directory)
    sync_dir(working)
    backup_name = backup(profile)
    working.rename(pending(profile))
    sync_dir(profile.root)
    return backup_name
