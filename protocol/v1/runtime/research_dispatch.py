"""Local T10 dispatch boundary for an explicitly approved Windows research request."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
import os
import re
from secrets import token_urlsafe
import sqlite3


def encode(value):
    return json.dumps(value, ensure_ascii=True, separators=(",", ":"), sort_keys=True, allow_nan=False)


def utc_clock(value):
    point = datetime.fromisoformat(value)
    if point.utcoffset() is None:
        raise ValueError("Dispatch time must include a time zone")
    return point


class DispatchDenied(ValueError):
    pass


@dataclass(frozen=True)
class Request:
    request_id: str
    owner_id: str
    account_id: str | None
    subject_id: str
    horizon: str
    as_of: str
    input_sha256: str
    edition: str
    approval_id: str
    expires_at: str

    def __post_init__(self):
        required = (self.request_id, self.owner_id, self.subject_id, self.horizon, self.edition, self.approval_id)
        if (not all(isinstance(value, str) and value.strip() and len(value) <= 256 for value in required)
                or self.account_id is not None and not (
                    isinstance(self.account_id, str) and self.account_id.strip() and len(self.account_id) <= 256)
                or not re.fullmatch(r"[a-f0-9]{64}", self.input_sha256)
                or utc_clock(self.as_of) >= utc_clock(self.expires_at)):
            raise ValueError("Invalid pinned dispatch request")

    @property
    def fingerprint(self):
        return sha256(encode(vars(self)).encode("ascii")).hexdigest()


class ResearchDispatch:
    """Keep a reservation durable even when the worker loses its response.

    The caller provides the authenticated actor, a trusted clock, and the authority
    that verifies the approval, current edition, scope, revocation and entitlement.
    The authority receives the complete immutable request on each operation and
    allows it only by returning True. The result verifier must replay or verify
    the attested result before storage. These callbacks must not call this store.
    """

    def __init__(self, database, authorize, verify_result, clock):
        self.database = database
        self.authorize = authorize
        self.verify_result = verify_result
        self.clock = clock
        try:
            descriptor = os.open(database, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(descriptor)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS research_dispatch(
                request_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL,
                state TEXT NOT NULL, worker TEXT, reservation TEXT, result TEXT)""")

    def _access(self, action, actor, request):
        now = utc_clock(self.clock())
        if (utc_clock(request.as_of) > now or (action != "read" and utc_clock(request.expires_at) <= now)
                or self.authorize(action, actor, request, now) is not True):
            raise DispatchDenied("Research dispatch is unavailable")

    @staticmethod
    def _row(db, request):
        row = db.execute("SELECT * FROM research_dispatch WHERE request_id = ?", (request.request_id,)).fetchone()
        if row is None or row["fingerprint"] != request.fingerprint:
            raise DispatchDenied("Research dispatch is unavailable")
        return row

    @staticmethod
    def _begin(db):
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")

    def submit(self, actor, request):
        with closing(sqlite3.connect(self.database)) as db, db:
            self._begin(db)
            self._access("submit", actor, request)
            db.execute("INSERT OR IGNORE INTO research_dispatch VALUES (?, ?, 'queued', NULL, NULL, NULL)",
                       (request.request_id, request.fingerprint))
            return self._row(db, request)["state"]

    def resume(self, worker, request):
        with closing(sqlite3.connect(self.database)) as db, db:
            self._begin(db)
            self._access("resume", worker, request)
            row = self._row(db, request)
            if row["state"] != "queued":
                return {"state": row["state"]}
            reservation = token_urlsafe(24)
            db.execute("UPDATE research_dispatch SET state='running', worker=?, reservation=? WHERE request_id=?",
                       (worker, reservation, request.request_id))
            return {"state": "claimed", "reservation": reservation}

    def complete(self, worker, request, reservation, receipt):
        with closing(sqlite3.connect(self.database)) as db, db:
            self._begin(db)
            self._access("complete", worker, request)
            row = self._row(db, request)
            identity = receipt.get("identity") if isinstance(receipt, dict) else None
            fields = ("request_id", "subject_id", "horizon", "as_of", "input_sha256")
            if (not isinstance(identity, dict) or row["state"] not in ("running", "completed") or row["worker"] != worker
                    or not reservation or row["reservation"] != reservation
                    or any(identity.get(field) != getattr(request, field) for field in fields)):
                raise DispatchDenied("Research result does not match the reservation")
            result = encode(receipt)
            if (len(result) > 12_000_000 or (row["state"] == "completed" and row["result"] != result)
                    or self.verify_result(request, receipt) is not True):
                raise DispatchDenied("Research result does not match the reservation")
            if row["state"] == "running":
                db.execute("UPDATE research_dispatch SET state='completed', result=? WHERE request_id=?",
                           (result, request.request_id))

    def read(self, actor, request):
        with closing(sqlite3.connect(self.database)) as db:
            db.row_factory = sqlite3.Row
            self._access("read", actor, request)
            row = self._row(db, request)
            return {"state": row["state"], "result": json.loads(row["result"]) if row["result"] else None}
