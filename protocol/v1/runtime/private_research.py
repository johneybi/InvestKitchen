"""Account-scoped, immutable research records. Saves have advisory authority only."""
from __future__ import annotations

import copy
import json
import os
import re
import sqlite3
import uuid
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from protocol.v1.adapters.common import digest, public_reference, timepoint
from protocol.v1.runtime.research_thesis_store import timestamp


READ_BRIEF = "private_briefing.read"
READ_OBSERVATION = "observation_condition.read"
WRITE_ACTIONS = {"briefing": "private_briefing.save", "observation": "observation_condition.save"}
ACCOUNT_FIELDS = ("portfolio_id", "account_id")
SCOPE_FIELD = "private_research_account_scope"
DECIMAL_PATTERN = r"^[0-9]{1,12}(?:\.[0-9]{1,8})?$"
_ID = {"type": "string", "maxLength": 160, "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$"}
_DATE = {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"}
_TIME = {"type": "string", "maxLength": 40, "format": "date-time"}
_TEXT = {"type": "string", "maxLength": 1600, "pattern": r"\S"}
_VERSION = {"type": "integer", "minimum": 1, "maximum": 2**53 - 1}
_NUMBER = {"type": "number", "minimum": 0, "maximum": 10**16}
_DECIMAL = {"type": "string", "pattern": DECIMAL_PATTERN}
_SHA256 = {"type": "string", "pattern": r"^[a-f0-9]{64}$"}
_KST = timezone(timedelta(hours=9))
_LOCAL_PATH = re.compile(r"\bfile://|\b[A-Z]:[\\/]|\\\\[^\\\s]+\\|(?<![\w/])/(?!/)[^\s/]+/[^\s]+", re.IGNORECASE)


def object_schema(properties, required=None):
    return {"type": "object", "properties": properties, "additionalProperties": False,
            "required": list(properties if required is None else required)}


def _items(schema, max_items=100):
    return {"type": "array", "maxItems": max_items, "items": schema}


ACCOUNT = dict.fromkeys(ACCOUNT_FIELDS, _ID)
RESEARCH_PIN = object_schema({"thesis_id": _ID, "version": _VERSION})
EDITION = object_schema({
    "edition_id": _ID, "baseline_edition_id": _ID,
    "previous_intraday_edition_id": {"anyOf": [_ID, {"type": "null"}]},
    "parent_edition_id": {"anyOf": [_ID, {"type": "null"}]},
    "available_at": _TIME, "sha256": _SHA256,
})
_POSITION = object_schema({"instrument_id": _ID, "quantity": _NUMBER,
                           "previous_close": {"anyOf": [_NUMBER, {"type": "null"}]}})
_PLAN = object_schema({"plan_id": _ID, "version": _ID, "available_at": _TIME})
_CONTEXT = object_schema({
    "observation": {"anyOf": [object_schema({"observation_id": _ID, "observed_at": _TIME,
                                                "positions": _items(_POSITION, 500)}), {"type": "null"}]},
    "plan_status": {"enum": ["pinned", "none", "unavailable"]},
    "plans": _items(_PLAN, 32),
})
_BRIEF = object_schema({
    "phase": {"enum": ["preopen", "strategy_draft", "postclose"]},
    "trade_date": _DATE, "as_of": _TIME, "edition": EDITION,
    "context": _CONTEXT, "research": _items(RESEARCH_PIN, 24),
    "knowledge": _items(object_schema({"claim_id": _ID, "evidence_refs": _items(_ID, 24)}), 100),
    "priorities": _items(object_schema({"instrument_id": _ID, "reason": _TEXT}), 500),
    "notes": _items(_TEXT, 24),
    "draft": object_schema({"topic_id": _ID, "version": _VERSION}),
}, ("phase", "trade_date", "as_of", "edition", "context", "research", "priorities", "notes"))
_CONDITION = object_schema({
    "condition_id": _ID, "symbol": _ID, "market": _ID, "venue": _ID, "currency": _ID,
    "kind": {"enum": ["last_price", "close_price", "traded_value"]},
    "comparator": {"enum": [">", ">=", "<", "<="]}, "threshold": _DECIMAL,
    "reference_edition_id": _ID, "reference_as_of": _TIME, "reference_sha256": _SHA256,
    "check_on": _DATE, "research": RESEARCH_PIN,
}, ("condition_id", "symbol", "market", "venue", "currency", "kind", "comparator", "threshold",
    "reference_edition_id", "reference_as_of", "reference_sha256", "check_on"))

UPDATE_SCHEMA = {"oneOf": [
    object_schema({**ACCOUNT, "request_id": _ID, "kind": {"const": kind}, "record": schema})
    for kind, schema in (("briefing", _BRIEF), ("observation", _CONDITION))
]}
READ_FIELDS = {**ACCOUNT, "request_id": _ID, "as_of": _TIME, "limit": {"type": "integer", "minimum": 1, "maximum": 100}}


class PrivateResearchRejected(ValueError):
    pass


def instant(value):
    try:
        return datetime.fromisoformat(timestamp(value))
    except (ValueError, OverflowError):
        raise PrivateResearchRejected("invalid_research_time") from None


def calendar_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise PrivateResearchRejected("invalid_research_date") from None


def _validate(update, now):
    if not Draft202012Validator(UPDATE_SCHEMA).is_valid(update):
        raise PrivateResearchRejected("invalid_private_research_record")
    row = update["record"]
    if update["kind"] == "observation":
        cutoff = instant(row["reference_as_of"])
        if (not re.fullmatch(r"[A-Z]{3}", row["currency"]) or not row["threshold"].strip("0.")
                or calendar_date(row["check_on"]) < cutoff.astimezone(_KST).date()):
            raise PrivateResearchRejected("invalid_observation_condition")
    else:
        cutoff = instant(row["as_of"])
        context = row["context"]
        observation = context["observation"]
        positions = observation["positions"] if observation else []
        instruments = {item["instrument_id"] for item in positions}
        priority_ids = [item["instrument_id"] for item in row["priorities"]]
        research_ids = [item["thesis_id"] for item in row["research"]]
        notes = [*row["notes"], *(item["reason"] for item in row["priorities"])]
        if (calendar_date(row["trade_date"]) > cutoff.astimezone(_KST).date()
                or not cutoff <= instant(row["edition"]["available_at"]) <= now
                or (row["phase"] == "preopen" and row["edition"]["baseline_edition_id"] != row["edition"]["edition_id"])
                or ("draft" in row and row["phase"] != "strategy_draft")
                or (context["plan_status"] == "pinned") != bool(context["plans"])
                or any(instant(item["available_at"]) > cutoff for item in context["plans"])
                or observation is not None and instant(observation["observed_at"]) > cutoff
                or len(instruments) != len(positions) or not set(priority_ids).issubset(instruments)
                or len(set(priority_ids)) != len(priority_ids) or len(set(research_ids)) != len(research_ids)
                or any(public_reference(note) != note or _LOCAL_PATH.search(note) for note in notes)):
            raise PrivateResearchRejected("invalid_pinned_briefing")
    if cutoff > now:
        raise PrivateResearchRejected("private_research_from_future")
    try:
        if len(_encode(update).encode()) > 120_000:
            raise PrivateResearchRejected("private_research_too_large")
    except (UnicodeError, ValueError) as exc:
        if isinstance(exc, PrivateResearchRejected):
            raise
        raise PrivateResearchRejected("invalid_private_research_record") from None


def _encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _saved(row):
    raw, saved_at = row
    update = json.loads(raw)
    result = {**update, "saved_at": saved_at,
              "authority": "advice_record_only" if update["kind"] == "briefing" else "personal_observation_only",
              "execution_authorized": False}
    if update["kind"] == "briefing":
        context = update["record"]["context"]
        result["reproduction"] = ("pinned" if context["observation"] and context["plan_status"] != "unavailable"
                                  else "historical_context_unavailable")
    return result


class PrivateResearchStore:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.path = self.root / "private-research.sqlite3"

    def _connect(self, write=False):
        if self.path.is_symlink():
            raise PrivateResearchRejected("private_research_store_unavailable")
        if write:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            os.close(os.open(self.path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600))
        return sqlite3.connect(self.path.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True)

    @staticmethod
    def _schema(db, create=False):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 1:
            return True
        if version != 0 or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            raise PrivateResearchRejected("private_research_store_unavailable")
        if not create:
            return False
        db.execute("""CREATE TABLE records (
            owner TEXT NOT NULL, portfolio_id TEXT NOT NULL, account_id TEXT NOT NULL,
            kind TEXT NOT NULL, request_id TEXT NOT NULL, day TEXT NOT NULL,
            saved_epoch REAL NOT NULL, saved_at TEXT NOT NULL, payload TEXT NOT NULL,
            PRIMARY KEY (owner, portfolio_id, account_id, kind, request_id)
        )""")
        db.execute("CREATE INDEX records_by_day ON records (owner, portfolio_id, account_id, kind, day, saved_epoch)")
        db.execute("PRAGMA user_version = 1")
        return True

    @staticmethod
    def _exact(db, scope, request_id):
        return db.execute("SELECT payload, saved_at FROM records WHERE owner=? AND portfolio_id=? AND account_id=? "
                          "AND kind=? AND request_id=?", (*scope, request_id)).fetchone()

    def read(self, owner, kind, *, portfolio_id, account_id, request_id=None, day=None, as_of=None, limit=50):
        empty = {"status": "not_found"} if request_id is not None else {"status": "ok", "items": [], "truncated": False}
        cutoff = instant(as_of).timestamp() if as_of is not None else None
        if day is not None:
            calendar_date(day)
        if not self.path.exists() and not self.path.is_symlink():
            return empty
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            if not self._schema(db):
                return empty
            scope = (owner, portfolio_id, account_id, kind)
            if request_id is not None:
                row = self._exact(db, scope, request_id)
                if row and (day is None or _day(json.loads(row[0])) == day) and (
                        cutoff is None or instant(row[1]).timestamp() <= cutoff):
                    return {"status": "saved", "saved": _saved(row)}
                return empty
            rows = db.execute("SELECT payload, saved_at FROM records WHERE owner=? AND portfolio_id=? AND account_id=? "
                              "AND kind=? AND (? IS NULL OR day=?) AND (? IS NULL OR saved_epoch<=?) "
                              "ORDER BY day DESC, saved_epoch DESC, request_id LIMIT ?",
                              (*scope, day, day, cutoff, cutoff, limit + 1)).fetchall()
        return {"status": "ok", "items": [_saved(row) for row in rows[:limit]], "truncated": len(rows) > limit}

    def _save(self, owner, update, expires, clock):
        payload = _encode(update)
        with closing(self._connect(write=True)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = clock()
            if now >= expires:
                raise PrivateResearchRejected("private_research_approval_expired")
            self._schema(db, create=True)
            scope = (owner, update["portfolio_id"], update["account_id"], update["kind"])
            old = self._exact(db, scope, update["request_id"])
            if old:
                if old[0] != payload:
                    raise PrivateResearchRejected("private_research_request_id_conflict")
                return "already_saved", _saved(old)
            saved_at = now.astimezone(timezone.utc).isoformat()
            db.execute("INSERT INTO records VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                       (*scope, update["request_id"], _day(update), now.timestamp(), saved_at, payload))
            return "applied", _saved((payload, saved_at))


def _day(update):
    return update["record"]["trade_date" if update["kind"] == "briefing" else "check_on"]


class PrivateResearchService:
    def __init__(self, store, approvals, principal, grant, *, check_references,
                 clock=lambda: datetime.now(timezone.utc)):
        self.store, self.approvals = store, approvals
        self.principal, self.grant = copy.deepcopy(principal), copy.deepcopy(grant)
        self.check_references, self.clock = check_references, clock

    def _authorized(self, update, now, *, approve=False):
        _validate(update, now)
        action = WRITE_ACTIONS[update["kind"]]
        account = {key: update[key] for key in ACCOUNT_FIELDS}
        required = {action, "operation.approve"} if approve else {action}
        if (not required.issubset(self.grant.get("permissions", ()))
                or account not in self.grant.get(SCOPE_FIELD, ())
                or account["portfolio_id"] not in self.grant.get("portfolio_scope", ())
                or any(not self.principal.get(key) or self.principal[key] != self.grant.get(key)
                       for key in ("subject_user_id", "client_id", "credential_binding_id"))):
            raise PrivateResearchRejected("private_research_scope_denied")
        expiry = min(instant(authority["expires_at"]["value"]) for authority in (self.principal, self.grant))
        if expiry <= now:
            raise PrivateResearchRejected("private_research_authority_expired")
        return action, account, expiry

    def preview(self, update):
        update = copy.deepcopy(update)
        now = self.clock()
        _, account, expiry = self._authorized(update, now)
        old = self.store.read(self.principal["subject_user_id"], update["kind"], **account, request_id=update["request_id"])
        if old["status"] == "saved":
            if _encode({key: old["saved"][key] for key in update}) != _encode(update):
                raise PrivateResearchRejected("private_research_request_id_conflict")
            return {"status": "already_saved", "saved": old["saved"], "read_back": {"matches": True}}
        self.check_references(update)
        payload = {"update": update, "preview_id": "private-research-preview:" + uuid.uuid4().hex,
                   "expires_at": timepoint(min(now + timedelta(minutes=5), expiry).isoformat())}
        content_hash = digest(payload)
        return {"status": "review_required", **payload, "candidate_digest": content_hash,
                "confirmation": "APPROVE PRIVATE RESEARCH " + content_hash[:12]}

    def _envelope(self, review, now):
        update = review["update"]
        action, account, expiry = self._authorized(update, now, approve=True)
        payload = {key: review[key] for key in ("update", "preview_id", "expires_at")}
        content_hash = digest(payload)
        if (review.get("status") != "review_required" or content_hash != review.get("candidate_digest")
                or review.get("confirmation") != "APPROVE PRIVATE RESEARCH " + content_hash[:12]):
            raise PrivateResearchRejected("private_research_preview_invalid")
        expiry = min(expiry, instant(review["expires_at"]["value"]))
        if expiry <= now:
            raise PrivateResearchRejected("private_research_approval_expired")
        target = {**account, "request_id": update["request_id"]}
        envelope = {"operation": {"action": action, "target": target, "state": "awaiting_approval"},
                    "approval_required": True, "apply_state": "not_applied",
                    "preview": {"preview_id": review["preview_id"], "action": action, "target": target,
                                "base_version": None, "canonical_payload": payload,
                                "payload_digest": content_hash, "expires_at": review["expires_at"]}}
        return envelope, account, expiry

    def approve(self, review, *, interaction_ref):
        now = self.clock()
        envelope, _, _ = self._envelope(review, now)
        return self.approvals.issue(envelope, principal=self.principal, grant=self.grant,
                                    interaction_ref=interaction_ref, approval_method="authenticated_browser_review", now=now)

    def apply(self, review, receipt):
        now = self.clock()
        envelope, account, expiry = self._envelope(review, now)
        expected = envelope["preview"]
        if (not isinstance(receipt, dict) or receipt.get("preview_id") != expected["preview_id"]
                or receipt.get("target") != expected["target"] or receipt.get("approved_payload_digest") != expected["payload_digest"]
                or receipt.get("base_version") is not None or receipt.get("approval_method") != "authenticated_browser_review"
                or not self.approvals.verify(receipt, self.principal, self.grant).get("verified")):
            raise PrivateResearchRejected("private_research_trusted_approval_required")
        expiry = min(expiry, instant(receipt["expires_at"]["value"]))
        if not instant(receipt["approved_at"]["value"]) <= now < expiry:
            raise PrivateResearchRejected("private_research_approval_expired")
        owner = self.principal["subject_user_id"]
        update = review["update"]
        status, saved = self.store._save(owner, update, expiry, self.clock)
        result = self.store.read(owner, update["kind"], **account, request_id=update["request_id"])
        if result.get("saved") != saved:
            raise PrivateResearchRejected("private_research_readback_mismatch")
        return {"status": status, "saved": saved, "read_back": {"matches": True}}
