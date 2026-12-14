"""Interest links and scoped search for the local web approval service.

The approval coordinator is the trusted boundary: it authenticates the grant,
verifies the approval receipt and binds it to the stored candidate before it
calls apply in its transaction. Never expose apply directly as an HTTP route.
"""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import unicodedata

from protocol.v1.runtime.research_thesis_store import ThesisError


def _text(value, name, limit=128):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"Invalid {name}")
    value = unicodedata.normalize("NFC", value.strip())
    if any(unicodedata.category(char).startswith("C") for char in value):
        raise ValueError(f"Invalid {name}")
    return value


def _instant(value):
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError("Invalid timestamp")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Timestamp requires timezone")
    return parsed.astimezone(timezone.utc)


def _stamp(value):
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def _item(value):
    if not isinstance(value, dict) or set(value) != {"market", "symbol", "name", "theme"}:
        raise ValueError("Invalid interest item")
    market, theme = _text(value["market"], "market"), _text(value["theme"], "theme")
    if value["symbol"] == "":
        return {"market": market, "symbol": "", "name": theme, "theme": theme}
    return {"market": market, "symbol": _text(value["symbol"], "symbol"),
            "name": _text(value["name"], "name"), "theme": theme}


def edition_catalog(database, grant):
    """Project committed, grant-scoped market editions into search records."""
    if ("market_edition.read" not in getattr(grant, "permissions", ())
            or not getattr(grant, "market_edition_scope_id", None)):
        raise ThesisError(403, "forbidden")
    uri = Path(database).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        editions = connection.execute(
            "SELECT edition_id, market, accepted_at, payload FROM editions WHERE scope_id = ?",
            (grant.market_edition_scope_id,),
        ).fetchall()
    results = []
    for edition_id, market, accepted_at, encoded in editions:
        payload = json.loads(encoded)
        if payload["edition_id"] != edition_id or payload["market"] != market:
            raise ValueError("Stored edition identifiers disagree")
        as_of = _stamp(max(_instant(stamp) for stamp in
                           (accepted_at, payload["published_at"], payload["source_cutoff_at"])))
        report = payload["report"]
        for candidate in report["candidates"]:
            results.append({"type": "stock", "market": market, "id": candidate["candidate_id"],
                            "name": candidate["name"], "as_of": as_of,
                            "detail_ref": {"edition_id": edition_id}})
        for theme in report["themes"]:
            results.append({"type": "theme", "market": market, "id": theme, "name": theme,
                            "as_of": as_of, "detail_ref": {"edition_id": edition_id}})
    return results


class InterestHandler:
    """Use only with authenticated grants and the trusted approval coordinator.

    ``catalog(grant)`` returns records already filtered to that grant's market
    scope, or raises on failure. It must never return an unscoped catalog.
    Initialization runs once on the web-data connection before serving.
    """

    def __init__(self, catalog, *, clock=None):
        if not callable(catalog):
            raise ValueError("An authorized catalog callback is required")
        self.catalog = catalog
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    @staticmethod
    def initialize(connection):
        for statement in (
            "CREATE TABLE IF NOT EXISTS web_interest_versions (subject TEXT PRIMARY KEY, version INTEGER NOT NULL)",
            "CREATE TABLE IF NOT EXISTS web_interest_items (subject TEXT NOT NULL, market TEXT NOT NULL, "
            "symbol TEXT NOT NULL, theme TEXT NOT NULL, name TEXT NOT NULL, added_at TEXT NOT NULL, "
            "PRIMARY KEY(subject, market, symbol, theme))",
            "CREATE TABLE IF NOT EXISTS web_interest_requests (subject TEXT NOT NULL, request_id TEXT NOT NULL, "
            "fingerprint TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(subject, request_id))",
            "CREATE TABLE IF NOT EXISTS web_interest_history (subject TEXT NOT NULL, market TEXT NOT NULL, "
            "symbol TEXT NOT NULL, theme TEXT NOT NULL, name TEXT NOT NULL, added_at TEXT NOT NULL, removed_at TEXT)",
            "CREATE UNIQUE INDEX IF NOT EXISTS web_interest_history_active "
            "ON web_interest_history(subject, market, symbol, theme) WHERE removed_at IS NULL",
            "INSERT OR IGNORE INTO web_interest_history "
            "SELECT subject, market, symbol, theme, name, added_at, NULL FROM web_interest_items",
        ):
            connection.execute(statement)

    @staticmethod
    def authorize(grant, target):
        if (target != "" or not isinstance(getattr(grant, "subject", None), str)
                or not grant.subject.strip() or "watchlist.read" not in getattr(grant, "permissions", ())):
            raise ThesisError(403, "forbidden")

    @classmethod
    def _authorize_write(cls, grant, target):
        cls.authorize(grant, target)
        if "watchlist.update" not in grant.permissions:
            raise ThesisError(403, "forbidden")

    @staticmethod
    def _version(connection, subject):
        row = connection.execute("SELECT version FROM web_interest_versions WHERE subject = ?", (subject,)).fetchone()
        return row[0] if row else 0

    def list(self, connection, grant):
        self.authorize(grant, "")
        rows = connection.execute("SELECT market, symbol, name, theme, added_at FROM web_interest_items "
                                  "WHERE subject = ? ORDER BY theme, market, symbol", (grant.subject,)).fetchall()
        keys = ("market", "symbol", "name", "theme", "added_at")
        return {"version": self._version(connection, grant.subject),
                "items": [dict(zip(keys, row)) for row in rows]}

    def preview(self, connection, grant, target, values):
        self._authorize_write(grant, target)
        if not isinstance(values, dict) or set(values) != {"action", "base_version", "item"}:
            raise ValueError("Invalid proposal")
        action, version = values["action"], values["base_version"]
        if action not in ("add", "remove") or type(version) is not int or not 0 <= version < 2**63 - 1:
            raise ValueError("Invalid action or version")
        item = _item(values["item"])
        if self._version(connection, grant.subject) != version:
            raise ThesisError(409, "base_version_conflict")
        current = connection.execute("SELECT name, added_at FROM web_interest_items "
            "WHERE subject = ? AND market = ? AND symbol = ? AND theme = ?",
            (grant.subject, item["market"], item["symbol"], item["theme"])).fetchone()
        before = ({**item, "name": current[0], "added_at": current[1]} if current else None)
        after = (before or item) if action == "add" else None
        candidate = {"action": action, "base_version": version, "item": item}
        return candidate, {"before": before, "after": after}

    def apply(self, connection, grant, target, candidate, approval):
        # Only the common coordinator may call this, after server-side receipt
        # verification, in the transaction that records its result.
        self._authorize_write(grant, target)
        if (not isinstance(approval, dict) or approval.get("subject") != grant.subject
                or any(not isinstance(approval.get(key), str) or not approval[key]
                       for key in ("request_id", "content_hash", "session_key"))):
            raise ThesisError(403, "approval_unverified")
        request_id = _text(approval["request_id"], "request_id")
        if not isinstance(candidate, dict) or set(candidate) != {"action", "base_version", "item"}:
            raise ValueError("Invalid candidate")
        item = _item(candidate["item"])
        action, version = candidate["action"], candidate["base_version"]
        if action not in ("add", "remove") or type(version) is not int or not 0 <= version < 2**63 - 1:
            raise ValueError("Invalid candidate")
        candidate = {"action": action, "base_version": version, "item": item}
        fingerprint = hashlib.sha256(_json(candidate).encode("ascii")).hexdigest()
        prior = connection.execute("SELECT fingerprint, result FROM web_interest_requests "
                                   "WHERE subject = ? AND request_id = ?", (grant.subject, request_id)).fetchone()
        if prior:
            if prior[0] != fingerprint:
                raise ThesisError(409, "request_id_reused")
            return json.loads(prior[1])
        current = self._version(connection, grant.subject)
        if current != version:
            raise ThesisError(409, "base_version_conflict")
        key = (grant.subject, item["market"], item["symbol"], item["theme"])
        if action == "add":
            now = self.clock()
            if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("Invalid clock")
            changed = connection.execute("INSERT OR IGNORE INTO web_interest_items "
                "(subject, market, symbol, theme, name, added_at) VALUES (?, ?, ?, ?, ?, ?)",
                (*key, item["name"], _stamp(now))).rowcount == 1
            if changed:
                connection.execute("INSERT INTO web_interest_history VALUES (?, ?, ?, ?, ?, ?, NULL)",
                                   (*key, item["name"], _stamp(now)))
        else:
            changed = connection.execute("DELETE FROM web_interest_items WHERE subject = ? AND market = ? "
                                         "AND symbol = ? AND theme = ?", key).rowcount == 1
            if changed:
                connection.execute("UPDATE web_interest_history SET removed_at=MAX(added_at, ?) "
                                   "WHERE subject=? AND market=? AND symbol=? AND theme=? AND removed_at IS NULL",
                                   (_stamp(self.clock()), *key))
        new_version = current + int(changed)
        connection.execute("INSERT INTO web_interest_versions VALUES (?, ?) "
                           "ON CONFLICT(subject) DO UPDATE SET version = excluded.version", (grant.subject, new_version))
        result = {"status": "applied", "changed": changed, "version": new_version}
        connection.execute("INSERT INTO web_interest_requests VALUES (?, ?, ?, ?)",
                           (grant.subject, request_id, fingerprint, _json(result)))
        return result

    def search(self, connection, grant, *, query, kind=None, market=None, as_of=None, offset=0, limit=30):
        self.authorize(grant, "")
        query = _text(query, "query", 200).casefold()
        if kind not in (None, "stock", "theme"):
            raise ValueError("Invalid kind")
        if market is not None:
            market = _text(market, "market")
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid page")
        cutoff = _instant(as_of) if as_of is not None else None
        catalog = (self.catalog(grant) if "market_edition.read" in grant.permissions
                   and getattr(grant, "market_edition_scope_id", None) else [])
        if not isinstance(catalog, (list, tuple)):
            raise ValueError("Invalid authorized catalog")
        rows = []
        for entry in catalog:
            if not isinstance(entry, dict) or set(entry) != {"type", "market", "id", "name", "as_of", "detail_ref"}:
                raise ValueError("Invalid catalog record")
            if entry["type"] not in ("stock", "theme"):
                raise ValueError("Invalid catalog type")
            row = {key: _text(entry[key], key) for key in ("type", "market", "id", "name")}
            row["as_of"] = _stamp(_instant(entry["as_of"]))
            ref = entry["detail_ref"]
            if not isinstance(ref, dict) or set(ref) != {"edition_id"}:
                raise ValueError("Invalid catalog reference")
            row["detail_ref"] = {"edition_id": _text(ref["edition_id"], "edition_id")}
            rows.append(row)
        if cutoff is None:
            interests = self.list(connection, grant)["items"]
        else:
            at = _stamp(cutoff)
            interest_rows = connection.execute("SELECT market,symbol,theme,name,added_at FROM web_interest_history "
                                               "WHERE subject=? AND added_at<=? AND (removed_at>? OR removed_at IS NULL)",
                                               (grant.subject, at, at))
            interests = [dict(zip(("market", "symbol", "theme", "name", "added_at"), row)) for row in interest_rows]
        for item in interests:
            if item["symbol"]:
                rows.append({"type": "stock", "market": item["market"], "id": item["symbol"], "name": item["name"],
                             "as_of": item["added_at"], "detail_ref": None})
            rows.append({"type": "theme", "market": item["market"], "id": item["theme"], "name": item["theme"],
                         "as_of": item["added_at"], "detail_ref": None})
        matched = {}
        for row in rows:
            if ((kind and row["type"] != kind) or (market and row["market"] != market)
                    or (cutoff and _instant(row["as_of"]) > cutoff)
                    or not any(query in row[field].casefold() for field in ("name", "id"))):
                continue
            key = (row["type"], row["market"], row["id"])
            previous = matched.get(key)
            if previous is None or (row["detail_ref"] is not None, row["as_of"], _json(row)) > (
                    previous["detail_ref"] is not None, previous["as_of"], _json(previous)):
                matched[key] = row
        results = sorted(matched.values(), key=lambda row: (row["type"], row["name"].casefold(), row["market"], row["id"]))
        return {"items": results[offset:offset + limit], "total": len(results),
                "next_offset": offset + limit if offset + limit < len(results) else None}
