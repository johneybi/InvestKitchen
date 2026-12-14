"""Signed market edition files and explicit acceptance in the local web profile."""
from base64 import b64decode, b64encode
from contextlib import closing
from hashlib import sha256
import json
import re

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from protocol.v1.runtime.market_edition_store import IngestError, MAX_PAYLOAD, decode_object
from protocol.v1.runtime.research_thesis_store import ThesisError

PERMISSION = "market_edition.import"
IDENTIFIER = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
HEX = re.compile(r"[0-9a-f]{64}")
KINDS = {"preopen", "intraday"}
MAX_FILE = ((MAX_PAYLOAD + 2) // 3) * 4 + 2048
FIELDS = {"version", "scope_id", "publisher_id", "key_id", "payload_sha256", "payload", "signature"}


def _signed_metadata(file):
    metadata = {key: file[key] for key in FIELDS - {"payload", "signature"}}
    canonical = json.dumps(metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return ("investkitchen-market-edition-file-v1\n" + canonical).encode("ascii")


def signed_file(raw, *, scope_id, publisher_id, key):
    if (len(raw) > MAX_PAYLOAD or not IDENTIFIER.fullmatch(scope_id)
            or not IDENTIFIER.fullmatch(publisher_id)):
        raise ValueError("Invalid market edition signing input")
    file = {"version": 1, "scope_id": scope_id, "publisher_id": publisher_id,
            "key_id": sha256(key.public_key().public_bytes_raw()).hexdigest(),
            "payload_sha256": sha256(raw).hexdigest(), "payload": b64encode(raw).decode("ascii")}
    file["signature"] = b64encode(key.sign(_signed_metadata(file))).decode("ascii")
    return file


def publisher_policy(rows):
    if not isinstance(rows, list):
        raise ValueError("Invalid publisher configuration")
    publishers = {}
    for row in rows:
        if (not isinstance(row, dict) or set(row) != {"scope_id", "publisher_id", "public_key", "kinds"}
                or any(not isinstance(row[key], str) or not IDENTIFIER.fullmatch(row[key])
                       for key in ("scope_id", "publisher_id"))
                or not isinstance(row["public_key"], str) or not HEX.fullmatch(row["public_key"])
                or not isinstance(row["kinds"], list) or not row["kinds"]
                or any(not isinstance(kind, str) or kind not in KINDS for kind in row["kinds"])
                or len(set(row["kinds"])) != len(row["kinds"])):
            raise ValueError("Invalid trusted publisher")
        raw_key = bytes.fromhex(row["public_key"])
        identity = (row["scope_id"], row["publisher_id"], sha256(raw_key).hexdigest())
        if identity in publishers:
            raise ValueError("Duplicate publisher key")
        publishers[identity] = (Ed25519PublicKey.from_public_bytes(raw_key), frozenset(row["kinds"]))
    return publishers


class WebMarketImport:
    def __init__(self, store, publishers):
        self.store = store
        self.publishers = publishers

    def initialize(self):
        with closing(self.store._connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS web_market_import_results (
                request_id TEXT PRIMARY KEY, subject TEXT NOT NULL, scope_id TEXT NOT NULL,
                edition_id TEXT NOT NULL, content_hash TEXT NOT NULL,
                FOREIGN KEY (scope_id, edition_id) REFERENCES editions (scope_id, edition_id)
            )""")

    @staticmethod
    def authorize(grant, target):
        if target or PERMISSION not in grant.permissions or grant.market_edition_scope_id is None:
            raise ThesisError(403, "market_import_forbidden")

    def _validate(self, grant, file):
        if (not isinstance(file, dict) or set(file) != FIELDS or type(file["version"]) is not int
                or file["version"] != 1 or any(not isinstance(file[key], str) for key in FIELDS - {"version"})
                or not HEX.fullmatch(file["key_id"]) or not HEX.fullmatch(file["payload_sha256"])
                or len(file["payload"]) > ((MAX_PAYLOAD + 2) // 3) * 4 or len(file["signature"]) != 88):
            raise ThesisError(400, "invalid_market_file")
        identity = (file["scope_id"], file["publisher_id"], file["key_id"])
        policy = self.publishers.get(identity)
        if file["scope_id"] != grant.market_edition_scope_id or policy is None:
            raise ThesisError(403, "publisher_not_trusted")
        key, kinds = policy
        try:
            key.verify(b64decode(file["signature"], validate=True), _signed_metadata(file))
            raw = b64decode(file["payload"], validate=True)
            edition_id = decode_object(raw).get("edition_id")
        except (InvalidSignature, ValueError, RecursionError):
            raise ThesisError(400, "invalid_market_signature_or_file") from None
        payload = self.store._validate(edition_id, file["payload_sha256"], raw)
        if payload["kind"] not in kinds:
            raise ThesisError(403, "publisher_kind_forbidden")
        publish = {"scope_id": grant.market_edition_scope_id, "publisher_id": file["publisher_id"],
                   "kind": payload["kind"]}
        return publish, payload, raw

    def preview(self, connection, grant, target, values):
        if isinstance(values, dict) and set(values) == {"file"}:
            if not isinstance(values["file"], str):
                raise ThesisError(400, "invalid_market_file")
            values = decode_object(values["file"].encode("utf-8"))
        publish, payload, raw = self._validate(grant, values)
        with closing(self.store._connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            status, receipt = self.store._commit_rows(db, publish, payload, values["payload_sha256"], raw)
            db.rollback()
        return values, {"edition_id": receipt["edition_id"], "publisher_id": publish["publisher_id"],
                        "title": payload["report"]["title"], "trade_date": payload["trade_date"],
                        "kind": payload["kind"], "published_at": payload["published_at"],
                        "source_cutoff_at": payload["source_cutoff_at"], "key_id": values["key_id"],
                        "revision": receipt["revision"], "already_present": status == 200}

    @staticmethod
    def _result(db, grant, request_id):
        return db.execute("""SELECT e.edition_id, e.trade_date, e.kind, e.revision, r.content_hash
                            FROM web_market_import_results r JOIN editions e USING (scope_id, edition_id)
                            WHERE r.request_id=? AND r.subject=? AND r.scope_id=?""",
                          (request_id, grant.subject, grant.market_edition_scope_id)).fetchone()

    @staticmethod
    def _view(row):
        return {key: row[key] for key in ("edition_id", "trade_date", "kind", "revision")}

    def recover(self, connection, grant, target, request_id):
        with closing(self.store._connect()) as db:
            row = self._result(db, grant, request_id)
            return self._view(row) if row else None

    def apply(self, connection, grant, target, candidate, approval):
        publish, payload, raw = self._validate(grant, candidate)
        with closing(self.store._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            prior = self._result(db, grant, approval["request_id"])
            if prior is not None:
                if prior["content_hash"] != approval["content_hash"]:
                    raise IngestError(409, "review_content_changed")
                return self._view(prior)
            _, receipt = self.store._commit_rows(db, publish, payload, candidate["payload_sha256"], raw)
            db.execute("INSERT INTO web_market_import_results VALUES (?, ?, ?, ?, ?)",
                       (approval["request_id"], grant.subject, grant.market_edition_scope_id,
                        receipt["edition_id"], approval["content_hash"]))
            return self._view(receipt)
