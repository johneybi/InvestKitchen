"""Account-scoped private strategy drafts with immutable saved versions."""
from __future__ import annotations

import copy
import json
import os
import sqlite3
import uuid
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator

from protocol.v1.adapters.common import canonical_json, digest, public_reference, timepoint

if TYPE_CHECKING:
    from protocol.v1.security.trusted_approval import TrustedApprovalStore


ACTION = "strategy_draft.save"
READ_PERMISSION = "strategy_draft.read"
SCOPE_FIELDS = ("portfolio_id", "account_id")
TARGET_FIELDS = (*SCOPE_FIELDS, "topic_id")
ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_STORE_VERSION = 1
_ID = {"type": "string", "pattern": ID_PATTERN, "maxLength": 160}
_TEXT = {"type": "string", "pattern": r"\S", "maxLength": 1200}
_NOTES = {"type": "array", "items": _TEXT, "maxItems": 12}
_VERSION = {"type": "integer", "minimum": 0, "maximum": 2**31 - 1}
_NOTE_FIELDS = ("discussed", "open_hypotheses", "invalidation_conditions", "waiting_conditions", "next_questions")


def _object(properties, required):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


_SCOPE = dict.fromkeys(SCOPE_FIELDS, _ID)
_DRAFT = {
    "title": {**_TEXT, "maxLength": 160},
    "discussed": _NOTES,
    "open_hypotheses": _NOTES,
    "evidence_refs": {"type": "array", "maxItems": 24, "uniqueItems": True, "items": _object({
        "kind": {"enum": ["market_edition", "knowledge"]}, "ref": _ID,
    }, ("kind", "ref"))},
    "invalidation_conditions": _NOTES,
    "waiting_conditions": _NOTES,
    "next_questions": {**_NOTES, "minItems": 1},
}
_UPDATE = {**_SCOPE, "topic_id": _ID, "request_id": _ID, "base_version": {**_VERSION, "maximum": _VERSION["maximum"] - 1},
           "draft": _object(_DRAFT, _DRAFT)}
UPDATE_SCHEMA = _object(_UPDATE, _UPDATE)
READ_SCHEMA = {
    **_object({**_SCOPE, "topic_id": _ID, "version": {**_VERSION, "minimum": 1}, "request_id": _ID}, SCOPE_FIELDS),
    "dependentRequired": {"version": ["topic_id"], "request_id": ["topic_id"]},
    "not": {"required": ["version", "request_id"]},
}


class StrategyDraftRejected(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _parse_time(point):
    try:
        value = datetime.fromisoformat(point["value"].replace("Z", "+00:00"))
        if value.tzinfo is not None:
            return value
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    raise StrategyDraftRejected("strategy_draft_time_invalid")


def _target(update):
    return {field: update[field] for field in TARGET_FIELDS}


def _validate_update(update):
    if not Draft202012Validator(UPDATE_SCHEMA).is_valid(update) or type(update["base_version"]) is not int:
        raise StrategyDraftRejected("strategy_draft_update_invalid")
    try:
        if len(canonical_json(update).encode()) > 48000:
            raise StrategyDraftRejected("strategy_draft_update_too_large")
    except UnicodeError:
        raise StrategyDraftRejected("strategy_draft_update_invalid") from None
    notes = update["draft"]
    texts = [notes["title"], *(note for field in _NOTE_FIELDS for note in notes[field])]
    refs = [row["ref"] for row in notes["evidence_refs"]]
    if any(public_reference(value) != value for value in [*texts, *refs]):
        raise StrategyDraftRejected("strategy_draft_requires_public_references")


class StrategyDraftStore:
    """SQLite serializes version checks with INSERT and retains exact request identity."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        if self.root.exists() and not self.root.is_dir():
            raise StrategyDraftRejected("strategy_draft_store_invalid")
        self.path = self.root / "strategy-drafts.sqlite3"

    def _read_connection(self) -> sqlite3.Connection | None:
        if self.path.is_symlink():
            raise StrategyDraftRejected("strategy_draft_store_invalid")
        if not self.path.exists():
            return None
        db = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        try:
            # A first save can create the file before the schema transaction commits.
            db.execute("BEGIN")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == _STORE_VERSION:
                return db
            if version != 0 or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise StrategyDraftRejected("strategy_draft_store_invalid")
        except BaseException:
            db.close()
            raise
        db.close()
        return None

    @staticmethod
    def _request(db, scope, request_id):
        return db.execute(
            "SELECT version, update_json, saved_at FROM drafts "
            "WHERE owner = ? AND portfolio_id = ? AND account_id = ? AND request_id = ?",
            (*scope, request_id),
        ).fetchone()

    @staticmethod
    def _topic(db, scope, topic_id, version=None):
        query = ("SELECT version, update_json, saved_at FROM drafts "
                 "WHERE owner = ? AND portfolio_id = ? AND account_id = ? AND topic_id = ?")
        if version is not None:
            return db.execute(query + " AND version = ?", (*scope, topic_id, version)).fetchone()
        return db.execute(query + " ORDER BY version DESC LIMIT 1", (*scope, topic_id)).fetchone()

    @staticmethod
    def _saved(row):
        version, update_json, saved_at = row
        return {**json.loads(update_json), "version": version, "saved_at": timepoint(saved_at),
                "authority": "private_strategy_draft", "order_authorized": False, "automatic_execution": False}

    def read(self, owner: str, portfolio_id: str, account_id: str, topic_id: str | None = None,
             version: int | None = None, request_id: str | None = None) -> dict[str, Any]:
        scope = (owner, portfolio_id, account_id)
        unavailable = {"status": "not_found", "portfolio_id": portfolio_id, "account_id": account_id}
        db = self._read_connection()
        if db is None:
            return unavailable
        with closing(db):
            if request_id is not None:
                row = self._request(db, scope, request_id)
                if row is None or self._saved(row)["topic_id"] != topic_id:
                    return unavailable
            elif topic_id is not None:
                row = self._topic(db, scope, topic_id, version)
            else:
                rows = db.execute(
                    "SELECT version, update_json, saved_at FROM drafts WHERE rowid IN ("
                    "SELECT MAX(rowid) FROM drafts WHERE owner = ? AND portfolio_id = ? AND account_id = ? "
                    "GROUP BY topic_id) ORDER BY topic_id LIMIT 51", scope,
                ).fetchall()
                if len(rows) > 1:
                    topics = [{"topic_id": saved["topic_id"], "title": saved["draft"]["title"]}
                              for saved in map(self._saved, rows[:50])]
                    return {"status": "choose_topic", "portfolio_id": portfolio_id, "account_id": account_id,
                            "topics": topics, "truncated": len(rows) > 50}
                row = rows[0] if rows else None
        return {"status": "saved", "saved": self._saved(row)} if row else unavailable

    def _check_update(self, db, owner, update):
        scope = (owner, update["portfolio_id"], update["account_id"])
        prior = self._request(db, scope, update["request_id"])
        if prior is not None:
            if prior[1] != canonical_json(update):
                raise StrategyDraftRejected("strategy_draft_request_id_conflict")
            return prior
        latest = self._topic(db, scope, update["topic_id"])
        if update["base_version"] != (latest[0] if latest else 0):
            raise StrategyDraftRejected("strategy_draft_version_conflict")
        return None

    def check_update(self, owner, update):
        db = self._read_connection()
        if db is None:
            if update["base_version"] != 0:
                raise StrategyDraftRejected("strategy_draft_version_conflict")
            return None
        with closing(db):
            prior = self._check_update(db, owner, update)
        return self._saved(prior) if prior else None

    def _save(self, owner, update, *, expires):
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        os.close(os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600))
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = datetime.now(timezone.utc)
            if expires <= now:
                raise StrategyDraftRejected("strategy_draft_approval_expired")
            store_version = db.execute("PRAGMA user_version").fetchone()[0]
            if store_version == 0 and db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone() is None:
                db.execute("""CREATE TABLE drafts (
                    owner TEXT NOT NULL, portfolio_id TEXT NOT NULL, account_id TEXT NOT NULL,
                    topic_id TEXT NOT NULL, version INTEGER NOT NULL, request_id TEXT NOT NULL,
                    update_json TEXT NOT NULL, saved_at TEXT NOT NULL,
                    PRIMARY KEY (owner, portfolio_id, account_id, topic_id, version),
                    UNIQUE (owner, portfolio_id, account_id, request_id)
                )""")
                db.execute(f"PRAGMA user_version = {_STORE_VERSION}")
            elif store_version != _STORE_VERSION:
                raise StrategyDraftRejected("strategy_draft_store_invalid")
            prior = self._check_update(db, owner, update)
            if prior is not None:
                return "already_saved", self._saved(prior)
            version = update["base_version"] + 1
            row = (version, canonical_json(update), now.isoformat())
            db.execute(
                "INSERT INTO drafts (owner, portfolio_id, account_id, topic_id, request_id, version, update_json, saved_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (owner, *(update[field] for field in TARGET_FIELDS), update["request_id"], *row),
            )
            return "applied", self._saved(row)


class StrategyDraftService:
    """Write service called by the authenticated review transport."""

    def __init__(self, store: StrategyDraftStore | None, approvals: TrustedApprovalStore, principal, grant,
                 *, approval_method: str = "authenticated_browser_review"):
        self.store = store
        self.approvals = approvals
        self.principal = copy.deepcopy(principal)
        self.grant = copy.deepcopy(grant)
        self.approval_method = approval_method

    def _authorize(self, target, now, *, approve=False):
        required = {ACTION, "operation.approve"} if approve else {ACTION}
        if (any(not self.principal.get(key) or self.principal[key] != self.grant.get(key)
                for key in ("subject_user_id", "client_id", "credential_binding_id"))
                or not required.issubset(self.grant.get("permissions", ()))
                or target["portfolio_id"] not in self.grant.get("portfolio_scope", ())
                or {field: target[field] for field in SCOPE_FIELDS} not in self.grant.get("strategy_draft_account_scope", ())):
            raise StrategyDraftRejected("strategy_draft_scope_denied")
        if min(_parse_time(self.principal.get("expires_at")), _parse_time(self.grant.get("expires_at"))) <= now:
            raise StrategyDraftRejected("strategy_draft_authority_expired")

    def preview(self, update: dict[str, Any]) -> dict[str, Any]:
        if self.store is None:
            raise StrategyDraftRejected("strategy_draft_store_unavailable")
        update = copy.deepcopy(update)
        _validate_update(update)
        now = datetime.now(timezone.utc)
        target = _target(update)
        self._authorize(target, now)
        saved = self.store.check_update(self.principal["subject_user_id"], update)
        if saved is not None:
            return {"status": "already_saved", "read_back": {"matches": True}, "saved": saved}
        preview_id = "strategy-draft-preview:" + uuid.uuid4().hex
        expires = min(now + timedelta(minutes=5), _parse_time(self.principal["expires_at"]),
                      _parse_time(self.grant["expires_at"]))
        payload = {"update": update, "preview_id": preview_id, "expires_at": timepoint(expires.isoformat())}
        payload_digest = digest(payload)
        return {"status": "review_required", **payload, "candidate_digest": payload_digest,
                "confirmation": "APPROVE STRATEGY DRAFT " + payload_digest[:12]}

    @staticmethod
    def _envelope(preview):
        update = preview["update"]
        _validate_update(update)
        payload = {key: preview[key] for key in ("update", "preview_id", "expires_at")}
        payload_digest = digest(payload)
        if (preview.get("status") != "review_required" or preview.get("candidate_digest") != payload_digest
                or preview.get("confirmation") != "APPROVE STRATEGY DRAFT " + payload_digest[:12]):
            raise StrategyDraftRejected("strategy_draft_preview_invalid")
        target = _target(update)
        return {"operation": {"action": ACTION, "target": target, "state": "awaiting_approval"},
                "approval_required": True, "apply_state": "not_applied", "preview": {
                    "preview_id": preview["preview_id"], "action": ACTION, "target": target,
                    "base_version": str(update["base_version"]), "canonical_payload": payload,
                    "payload_digest": payload_digest, "expires_at": preview["expires_at"],
                }}

    def approve(self, preview: dict[str, Any], *, interaction_ref: str) -> dict[str, Any]:
        """Called by the configured independent human approval surface."""
        envelope = self._envelope(preview)
        self._authorize(envelope["preview"]["target"], datetime.now(timezone.utc), approve=True)
        return self.approvals.issue(envelope, principal=self.principal, grant=self.grant,
                                    interaction_ref=interaction_ref, approval_method=self.approval_method)

    def apply(self, preview: dict[str, Any], receipt: dict[str, Any] | None) -> dict[str, Any]:
        if self.store is None:
            raise StrategyDraftRejected("strategy_draft_store_unavailable")
        expected = self._envelope(preview)["preview"]
        now = datetime.now(timezone.utc)
        self._authorize(expected["target"], now, approve=True)
        if (not isinstance(receipt, dict) or receipt.get("preview_id") != expected["preview_id"]
                or receipt.get("approved_payload_digest") != expected["payload_digest"]
                or receipt.get("target") != expected["target"] or receipt.get("base_version") != expected["base_version"]
                or receipt.get("approval_method") != self.approval_method
                or not self.approvals.verify(receipt, self.principal, self.grant).get("verified")):
            raise StrategyDraftRejected("strategy_draft_trusted_approval_required")
        expires = min(_parse_time(receipt["expires_at"]), _parse_time(expected["expires_at"]))
        if not _parse_time(receipt["approved_at"]) <= now < expires:
            raise StrategyDraftRejected("strategy_draft_approval_expired")
        owner = self.principal["subject_user_id"]
        update = preview["update"]
        status, saved = self.store._save(owner, update, expires=expires)
        read_back = StrategyDraftStore(self.store.root).read(owner, **expected["target"], version=saved["version"])
        if read_back.get("saved") != saved:
            raise StrategyDraftRejected("strategy_draft_readback_mismatch")
        return {"status": status, "saved": saved, "read_back": {"matches": True}}
