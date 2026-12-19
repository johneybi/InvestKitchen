"""Immutable research editions and their independent, account-scoped context."""

from __future__ import annotations

from contextlib import closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time

from protocol.v1.runtime.research_comparison import validate_comparison
from protocol.v1.runtime.research_thesis import review_research_thesis, validate_research_thesis


ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
STAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-][0-9]{2}:[0-9]{2})")
GROUPS = {"thesis", "account_context"}


class ThesisError(Exception):
    def __init__(self, status, error, **fields):
        self.status = status
        self.body = {"error": error, **fields}


def timestamp(value):
    if not isinstance(value, str) or not STAMP.fullmatch(value):
        raise ValueError("Invalid timestamp")
    parsed = datetime.fromisoformat(value)
    if value[-1] != "Z" and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise ValueError("Invalid timestamp offset")
    return parsed.astimezone(timezone.utc).isoformat(timespec="microseconds")


def encode(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return sha256(encode(value).encode("ascii")).hexdigest()


def token_matches(given, expected):
    return isinstance(given, str) and given.isascii() and hmac.compare_digest(given, expected)


def require_fields(row, fields):
    if not isinstance(row, dict) or set(row) != set(fields.split()):
        raise ValueError("Invalid fields")


def require_id(value):
    if not isinstance(value, str) or ID.fullmatch(value) is None:
        raise ValueError("Invalid identifier")


def require_text(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 16_000:
        raise ValueError("Invalid text")
    value.encode("utf-8")


def source_key(row):
    return row["source_id"], row["source_version"]


def validate_context(context, cutoff):
    require_fields(context, "account_id strategy_ref condition_ids judgments")
    require_id(context["account_id"])
    strategy = context["strategy_ref"]
    require_fields(strategy, "strategy_id version")
    require_id(strategy["strategy_id"])
    if type(strategy["version"]) is not int or not 1 <= strategy["version"] < 2**63:
        raise ValueError("Invalid strategy version")
    conditions = context["condition_ids"]
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= 100:
        raise ValueError("Invalid account conditions")
    for condition in conditions:
        require_id(condition)
    if len(set(conditions)) != len(conditions):
        raise ValueError("Duplicate conditions")
    judgments = context["judgments"]
    if not isinstance(judgments, list) or len(judgments) > 100:
        raise ValueError("Invalid judgments")
    ids = set()
    last = ""
    for judgment in judgments:
        require_fields(judgment, "judgment_id as_of text")
        require_id(judgment["judgment_id"])
        require_text(judgment["text"])
        instant = timestamp(judgment["as_of"])
        if judgment["judgment_id"] in ids or not last <= instant <= cutoff:
            raise ValueError("Invalid judgment history")
        ids.add(judgment["judgment_id"])
        last = instant


class ResearchThesisStore:
    review_table = "thesis_reviews"

    def _session_key(self, token):
        return digest(token)

    def __init__(self, database: Path, *, clock=time.time, read_only: bool = False):
        self.database = database.resolve()
        self.clock = clock
        self.read_only = read_only

    def _connect(self):
        mode = "ro" if self.read_only else "rw"
        db = sqlite3.connect(self.database.as_uri() + f"?mode={mode}", uri=True)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def initialize(self):
        if self.read_only:
            raise PermissionError("Research-only store cannot be initialized")
        try:
            fd = os.open(self.database, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with closing(sqlite3.connect(self.database)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS thesis_editions (
                    scope TEXT NOT NULL, thesis_id TEXT NOT NULL, version INTEGER NOT NULL,
                    subject_id TEXT NOT NULL, horizon TEXT NOT NULL, as_of TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY (scope, thesis_id, version)
                );
                CREATE INDEX IF NOT EXISTS thesis_search
                    ON thesis_editions(scope, subject_id, as_of);
                CREATE TABLE IF NOT EXISTS thesis_accounts (
                    scope TEXT NOT NULL, thesis_id TEXT NOT NULL, version INTEGER NOT NULL,
                    account_id TEXT NOT NULL, payload TEXT NOT NULL,
                    PRIMARY KEY (scope, thesis_id, version, account_id),
                    FOREIGN KEY (scope, thesis_id, version) REFERENCES thesis_editions
                );
                CREATE TABLE IF NOT EXISTS thesis_evidence (
                    scope TEXT NOT NULL, source_id TEXT NOT NULL, source_version TEXT NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY (scope, source_id, source_version)
                );
                CREATE TABLE IF NOT EXISTS thesis_sessions (
                    session_key TEXT PRIMARY KEY, subject TEXT NOT NULL, client_id TEXT NOT NULL,
                    scope TEXT NOT NULL, csrf TEXT NOT NULL, expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS thesis_reviews (
                    review_id TEXT PRIMARY KEY, session_key TEXT NOT NULL,
                    expires_at INTEGER NOT NULL, content_hash TEXT NOT NULL,
                    proposal TEXT NOT NULL, receipt_hash TEXT, result TEXT,
                    FOREIGN KEY (session_key) REFERENCES thesis_sessions ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS thesis_approvals (
                    review_id TEXT PRIMARY KEY, scope TEXT NOT NULL, thesis_id TEXT NOT NULL,
                    version INTEGER NOT NULL, subject TEXT NOT NULL, client_id TEXT NOT NULL,
                    approved_at INTEGER NOT NULL, content_hash TEXT NOT NULL,
                    receipt_hash TEXT NOT NULL, selected_groups TEXT NOT NULL,
                    FOREIGN KEY (scope, thesis_id, version) REFERENCES thesis_editions
                );
                CREATE INDEX IF NOT EXISTS thesis_session_expiry ON thesis_sessions(expires_at);
                CREATE INDEX IF NOT EXISTS thesis_review_expiry ON thesis_reviews(expires_at);
            """)

    def check(self):
        with closing(self._connect()) as db:
            for table in ("thesis_editions", "thesis_accounts", "thesis_evidence", "thesis_sessions",
                          "thesis_reviews", "thesis_approvals"):
                db.execute(f"SELECT * FROM {table} LIMIT 0")

    @contextmanager
    def _write(self):
        if self.read_only:
            raise PermissionError("Research-only store cannot be changed")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def start_session(self, subject, client_id, scope, token_expiry):
        expires_at = min(int(self.clock()) + 900, token_expiry)
        if expires_at <= self.clock():
            raise ThesisError(401, "session_required")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self._write() as db:
            db.execute("DELETE FROM thesis_sessions WHERE expires_at <= ?", (self.clock(),))
            db.execute(f"DELETE FROM {self.review_table} WHERE expires_at <= ?", (self.clock(),))
            db.execute("INSERT INTO thesis_sessions VALUES (?, ?, ?, ?, ?, ?)",
                       (self._session_key(token), subject, client_id, scope, csrf, expires_at))
        return token, csrf, expires_at

    def _session(self, db, session_key):
        row = db.execute("SELECT * FROM thesis_sessions WHERE session_key = ?", (session_key,)).fetchone()
        if row is None or row["expires_at"] <= self.clock():
            raise ThesisError(401, "session_required")
        return row

    def session(self, token):
        with closing(self._connect()) as db:
            return dict(self._session(db, self._session_key(token)))

    def list(self, scope, *, subject_id, horizon, start, end, after, limit):
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT thesis_id, version, subject_id, horizon, payload FROM (
                    SELECT *, ROW_NUMBER() OVER (PARTITION BY thesis_id ORDER BY version DESC) AS rank
                    FROM thesis_editions WHERE scope = ? AND thesis_id > ?
                    AND (? IS NULL OR subject_id = ?) AND (? IS NULL OR horizon = ?)
                    AND (? IS NULL OR as_of >= ?) AND (? IS NULL OR as_of <= ?)
                ) WHERE rank = 1 ORDER BY thesis_id LIMIT ?
            """, (scope, after, subject_id, subject_id, horizon, horizon, start, start, end, end, limit + 1)).fetchall()
        items = []
        for row in rows[:limit]:
            thesis = json.loads(row["payload"])["thesis"]
            items.append({key: thesis[key] for key in ("thesis_id", "version", "subject_id", "horizon", "as_of")})
        return {"items": items, "next_after": items[-1]["thesis_id"] if len(rows) > limit else None}

    def _edition(self, db, scope, thesis_id, *, version=None, as_of=None):
        row = db.execute("""
            SELECT payload FROM thesis_editions WHERE scope = ? AND thesis_id = ?
            AND (? IS NULL OR version = ?) AND (? IS NULL OR as_of <= ?)
            ORDER BY version DESC LIMIT 1
        """, (scope, thesis_id, version, version, as_of, as_of)).fetchone()
        return json.loads(row["payload"]) if row else None

    def _context(self, db, scope, thesis_id, version, account_id):
        row = db.execute("""
            SELECT version, payload FROM thesis_accounts
            WHERE scope = ? AND thesis_id = ? AND version <= ? AND account_id = ?
            ORDER BY version DESC LIMIT 1
        """, (scope, thesis_id, version, account_id)).fetchone()
        return {"thesis_version": row["version"], **json.loads(row["payload"])} if row else None

    def detail(self, scope, thesis_id, *, version, as_of, account_id):
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            edition = self._edition(db, scope, thesis_id, version=version, as_of=as_of)
            if edition is None:
                raise ThesisError(404, "not_found")
            if account_id is not None:
                edition["account_context"] = self._context(
                    db, scope, thesis_id, edition["thesis"]["version"], account_id)
            return edition

    def available_pin(self, scope, thesis_id, version, as_of):
        """Check a thesis-only edition and the approval that made it available."""
        cutoff = timestamp(as_of)
        with closing(self._connect()) as db:
            return db.execute("""
                SELECT 1 FROM thesis_editions AS edition JOIN thesis_approvals AS approval
                USING (scope, thesis_id, version)
                WHERE edition.scope=? AND edition.thesis_id=? AND edition.version=?
                  AND edition.as_of<=? AND approval.approved_at<=?
                  AND EXISTS (SELECT 1 FROM json_each(approval.selected_groups) WHERE value='thesis')
                LIMIT 1
            """, (scope, thesis_id, version, cutoff, datetime.fromisoformat(cutoff).timestamp())).fetchone() is not None

    def _evidence(self, db, scope, thesis, supplied):
        pins = {source_key(ref) for ref in thesis["evidence_refs"]}
        if not isinstance(supplied, list) or len(supplied) > len(pins) or len(pins) > 100:
            raise ValueError("Invalid evidence")
        originals = {}
        for source in supplied:
            require_fields(source, "source_id source_version available_at text")
            require_id(source["source_id"])
            require_id(source["source_version"])
            require_text(source["text"])
            key = source_key(source)
            if key not in pins or key in originals or timestamp(source["available_at"]) > timestamp(thesis["as_of"]):
                raise ValueError("Evidence must be pinned and available by the cutoff")
            originals[key] = source

        catalog = {}
        for key in pins:
            row = db.execute("SELECT payload FROM thesis_evidence WHERE scope = ? AND source_id = ? AND source_version = ?",
                             (scope, *key)).fetchone()
            if row:
                source = json.loads(row["payload"])
                if key in originals and source != originals[key]:
                    raise ThesisError(409, "immutable_evidence", evidence_ref=dict(zip(("source_id", "source_version"), key)))
                catalog[key] = source
            elif key in originals:
                catalog[key] = originals[key]

        review = review_research_thesis(thesis, {key: datetime.fromisoformat(source["available_at"])
                                                  for key, source in catalog.items()})
        return {**review, "sources": [catalog[source_key(ref)] for ref in review["resolved_evidence"]]}

    def _preview(self, db, scope, thesis_id, request):
        require_fields(request, "base_version changes selected_groups")
        base, changes, selected = (request[key] for key in ("base_version", "changes", "selected_groups"))
        if type(base) is not int or not 0 <= base < 2**63 - 1:
            raise ValueError("Invalid base version")
        if (not isinstance(changes, dict) or not set(changes) <= GROUPS
                or not isinstance(selected, list) or not selected
                or any(not isinstance(group, str) or group not in changes for group in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError("Invalid selected groups")
        before = self._edition(db, scope, thesis_id)
        current_version = before["thesis"]["version"] if before else 0
        account = changes.get("account_context")
        if base != current_version:
            current = {"thesis": before}
            if account is not None and current_version:
                current["account_context"] = self._context(db, scope, thesis_id, current_version, account["account_id"])
            raise ThesisError(409, "version_conflict", current_version=current_version, current=current, proposed=request)
        if before is None and "thesis" not in selected:
            raise ValueError("A new thesis requires its thesis group")

        proposed = {}
        if "thesis" in changes:
            draft = changes["thesis"]
            if not isinstance(draft, dict):
                raise ValueError("Invalid thesis change")
            require_fields(draft, "record sources comparison" if "comparison" in draft else "record sources")
            record = draft["record"]
            if (not isinstance(record, dict) or record.get("thesis_id") != thesis_id
                    or type(record.get("version")) is not int or record["version"] != base + 1
                    or type(record.get("schema_version")) is not int):
                raise ValueError("Invalid thesis target or version")
            validate_research_thesis(record)
            if datetime.fromisoformat(record["as_of"]).timestamp() > self.clock():
                raise ValueError("The research cutoff cannot be in the future")
            require_text(record["horizon"])
            require_text(record["thesis"])
            if len(record["condition_ids"]) > 100:
                raise ValueError("Too many conditions")
            if before and (record["subject_id"] != before["thesis"]["subject_id"]
                           or timestamp(record["as_of"]) < timestamp(before["thesis"]["as_of"])):
                raise ValueError("Thesis subject is immutable and cutoffs cannot move backwards")
            evidence = self._evidence(db, scope, record, draft["sources"])
            after = {"thesis": record, "evidence": evidence}
            if "comparison" in draft:
                validate_comparison(draft["comparison"], before, after)
                after["comparison"] = draft["comparison"]
            proposed["thesis"] = {"before": before, "after": after}

        if account is not None:
            record = proposed["thesis"]["after"]["thesis"] if "thesis" in selected else before["thesis"]
            validate_context(account, timestamp(record["as_of"]))
            previous = self._context(db, scope, thesis_id, current_version, account["account_id"])
            if previous and previous["thesis_version"] >= record["version"] and "account_context" in selected:
                raise ThesisError(409, "account_version_conflict", current=previous, proposed=request)
            if previous and account["judgments"][:len(previous["judgments"])] != previous["judgments"]:
                raise ValueError("Existing judgments must be preserved")
            proposed["account_context"] = {"before": previous, "after": {"thesis_version": record["version"], **account}}
        return {"thesis_id": thesis_id, "base_version": base, "selected_groups": selected,
                "deferred_groups": sorted(set(changes) - set(selected)), "changes": proposed}

    def preview(self, session_key, thesis_id, request):
        encode(request)
        review_id = secrets.token_urlsafe(24)
        with self._write() as db:
            session = self._session(db, session_key)
            expires_at = min(int(self.clock()) + 300, session["expires_at"])
            scope = session["scope"]
            view = self._preview(db, scope, thesis_id, request)
            proposal = {"scope": scope, "session_key": session_key, "review_id": review_id,
                        "expires_at": expires_at, "request": request, "view": view}
            content_hash = digest(proposal)
            db.execute(f"INSERT INTO {self.review_table} VALUES (?, ?, ?, ?, ?, NULL, NULL)",
                       (review_id, session_key, expires_at, content_hash, encode(proposal)))
        return {"review_id": review_id, "content_hash": content_hash, "expires_at": expires_at, **view}

    def _load_review(self, db, session_key, review_id):
        session = self._session(db, session_key)
        row = db.execute(f"SELECT * FROM {self.review_table} WHERE review_id = ? AND session_key = ?",
                         (review_id, session_key)).fetchone()
        if row is None:
            raise ThesisError(404, "not_found")
        if row["expires_at"] <= self.clock():
            raise ThesisError(410, "review_expired")
        proposal = json.loads(row["proposal"])
        if (proposal["scope"] != session["scope"] or proposal["session_key"] != session_key
                or proposal["review_id"] != review_id or proposal["expires_at"] != row["expires_at"]
                or not token_matches(digest(proposal), row["content_hash"])):
            raise ThesisError(409, "review_changed")
        return row, proposal

    def review(self, session_key, review_id):
        with closing(self._connect()) as db:
            db.execute("BEGIN")
            row, proposal = self._load_review(db, session_key, review_id)
            return {"content_hash": row["content_hash"], "request": proposal["request"],
                    "result": json.loads(row["result"]) if row["result"] else None, **proposal["view"]}

    def _verify_receipt(self, db, receipt, session_key, review_id, content_hash):
        row, _ = self._load_review(db, session_key, review_id)
        expected = digest([receipt, session_key, review_id, content_hash, "approve"])
        if (row["result"] is not None or not token_matches(content_hash, row["content_hash"])
                or not token_matches(row["receipt_hash"], expected)):
            raise ThesisError(409, "invalid_approval")

    def approve(self, session_key, review_id, content_hash, csrf):
        return self._approve(session_key, review_id, content_hash, csrf, self._apply_review)

    def _approve(self, session_key, review_id, content_hash, csrf, apply):
        with self._write() as db:
            session = self._session(db, session_key)
            if not token_matches(csrf, session["csrf"]):
                raise ThesisError(403, "invalid_csrf")
            row, proposal = self._load_review(db, session_key, review_id)
            if not token_matches(content_hash, row["content_hash"]):
                raise ThesisError(409, "review_changed")
            if row["result"] is not None:
                return {**json.loads(row["result"]), "status": "already_applied"}

            # This receipt is issued only inside the authenticated review action.
            # The receipt and all selected writes commit or roll back together.
            receipt = secrets.token_urlsafe(32)
            binding = digest([receipt, session_key, review_id, content_hash, "approve"])
            db.execute(f"""
                UPDATE {self.review_table} SET receipt_hash = ?
                WHERE review_id = ? AND session_key = ? AND content_hash = ? AND receipt_hash IS NULL
            """, (binding, review_id, session_key, content_hash))
            self._verify_receipt(db, receipt, session_key, review_id, content_hash)

            result = apply(db, session, row, proposal, binding)
            db.execute(f"UPDATE {self.review_table} SET result = ? WHERE review_id = ?", (encode(result), review_id))
            return result

    def _apply_review(self, db, session, row, proposal, binding):
        review_id, content_hash = row["review_id"], row["content_hash"]
        view, request, scope = (proposal[key] for key in ("view", "request", "scope"))
        thesis_id = view["thesis_id"]
        try:
            fresh = self._preview(db, scope, thesis_id, request)
        except ThesisError as exc:
            if exc.status == 409:
                exc.body.setdefault("proposed", request)
                exc.body.setdefault("current", self._edition(db, scope, thesis_id))
            raise
        if digest(fresh) != digest(view):
            raise ThesisError(409, "review_changed", current=fresh, proposed=request)

        selected = view["selected_groups"]
        version = view["base_version"]
        if "thesis" in selected:
            edition = view["changes"]["thesis"]["after"]
            record = edition["thesis"]
            version = record["version"]
            db.execute("INSERT INTO thesis_editions VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (scope, thesis_id, version, record["subject_id"], record["horizon"],
                        timestamp(record["as_of"]), encode(edition)))
            for source in request["changes"]["thesis"]["sources"]:
                db.execute("INSERT OR IGNORE INTO thesis_evidence VALUES (?, ?, ?, ?)",
                           (scope, *source_key(source), encode(source)))
        if "account_context" in selected:
            context = request["changes"]["account_context"]
            db.execute("INSERT INTO thesis_accounts VALUES (?, ?, ?, ?, ?)",
                       (scope, thesis_id, version, context["account_id"], encode(context)))
        db.execute("INSERT INTO thesis_approvals VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (review_id, scope, thesis_id, version, session["subject"], session["client_id"],
                    int(self.clock()), content_hash, binding, encode(selected)))
        return {"status": "applied", "thesis_id": thesis_id, "version": version,
                  "selected_groups": selected, "deferred_groups": view["deferred_groups"]}
