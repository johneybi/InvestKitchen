"""Private WSL pipe for desktop onboarding. The HTTP service has no setup route."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4

from protocol.v1.deployment import local_research_setup as setup
from protocol.v1.deployment.local_research import ServiceError, check_running_endpoint, ready, validate_port
from protocol.v1.security.local_research_sessions import OWNER_PERMISSIONS, read_grants


class WizardError(Exception):
    def __init__(self, code, field=None):
        self.code = code
        self.field = field


def reply(**result):
    print(json.dumps(result, ensure_ascii=False))
    return 0


def request():
    raw = sys.stdin.buffer.read(65537)
    if len(raw) > 65536:
        raise WizardError("invalid_request")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise WizardError("invalid_request")
    return data


def status(profile):
    if setup.pending(profile).exists() or setup.pending(profile).is_symlink():
        endpoint, _ = profile.settings() if profile.config.exists() else ({}, {})
        return {"pending": True, **endpoint}
    if not profile.config.exists():
        return {"configured": False, "port": 28090, "materials_required": False, "users": []}
    endpoint, grants = profile.settings()
    process = profile.running()
    if process is not None:
        check_running_endpoint(process, endpoint)
        if not ready(endpoint, legacy_running=True):
            raise WizardError("service_unhealthy")
    details = setup.readiness_details(profile, endpoint, grants, running=process is not None)
    return {
        **details, **endpoint, "configured": True,
        "users": [
            {"subject": grant.subject, "market_scope": grant.market_edition_scope_id,
             "research_scope": grant.research_thesis_scope_id,
             "password_registered": setup.has_password(profile.research, {grant.subject}),
             "accounts": [account.model_dump(mode="json") for account in grant.portfolio_account_scope],
             "update": "portfolio.update" in grant.permissions}
            for grant in grants.values()
        ],
    }


def selection_path(value):
    if not isinstance(value, str) or not value or len(value) > 4096 or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid path")
    unc = re.fullmatch(r"\\\\wsl(?:\.localhost|\$)\\Ubuntu(\\.*)", value, re.IGNORECASE)
    if unc:
        value = unc[1].replace("\\", "/")
    elif re.match(r"^[a-zA-Z]:[\\/]", value):
        value = subprocess.run(
            ["/usr/bin/wslpath", "-a", "-u", value], check=True, capture_output=True, text=True, timeout=5,
        ).stdout.rstrip("\r\n")
    if not value.startswith("/") or value.startswith("//") or ".." in Path(value).parts:
        raise ValueError("Use an absolute local path")
    return setup.selected_path(value)


def copy_source(profile, kind, value, work):
    relatives = (setup.CHECKPOINT, setup.JOURNAL) if kind == "portfolio" else (Path(f"{kind}.sqlite"),)
    if setup.conflicting_destination(profile, *relatives):
        raise WizardError("existing_data", kind)
    try:
        source = selection_path(value)
        if any(parent == profile.root for parent in (source, *source.parents)):
            raise ValueError("Select a separate backup")
        if kind == "portfolio":
            for relative in relatives:
                setup.copy_file(setup.source_file(source / relative), work / relative)
        else:
            setup.copy_database(source, work / relatives[0])
        return relatives
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, setup.SetupError):
        raise WizardError("invalid_backup", kind) from None


def inspect_source(profile, kind, value, work):
    if kind not in {"editions", "research", "portfolio"}:
        raise WizardError("invalid_request")
    copy_source(profile, kind, value, work)
    try:
        if kind == "portfolio":
            accounts = [
                {"portfolio_id": portfolio_id, "account_id": row["account_id"],
                 "label": row.get("display_name") or row["account_id"]}
                for portfolio_id, rows in setup.portfolio_projections(work) for row in rows
            ]
            if not accounts or len(accounts) > 500:
                raise ValueError("Unsupported account selection size")
            return {"accounts": accounts}
        scopes = setup.data_scopes(work / f"{kind}.sqlite", research=kind == "research")
        if not scopes or len(scopes) > 128:
            raise ValueError("Unsupported scope selection size")
        return {"scopes": sorted(scopes)}
    except (OSError, KeyError, ValueError, RuntimeError, sqlite3.Error, setup.SetupError):
        raise WizardError("invalid_backup", kind) from None


def check_new_port(port):
    try:
        validate_port(port)
    except ServiceError:
        raise WizardError("invalid_port", "port") from None
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            listener.bind(("127.0.0.1", port))
    except OSError:
        raise WizardError("port_conflict", "port") from None


def initial_config(profile, plan, identifier):
    subject, port = plan.get("subject"), plan.get("port")
    if (not isinstance(subject, str) or not 1 <= len(subject) <= 128
            or subject != subject.strip() or any(ord(char) < 32 for char in subject)):
        raise WizardError("invalid_subject", "subject")
    check_new_port(port)
    for folder in (profile.state, profile.config.parent):
        if any(path.is_symlink() or path.is_file() for path in folder.rglob("*")):
            raise WizardError("existing_data")
    return {"port": port, "profile_id": identifier, "materials_optional": True,
            "grants": [{"subject": subject, "permissions": list(OWNER_PERMISSIONS),
                        "market_edition_scope_id": plan.get("market_scope") or "local-market",
                        "research_thesis_scope_id": plan.get("research_scope") or "local-research"}]}


def prepare_plan(profile, plan, work):
    if set(plan) != {"subject", "port", "market_scope", "research_scope", "sources", "accounts", "update"}:
        raise WizardError("invalid_request")
    profile.require_stopped()
    sources, accounts, update = plan["sources"], plan["accounts"], plan["update"]
    if (not isinstance(sources, dict) or set(sources) - {"editions", "research", "portfolio"}
            or type(update) is not bool or not isinstance(accounts, list)
            or bool(accounts) != ("portfolio" in sources) or (update and not accounts)):
        raise WizardError("invalid_selection", "portfolio")
    before = profile.config.read_bytes() if profile.config.exists() else b""
    config = json.loads(before) if before else initial_config(profile, plan, None)
    if before:
        profile.settings()
    try:
        grants = read_grants(config["grants"])
        grant = grants.get(plan["subject"])
    except (ValueError, TypeError):
        raise WizardError("invalid_scope", "research") from None
    if (grant is None or plan["port"] != config["port"]
            or (before and (plan["market_scope"], plan["research_scope"])
                != (grant.market_edition_scope_id, grant.research_thesis_scope_id))):
        raise WizardError("profile_changed")
    if before and not config.get("materials_optional", False):
        saved_editions = setup.data_scopes(profile.editions, research=False)
        if "editions" not in sources and grant.market_edition_scope_id not in saved_editions:
            raise WizardError("required_backup", "editions")
        if "portfolio" not in sources and not grant.portfolio_account_scope:
            raise WizardError("required_backup", "portfolio")

    token = hashlib.sha256(before)
    token.update(setup.config_bytes(plan))
    for kind in sorted(sources):
        for relative in copy_source(profile, kind, sources[kind], work):
            with (work / relative).open("rb") as handle:
                token.update(hashlib.file_digest(handle, "sha256").digest())
        try:
            if kind == "portfolio":
                setup.with_portfolio_grant(config, {
                    "backup": str(selection_path(sources[kind])), "subject": plan["subject"],
                    "accounts": accounts, "update": update,
                })
                verified = read_grants(config["grants"])
                setup.check_portfolio(work, setup.account_pairs(verified))
            else:
                scope = grant.research_thesis_scope_id if kind == "research" else grant.market_edition_scope_id
                setup.admit_database(work / f"{kind}.sqlite", {scope}, research=kind == "research")
        except (OSError, KeyError, ValueError, TypeError, RuntimeError, sqlite3.Error, setup.SetupError):
            raise WizardError("invalid_selection", kind) from None
    return before, config, token.hexdigest()


@contextmanager
def temporary_copy(parent=None):
    work = Path(mkdtemp(prefix=".desktop-selection-", dir=parent))
    try:
        yield work
    finally:
        if work.exists():
            shutil.rmtree(work)


def handle(profile, action, data):
    if action == "status":
        return reply(**status(profile))
    if action == "resume":
        profile.require_stopped()
        if not setup.pending(profile).exists():
            return reply(**status(profile))
        setup.finish_attachment(profile, setup.pending(profile), quiet=True)
        return reply(**status(profile))
    if setup.pending(profile).exists() or setup.pending(profile).is_symlink():
        raise WizardError("resume_required")
    if action == "inspect":
        with temporary_copy() as work:
            return reply(**inspect_source(profile, data.get("kind"), data.get("path"), work))
    if action == "password":
        profile.require_stopped()
        _, grants = profile.settings()
        subject, password = data.get("subject"), data.get("password")
        if not isinstance(subject, str) or subject not in grants:
            raise WizardError("invalid_subject", "subject")
        if setup.has_password(profile.research, {subject}):
            return reply(**status(profile))
        if (not isinstance(password, str) or not 16 <= len(password) <= 512 or not password.strip()
                or password != data.get("confirmation") or any(c in password for c in "\r\n\0")):
            raise WizardError("invalid_password", "password")
        profile.register_password(subject, password, grants)
        return reply(**status(profile))

    plan = data.get("plan")
    if not isinstance(plan, dict):
        raise WizardError("invalid_request")
    with temporary_copy(profile.root if action == "apply" else None) as work:
        before, config, token = prepare_plan(profile, plan, work)
        if action == "preview":
            return reply(token=token, market_scope=config["grants"][0]["market_edition_scope_id"] if not before else plan["market_scope"],
                         research_scope=config["grants"][0]["research_thesis_scope_id"] if not before else plan["research_scope"])
        if token != data.get("token"):
            raise WizardError("review_changed")
        if not config.get("profile_id"):
            config["profile_id"] = uuid4().hex
        setup.stage_attachment(profile, work, before, setup.config_bytes(config))
        setup.finish_attachment(profile, setup.pending(profile), quiet=True)
        return reply(**status(profile))


def run(profile, action):
    try:
        data = request()
        if not profile.root.exists() and action in {"status", "inspect"}:
            return handle(profile, action, data)
        profile.prepare(initialize=action in {"preview", "apply"})
        with (profile.control / "control.lock").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise WizardError("busy") from None
            if action in {"preview", "apply", "password", "resume"} and profile.running() is not None:
                raise WizardError("service_running")
            return handle(profile, action, data)
    except WizardError as exc:
        return reply(error=exc.code, field=exc.field)
    except (ServiceError, setup.SetupError, OSError, TypeError, ValueError, KeyError, RuntimeError, sqlite3.Error):
        # No raw diagnostics or input text cross the setup IPC boundary.
        return reply(error="profile_error")
