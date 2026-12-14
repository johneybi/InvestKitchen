"""Session-bound approvals and scoped, durable review results for the local web."""
from contextlib import closing, contextmanager
import json
import secrets
import sqlite3

from protocol.v1.adapters.common import digest
from protocol.v1.runtime.research_thesis_store import ThesisError, token_matches


class WebReviews:
    def __init__(self, database, handlers, *, clock):
        self.database = database
        self.handlers = handlers
        self.clock = clock

    @contextmanager
    def connect(self, *, write=False):
        with closing(sqlite3.connect(self.database, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def initialize(self):
        with self.connect(write=True) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS web_reviews (
                request_id TEXT PRIMARY KEY, subject TEXT NOT NULL, session_key TEXT NOT NULL,
                domain TEXT NOT NULL, target TEXT NOT NULL, scope_binding TEXT NOT NULL, content_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL, candidate TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'cancelled', 'applied')),
                result TEXT
            )""")

    def _handler(self, domain):
        handler = self.handlers.get(domain)
        if handler is None:
            raise ThesisError(404, "review_not_found")
        return handler

    @staticmethod
    def _scope_binding(grant, domain):
        if domain == "market-import":
            return getattr(grant, "market_edition_scope_id", None) or ""
        if domain == "web-thesis":
            return getattr(grant, "research_thesis_scope_id", None) or ""
        return ""

    def preview(self, identity, domain, target, values):
        handler = self._handler(domain)
        with self.connect(write=True) as db:
            session, grant = identity()
            handler.authorize(grant, target)
            now = int(self.clock())
            expires = min(now + 300, session["expires_at"])
            if expires <= now:
                raise ThesisError(410, "review_expired")
            db.execute("UPDATE web_reviews SET candidate='{}' WHERE status='pending' AND expires_at<=? "
                       "AND candidate<>'{}'", (now,))
            count = db.execute("SELECT count(*) FROM web_reviews WHERE status='pending' AND expires_at>?",
                               (now,)).fetchone()[0]
            if count >= 64:
                raise ThesisError(503, "review_capacity")
            candidate, review = handler.preview(db, grant, target, values)
            request_id = secrets.token_urlsafe(32)
            content_hash = digest([grant.subject, domain, target, request_id, expires, candidate, review])
            db.execute("INSERT INTO web_reviews VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', NULL)",
                       (request_id, grant.subject, session["session_key"], domain, target,
                        self._scope_binding(grant, domain), content_hash,
                        expires, json.dumps(candidate, allow_nan=False)))
            return {"request_id": request_id, "domain": domain, "target": target, "content_hash": content_hash,
                    "expires_at": expires, "review": review}

    @staticmethod
    def _record(db, grant, request_id):
        row = db.execute("SELECT * FROM web_reviews WHERE request_id=? AND subject=?",
                         (request_id, grant.subject)).fetchone()
        if row is None or WebReviews._scope_binding(grant, row["domain"]) != row["scope_binding"]:
            raise ThesisError(404, "review_not_found")
        return row

    def _status(self, db, handler, grant, row):
        status = row["status"]
        result = json.loads(row["result"]) if row["result"] is not None else None
        if status == "pending" and (recover := getattr(handler, "recover", None)) is not None:
            result = recover(db, grant, row["target"], row["request_id"])
            if result is not None:
                status = "applied"
        if status == "pending" and row["expires_at"] <= self.clock():
            status = "expired"
        return {"request_id": row["request_id"], "domain": row["domain"], "target": row["target"],
                "status": status, "result": result}

    def result(self, identity, request_id):
        with self.connect() as db:
            _, grant = identity()
            row = self._record(db, grant, request_id)
            handler = self._handler(row["domain"])
            handler.authorize(grant, row["target"])
            return self._status(db, handler, grant, row)

    def decide(self, identity, request_id, action, content_hash):
        with self.connect(write=True) as db:
            session, grant = identity()
            row = self._record(db, grant, request_id)
            handler = self._handler(row["domain"])
            handler.authorize(grant, row["target"])
            if session["session_key"] != row["session_key"]:
                raise ThesisError(410, "review_expired")
            if not token_matches(content_hash, row["content_hash"]):
                raise ThesisError(409, "review_content_changed")
            result = self._status(db, handler, grant, row)
            if result["status"] == "expired":
                raise ThesisError(410, "review_expired")
            if result["status"] == "pending":
                if action == "approve":
                    session, grant = identity()
                    handler.authorize(grant, row["target"])
                    approval = {"subject": grant.subject, "request_id": request_id,
                                "content_hash": content_hash, "session_key": session["session_key"]}
                    accepted = handler.apply(db, grant, row["target"], json.loads(row["candidate"]), approval)
                    result.update(status="applied", result=accepted)
                elif action == "cancel":
                    result.update(status="cancelled")
                else:
                    raise ThesisError(400, "invalid_action")
            db.execute("UPDATE web_reviews SET status=?, result=?, candidate='{}' WHERE request_id=?",
                       (result["status"], json.dumps(result["result"], allow_nan=False), request_id))
            return result
