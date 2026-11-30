"""Private Secure MCP Tunnel draft tools and the NAS operator approval command."""
from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sqlite3
import sys
import uuid
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from protocol.v1.adapters.common import canonical_json, digest, timepoint
from protocol.v1.runtime.strategy_draft import ACTION, ID_PATTERN, SCOPE_FIELDS, StrategyDraftRejected, StrategyDraftService, StrategyDraftStore
from protocol.v1.security.trusted_approval import ApprovalRejected, ApprovalStoreCorrupt, TrustedApprovalStore
from protocol.v1.transport.strategy_draft_tools import APPLY_DRAFT, DRAFT_TOOLS, PREVIEW_DRAFT, READ_DRAFT


_CLIENT_ID = "client:chatgpt-secure-tunnel"
_CREDENTIAL_BINDING = "credential:investkitchen-private-tunnel"
_PREVIEW_ID = re.compile(DRAFT_TOOLS[APPLY_DRAFT]["inputSchema"]["properties"]["preview_id"]["pattern"])
_TICKET = re.compile(r"[A-Za-z0-9_-]{43}")
_VALIDATORS = {name: Draft202012Validator(tool["inputSchema"]) for name, tool in DRAFT_TOOLS.items()}


def _account_scope(value):
    if not isinstance(value, list) or len(value) > 100:
        raise ValueError("Invalid draft account scope")
    scopes = set()
    for row in value:
        if (not isinstance(row, dict) or set(row) != set(SCOPE_FIELDS)
                or any(not isinstance(part, str) or len(part) > 160 or not re.fullmatch(ID_PATTERN, part)
                       for part in row.values())):
            raise ValueError("Invalid draft account scope")
        scopes.add(tuple(row[field] for field in SCOPE_FIELDS))
    if len(scopes) != len(value):
        raise ValueError("Duplicate draft account scope")
    return scopes


class TunnelDrafts:
    """A server-owned grant and bounded pending reviews shared with the operator."""

    def __init__(self, config_path: Path, state_root: Path | None = None, *, review_root: Path | None = None,
                 portfolio_ids: list[str] | None = None):
        config = json.loads(config_path.read_text(encoding="utf-8"))
        if (not isinstance(config, dict)
                or set(config) != {"subject_user_id", "read_account_scope", "save_account_scope", "approval_origin", "browser_username"}
                or not isinstance(config["subject_user_id"], str) or not 1 <= len(config["subject_user_id"]) <= 256
                or config["subject_user_id"] != config["subject_user_id"].strip()):
            raise ValueError("Invalid strategy draft tunnel configuration")
        self.owner = config["subject_user_id"]
        self.read_scope = _account_scope(config["read_account_scope"])
        self.save_scope = _account_scope(config["save_account_scope"])
        if (not self.read_scope or not self.save_scope.issubset(self.read_scope)
                or (portfolio_ids is not None and any(portfolio not in portfolio_ids for portfolio, _ in self.read_scope))):
            raise ValueError("Strategy draft tunnel scope exceeds configured read authority")
        origin, username = config["approval_origin"], config["browser_username"]
        if not isinstance(origin, str) or not isinstance(username, str):
            raise ValueError("Invalid browser approval configuration")
        url = urlsplit(origin)
        if (url.scheme != "https" or not url.hostname or url.username or url.password
                or origin != "https://" + url.netloc or not 1 <= len(username) <= 256 or username != username.strip()):
            raise ValueError("Browser approval requires an HTTPS origin and an explicit operator identity")
        _ = url.port
        self.approval_origin, self.browser_username = origin, username
        self.identity = (self.owner, _CLIENT_ID)
        self.authority = digest([*self.identity, _CREDENTIAL_BINDING, sorted(self.read_scope), sorted(self.save_scope),
                                 self.approval_origin, self.browser_username])
        if (state_root is None) == (review_root is None):
            raise ValueError("Configure either the tunnel state or its browser review directory")
        self.store = None
        if state_root is not None:
            state_root = state_root.resolve()
            draft_root = state_root / "strategy-drafts"
            if draft_root.is_symlink():
                raise ValueError("Strategy drafts require a separate private directory")
            self.store = StrategyDraftStore(draft_root)
            review_root = state_root / "strategy-draft-reviews"
        if (review_root.is_symlink() or (review_root / "trusted-approvals").is_symlink()
                or (review_root.exists() and not review_root.is_dir())):
            raise ValueError("Strategy draft stores require separate private directories")
        self.review_root = review_root.resolve()
        self.approvals = TrustedApprovalStore(self.review_root / "trusted-approvals")
        self.pending = self.review_root / "pending.sqlite3"

    def _service(self, *, method="authenticated_browser_review"):
        # Renew server-side authorization for each request. The preview itself has its own five-minute deadline.
        expires = timepoint((datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat())
        principal = {"subject_user_id": self.owner, "client_id": _CLIENT_ID,
                     "credential_binding_id": _CREDENTIAL_BINDING, "expires_at": expires}
        grant = {**principal, "grant_id": "strategy-draft-tunnel:" + self.authority,
                 "permissions": [ACTION, "operation.approve"] if self.save_scope else [],
                 "portfolio_scope": sorted({portfolio for portfolio, _ in self.save_scope}),
                 "strategy_draft_account_scope": [dict(zip(SCOPE_FIELDS, pair, strict=True)) for pair in sorted(self.save_scope)]}
        return StrategyDraftService(self.store, self.approvals, principal, grant, approval_method=method)

    @contextmanager
    def _reviews(self, *, create=False, writable=True):
        if create:
            self.review_root.mkdir(parents=True, mode=0o700, exist_ok=True)
            os.close(os.open(self.pending, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600))
        if self.pending.is_symlink() or not self.pending.is_file():
            raise StrategyDraftRejected("strategy_draft_preview_not_found_or_expired")
        mode = "rw" if writable else "ro"
        with closing(sqlite3.connect(f"{self.pending.as_uri()}?mode={mode}", uri=True)) as db, db:
            db.execute("BEGIN IMMEDIATE" if writable else "BEGIN")
            if create:
                db.execute("""CREATE TABLE IF NOT EXISTS reviews (
                    preview_id TEXT PRIMARY KEY, ticket TEXT NOT NULL UNIQUE, authority TEXT NOT NULL, expires REAL NOT NULL,
                    preview_json TEXT NOT NULL, receipt_json TEXT
                )""")
            yield db

    def _review(self, db, preview_id):
        row = db.execute("SELECT preview_json, receipt_json FROM reviews WHERE preview_id = ? AND authority = ? AND expires > ?",
                         (preview_id, self.authority, datetime.now(timezone.utc).timestamp())).fetchone()
        if row is None:
            raise StrategyDraftRejected("strategy_draft_preview_not_found_or_expired")
        preview_json, receipt_json = row
        return json.loads(preview_json), json.loads(receipt_json) if receipt_json else None

    def tool_names(self):
        if self.store is None:
            return set()
        return {READ_DRAFT, PREVIEW_DRAFT, APPLY_DRAFT} if self.save_scope else {READ_DRAFT}

    def _preview(self, update):
        preview = self._service().preview(update)
        if preview["status"] != "review_required":
            return preview
        ticket = secrets.token_urlsafe(32)
        with self._reviews(create=True) as db:
            db.execute("DELETE FROM reviews WHERE expires <= ?", (datetime.now(timezone.utc).timestamp(),))
            if db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] >= 100:
                raise StrategyDraftRejected("strategy_draft_pending_limit")
            db.execute("INSERT INTO reviews VALUES (?, ?, ?, ?, ?, NULL)", (
                preview["preview_id"], ticket, self.authority, datetime.fromisoformat(preview["expires_at"]["value"]).timestamp(),
                canonical_json(preview),
            ))
        return {**preview, "approval_state": "awaiting_authenticated_browser_approval",
                "approval_requirement": {"method": "separate_authenticated_browser_review",
                                         "approval_url_required": True, "model_may_approve": False},
                "approval_url": self.approval_origin + "/approve/" + ticket}

    def _apply(self, preview_id, confirmation):
        with self._reviews() as db:
            preview, receipt = self._review(db, preview_id)
            if receipt is None:
                raise StrategyDraftRejected("strategy_draft_browser_approval_required")
            if not secrets.compare_digest(confirmation, preview["confirmation"]):
                raise StrategyDraftRejected("strategy_draft_confirmation_mismatch")
            # Accept only the two independently authenticated issuer paths for this tunnel grant.
            method = "local_tty" if receipt.get("approval_method") == "local_tty" else "authenticated_browser_review"
            result = self._service(method=method).apply(preview, receipt)
            db.execute("DELETE FROM reviews WHERE preview_id = ?", (preview_id,))
        return result

    def call_tool(self, name, arguments):
        try:
            if name not in self.tool_names() or not _VALIDATORS[name].is_valid(arguments):
                raise StrategyDraftRejected("strategy_draft_arguments_invalid")
            if name == READ_DRAFT:
                pair = tuple(arguments[field] for field in SCOPE_FIELDS)
                if pair not in self.read_scope:
                    raise StrategyDraftRejected("strategy_draft_scope_denied")
                return self.store.read(self.owner, **arguments)
            if name == PREVIEW_DRAFT:
                return self._preview(arguments["update"])
            return self._apply(**arguments)
        except (StrategyDraftRejected, ApprovalRejected) as exc:
            return {"status": "blocked", "error_code": exc.code}
        except (OSError, ValueError, ApprovalStoreCorrupt, sqlite3.Error):
            return {"status": "unavailable", "error_code": "strategy_draft_store_unavailable"}

    def browser_review(self, ticket):
        if not _TICKET.fullmatch(ticket) or not self.pending.is_file():
            return None
        with self._reviews(writable=False) as db:
            row = db.execute("SELECT preview_json, expires, receipt_json FROM reviews WHERE ticket = ? AND authority = ? AND expires > ?",
                             (ticket, self.authority, datetime.now(timezone.utc).timestamp())).fetchone()
        if row is None:
            return None
        preview_json, expires, receipt = row
        return json.loads(preview_json), expires, "approved" if receipt else "awaiting_approval"

    def browser_decide(self, ticket, preview, *, username, decision, interaction_ref):
        if username != self.browser_username or decision not in {"approve", "reject"}:
            raise StrategyDraftRejected("strategy_draft_scope_denied")
        with self._reviews() as db:
            preview_id = preview["preview_id"]
            current, receipt = self._review(db, preview_id)
            exact_ticket = db.execute("SELECT ticket FROM reviews WHERE preview_id = ?", (preview_id,)).fetchone()[0]
            if current != preview or receipt is not None or exact_ticket != ticket:
                raise StrategyDraftRejected("strategy_draft_review_changed")
            if decision == "approve":
                receipt = self._service().approve(current, interaction_ref=interaction_ref)
                db.execute("UPDATE reviews SET receipt_json = ? WHERE preview_id = ?", (canonical_json(receipt), preview_id))
            else:
                db.execute("DELETE FROM reviews WHERE preview_id = ?", (preview_id,))

    def approve_in_tty(self, preview_id):
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise StrategyDraftRejected("strategy_draft_approval_requires_tty")
        if not self.save_scope or not _PREVIEW_ID.fullmatch(preview_id):
            raise StrategyDraftRejected("strategy_draft_preview_not_found_or_expired")
        with self._reviews(writable=False) as db:
            preview, receipt = self._review(db, preview_id)
            if receipt is not None:
                raise StrategyDraftRejected("strategy_draft_already_approved")
        print(json.dumps(preview, ensure_ascii=False, indent=2))
        if input("Type the exact confirmation to approve this draft: ").strip() != preview["confirmation"]:
            raise StrategyDraftRejected("strategy_draft_approval_cancelled")
        with self._reviews() as db:
            current, receipt = self._review(db, preview_id)
            if current != preview or receipt is not None:
                raise StrategyDraftRejected("strategy_draft_review_changed")
            receipt = self._service(method="local_tty").approve(current, interaction_ref=f"local-tty:{uuid.uuid4().hex}")
            db.execute("UPDATE reviews SET receipt_json = ? WHERE preview_id = ?", (canonical_json(receipt), preview_id))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["approve", "check-config"])
    parser.add_argument("preview_id", nargs="?")
    parser.add_argument("--config", type=Path, default=os.environ.get("INVESTKITCHEN_STRATEGY_DRAFT_CONFIG_FILE"))
    parser.add_argument("--state-root", type=Path, default=os.environ.get("TRADEMIND_STATE_ROOT"))
    args = parser.parse_args()
    if args.config is None or args.state_root is None:
        parser.error("the operator configuration and state root are required")
    if (args.command == "approve") != bool(args.preview_id):
        parser.error("approve requires a preview ID")
    try:
        drafts = TunnelDrafts(args.config, args.state_root)
        if args.command == "check-config":
            print("InvestKitchen strategy draft tunnel configuration: PASS")
            return 0
        drafts.approve_in_tty(args.preview_id)
    except (StrategyDraftRejected, ApprovalRejected) as exc:
        print(exc.code, file=sys.stderr)
        return 2
    except (EOFError, KeyboardInterrupt, OSError, ValueError, ApprovalStoreCorrupt, sqlite3.Error):
        print("Strategy draft approval unavailable", file=sys.stderr)
        return 2
    print("Strategy draft approved. Return to ChatGPT and apply the same preview.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
