"""Password authentication and revocable sessions for the loopback research service."""
from __future__ import annotations

from collections import deque
from contextlib import closing
import hashlib
import hmac
import secrets
import threading
import time
from typing import Literal

from pydantic import Field, model_validator

from protocol.v1.runtime.research_thesis_store import ResearchThesisStore, ThesisError, digest, token_matches
from protocol.v1.security.read_grants import (
    MARKET_EDITION_READ_PERMISSION, MENTOR_HISTORY_READ_PERMISSION, METHOD_READ_PERMISSION, METHOD_WRITE_PERMISSION,
    ReadGrant, ReadPermission, StrategyDraftAccountScope, THESIS_ACCOUNT_WRITE_PERMISSION, THESIS_READ_PERMISSION,
    THESIS_WRITE_PERMISSION,
)

CLIENT_ID = "investkitchen-local"
OWNER_PERMISSIONS = (
    MARKET_EDITION_READ_PERMISSION, THESIS_READ_PERMISSION, THESIS_WRITE_PERMISSION,
    "knowledge.read", MENTOR_HISTORY_READ_PERMISSION, METHOD_READ_PERMISSION, METHOD_WRITE_PERMISSION,
)
WEB_PERMISSIONS = {"market_edition.import", "watchlist.read", "watchlist.update", "knowledge.write"}
LOCAL_PERMISSIONS = {*OWNER_PERMISSIONS, *WEB_PERMISSIONS, THESIS_ACCOUNT_WRITE_PERMISSION,
                     "portfolio.read", "portfolio.update"}
IDLE_SECONDS = 900
MAX_SECONDS = 8 * 60 * 60


class LocalGrant(ReadGrant):
    permissions: tuple[ReadPermission | Literal[
        "portfolio.update", "market_edition.import", "watchlist.read", "watchlist.update", "knowledge.write",
    ], ...] = Field(min_length=1)
    portfolio_account_scope: tuple[StrategyDraftAccountScope, ...] = ()

    @model_validator(mode="after")
    def valid_local_portfolio_scope(self):
        scope = self.portfolio_account_scope
        can_read = "portfolio.read" in self.permissions
        if (bool(scope) != can_read or len(set(scope)) != len(scope)
                or ("portfolio.update" in self.permissions and not can_read)):
            raise ValueError("Local Portfolio access requires explicit account pairs and read permission")
        return self

    @model_validator(mode="after")
    def valid_web_permissions(self):
        for write, read in (("market_edition.import", MARKET_EDITION_READ_PERMISSION),
                            ("watchlist.update", "watchlist.read"), ("knowledge.write", "knowledge.read")):
            if write in self.permissions and read not in self.permissions:
                raise ValueError("Local write requires the corresponding read permission")
        return self


def read_grants(rows):
    grants = {}
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty grant list")
    for row in rows:
        if not isinstance(row, dict) or "client_id" in row:
            raise ValueError("Local grants have a fixed client ID")
        grant = LocalGrant.model_validate({**row, "client_id": CLIENT_ID})
        if (not 1 <= len(grant.subject) <= 128 or grant.subject != grant.subject.strip()
                or grant.subject in grants or not set(grant.permissions) <= LOCAL_PERMISSIONS
                or grant.portfolio_scope
                or (MENTOR_HISTORY_READ_PERMISSION in grant.permissions and not grant.research_thesis_scope_id)):
            raise ValueError("Invalid local research grant")
        grants[grant.subject] = grant
    return grants


def password_hash(password, salt):
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


def grant_digest(grant):
    data = grant.model_dump(mode="json")
    if not data.get("portfolio_account_scope"):
        data.pop("portfolio_account_scope", None)
    return digest(data)


class LocalResearchSessions(ResearchThesisStore):
    def __init__(self, database, grants, *, clock=time.time):
        super().__init__(database, clock=clock)
        self.grants = grants
        self._login_lock = threading.Lock()
        self._failures = deque()
        self._dummy_salt = secrets.token_bytes(16)

    def _session_key(self, token):
        return digest(["local_research", token])

    def initialize(self):
        super().initialize()
        with self._write() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS local_research_credentials (
                subject TEXT PRIMARY KEY, salt BLOB NOT NULL, verifier BLOB NOT NULL
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS local_research_sessions (
                session_key TEXT PRIMARY KEY, grant_digest TEXT NOT NULL, absolute_expiry INTEGER NOT NULL,
                FOREIGN KEY (session_key) REFERENCES thesis_sessions ON DELETE CASCADE
            )""")

    def set_password(self, subject, password):
        if subject not in self.grants or not 16 <= len(password) <= 512 or not password.strip():
            raise ValueError("A registered subject and a passphrase of 16–512 characters are required")
        salt = secrets.token_bytes(16)
        verifier = password_hash(password, salt)
        with self._write() as db:
            db.execute("""INSERT INTO local_research_credentials VALUES (?, ?, ?)
                ON CONFLICT(subject) DO UPDATE SET salt=excluded.salt, verifier=excluded.verifier
            """, (subject, salt, verifier))
            db.execute("""DELETE FROM thesis_sessions WHERE subject = ?
                AND session_key IN (SELECT session_key FROM local_research_sessions)
            """, (subject,))

    def has_credentials(self):
        with closing(self._connect()) as db:
            return any(row["subject"] in self.grants for row in db.execute(
                "SELECT subject FROM local_research_credentials"))

    def revoke_sessions(self):
        with self._write() as db:
            db.execute("DELETE FROM thesis_sessions WHERE session_key IN (SELECT session_key FROM local_research_sessions)")

    def login(self, subject, password, old_token):
        # Bound both simultaneous KDF work and failures across usernames on this loopback profile.
        with self._login_lock:
            now = self.clock()
            while self._failures and self._failures[0] <= now - 60:
                self._failures.popleft()
            if len(self._failures) >= 10:
                raise ThesisError(429, "login_rate_limited")
            with closing(self._connect()) as db:
                row = db.execute("SELECT salt, verifier FROM local_research_credentials WHERE subject = ?",
                                 (subject,)).fetchone()
            candidate = password_hash(password, row["salt"] if row else self._dummy_salt)
            grant = self.grants.get(subject)
            if row is None or not hmac.compare_digest(candidate, row["verifier"]) or grant is None:
                self._failures.append(self.clock())
                raise ThesisError(401, "invalid_credentials")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        now = int(self.clock())
        key = self._session_key(token)
        with self._write() as db:
            db.execute("DELETE FROM thesis_sessions WHERE expires_at <= ?", (now,))
            db.execute("""DELETE FROM thesis_sessions WHERE session_key = ?
                AND session_key IN (SELECT session_key FROM local_research_sessions)
            """, (self._session_key(old_token),))
            db.execute("INSERT INTO thesis_sessions VALUES (?, ?, ?, ?, ?, ?)",
                       (key, subject, CLIENT_ID, grant.research_thesis_scope_id or "", csrf, now + IDLE_SECONDS))
            db.execute("INSERT INTO local_research_sessions VALUES (?, ?, ?)",
                       (key, grant_digest(grant), now + MAX_SECONDS))
            return token, self._identity(db, token)

    def _identity(self, db, token):
        session = dict(self._session(db, self._session_key(token)))
        meta = db.execute("SELECT * FROM local_research_sessions WHERE session_key = ?",
                          (session["session_key"],)).fetchone()
        grant = self.grants.get(session["subject"])
        if (meta is None or meta["absolute_expiry"] <= self.clock() or grant is None
                or not token_matches(meta["grant_digest"], grant_digest(grant))):
            raise ThesisError(401, "session_required")
        return {**session, "absolute_expiry": meta["absolute_expiry"]}, grant

    def identity(self, token):
        with closing(self._connect()) as db:
            return self._identity(db, token)

    def update(self, token, csrf, *, logout):
        with self._write() as db:
            session, grant = self._identity(db, token)
            if not token_matches(csrf, session["csrf"]):
                raise ThesisError(403, "invalid_csrf")
            if logout:
                db.execute("DELETE FROM thesis_sessions WHERE session_key = ?", (session["session_key"],))
                return None
            expires = min(int(self.clock()) + IDLE_SECONDS, session["absolute_expiry"])
            db.execute("UPDATE thesis_sessions SET expires_at = ? WHERE session_key = ?",
                       (expires, session["session_key"]))
            return {**session, "expires_at": expires}, grant
