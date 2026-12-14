"""Read committed market editions. The caller supplies an already authorized scope."""

from contextlib import closing
from datetime import date, datetime
import json
import os
from pathlib import Path
import sqlite3


PAGE_BYTES = 32 * 1024
EDITION_KINDS = ("preopen", "intraday")
EDITION_FIELDS = ("edition_id", "market", "trade_date", "kind")
EDITION_COLUMNS = "edition_id, market, trade_date, kind, revision, publisher_id, accepted_at, payload"
CANDIDATE_FIELDS = ("candidate_id", "name", "status", "reason", "recheck")
SOURCE_FIELDS = ("source_id", "publisher", "title", "known_at", "excerpt", "url", "document_ref")
EDITION_TOOLS = {"get_market_edition", "get_market_candidate_evidence"}
_GRANT_FIELDS = {"instance_id", "scope_id", "permissions"}


def readonly_edition_mounts(grant: Path, database: Path) -> bool:
    try:
        return all(path.resolve() == path and os.statvfs(path.parent).f_flag & os.ST_RDONLY
                   for path in (grant, database))
    except (OSError, RuntimeError):
        return False


class MarketEditionAccess:
    """Resolve the operator's grant for the current Core instance on each read."""

    def __init__(self, grant: Path, database: Path, instance_id: str):
        self.grant = grant
        self.database = database
        self.instance_id = instance_id

    def _scope(self, path: Path, permission: str) -> str | None:
        try:
            if path.is_symlink():
                return None
            grant = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(grant, dict) or not self.instance_id
                    or set(grant) != _GRANT_FIELDS
                    or grant["instance_id"] != self.instance_id
                    or grant["permissions"] != [permission]):
                return None
            scope = grant["scope_id"]
            return scope if isinstance(scope, str) and scope.strip() else None
        except (OSError, ValueError):
            return None

    def reader(self) -> "MarketEditionReader | None":
        if self.database.is_symlink():
            return None
        scope = self._scope(self.grant, "market_edition.read")
        if scope is None:
            return None
        intraday_scope = self._scope(self.grant.with_suffix(".intraday.json"), "market_edition.intraday.read")
        return MarketEditionReader(self.database, scope_id=scope, allow_intraday=intraday_scope == scope)

    def verify_deployment(self) -> bool:
        reader = self.reader()
        if reader is None or not readonly_edition_mounts(self.grant, self.database):
            return False
        return reader.schema_readable()


def _fields(record, keys):
    return {key: record[key] for key in keys}


def _trade_date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError("trade dates must use YYYY-MM-DD")


def _instant(value):
    if not isinstance(value, str):
        raise ValueError("stored time requires an ISO string")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("stored time requires a timezone")
    return result


def _validate_page(offset, limit, maximum):
    if type(offset) is not int or offset < 0:
        raise ValueError("offset must be a non-negative integer")
    if type(limit) is not int or not 1 <= limit <= maximum:
        raise ValueError(f"limit must be between 1 and {maximum}")


def _page(header, key, rows, offset, limit):
    result = {**header, key: [], "next_offset": None}
    if len(_encoded(result)) > PAGE_BYTES:
        return {"status": "unavailable"}
    for index in range(offset, min(len(rows), offset + limit)):
        result[key].append(rows[index])
        result["next_offset"] = index + 1 if index + 1 < len(rows) else None
        if len(_encoded(result)) > PAGE_BYTES:
            result[key].pop()
            if not result[key]:
                return {"status": "unavailable"}
            result["next_offset"] = index
            # The last accepted page was measured with this same next_offset.
            break
    return result


def _encoded(page):
    return json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class MarketEditionReader:
    """The writer owns validation and recovery. Opening this reader never creates a DB."""

    def __init__(self, database: Path, *, scope_id: str, viewer_editions_url: str | None = None,
                 allow_intraday: bool = False):
        if not isinstance(scope_id, str) or not scope_id.strip():
            raise ValueError("an authorized market edition scope is required")
        self._scope = scope_id
        self._kinds = ("preopen", "intraday") if allow_intraday else ("preopen",)
        self._uri = database.resolve().as_uri() + "?mode=ro"
        self._viewer = viewer_editions_url.rstrip("/") if viewer_editions_url else None

    def _find(self, db, *, edition_id=None, stream=None, include_hash=False):
        columns = EDITION_COLUMNS + (", payload_sha256" if include_hash else "")
        query = f"SELECT {columns} FROM editions WHERE scope_id = ? AND market = 'KR'"
        if stream is None:
            kind_parameters = ", ".join("?" for _ in self._kinds)
            query += f" AND edition_id = ? AND kind IN ({kind_parameters})"
            parameters = (self._scope, edition_id, *self._kinds)
        else:
            if stream[0] != "KR" or stream[2] not in self._kinds:
                return None
            query += " AND trade_date = ? AND kind = ? ORDER BY revision DESC LIMIT 1"
            parameters = (self._scope, *stream[1:])
        row = db.execute(query, parameters).fetchone()
        if row is None:
            return None
        payload = json.loads(row["payload"])
        if any(payload[key] != row[key] for key in EDITION_FIELDS):
            raise ValueError("stored edition identifiers disagree")
        return row, payload

    def _read(self, *, edition_id=None, stream=None, comparison_trade_date=None, include_hash=False):
        with closing(sqlite3.connect(self._uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            if comparison_trade_date is not None:
                db.execute("BEGIN")
            found = self._find(db, edition_id=edition_id, stream=stream, include_hash=include_hash)
            if found is None:
                return None
            row, payload = found
            previous = None
            if comparison_trade_date is not None:
                previous = self._comparison_id(db, row, comparison_trade_date, payload["source_cutoff_at"])
            return row, payload, previous

    def select_market_edition(self, *, market, trade_date, kind=None):
        """Resolve a committed stream head without returning report contents."""
        if market != "KR" or (kind is not None and kind not in EDITION_KINDS):
            raise ValueError("Unsupported market or edition kind")
        _trade_date(trade_date)
        try:
            with closing(sqlite3.connect(self._uri, uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.execute("BEGIN")
                kinds = self._kinds if kind is None else (kind,)
                heads = [self._find(db, stream=(market, trade_date, current)) for current in kinds]
            selections = []
            for head in heads:
                if head is None:
                    continue
                row, payload = head
                selections.append({"status": "ok", **_fields(row, (*EDITION_FIELDS, "revision", "accepted_at")),
                                   **_fields(payload, ("source_cutoff_at", "published_at"))})
            if not selections:
                return {"status": "not_published", "market": market, "trade_date": trade_date, "kind": kind}
            return max(selections, key=lambda edition: (
                _instant(edition["source_cutoff_at"]),
                _instant(edition["published_at"]),
                edition["kind"] == "intraday",
            ))
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            return {"status": "unavailable"}

    def _comparison_id(self, db, row, trade_date, cutoff):
        deadline = _instant(cutoff)
        revisions = db.execute(
            "SELECT edition_id, accepted_at FROM editions WHERE scope_id = ? AND market = ? "
            "AND trade_date = ? AND kind = ? ORDER BY revision DESC",
            (self._scope, row["market"], trade_date, row["kind"]),
        )
        return next((edition_id for edition_id, accepted_at in revisions if _instant(accepted_at) <= deadline), None)

    def schema_readable(self) -> bool:
        try:
            with closing(sqlite3.connect(self._uri, uri=True)) as db:
                db.execute(f"SELECT scope_id, {EDITION_COLUMNS} FROM editions LIMIT 0")
            return True
        except sqlite3.Error:
            return False

    def _edition_header(self, row, payload):
        report, snapshot = payload["report"], payload["snapshot"]
        header = {
            "status": "ok",
            **_fields(row, (*EDITION_FIELDS, "revision", "publisher_id", "accepted_at")),
            **_fields(payload, ("parent_edition_id", "published_at", "source_cutoff_at")),
            **_fields(snapshot, ("snapshot_id", "scope", "coverage", "gaps", "screened_count")),
            **_fields(report, ("title", "summary", "themes")),
            "candidate_count": len(report["candidates"]),
        }
        if row["kind"] == "intraday" and "baseline_edition_id" in payload:
            header["baseline_edition_id"] = payload["baseline_edition_id"]
        if self._viewer is not None:
            header["edition_url"] = f"{self._viewer}/{row['edition_id']}"
        return header

    def get_market_edition(self, *, market=None, trade_date=None, kind=None,
                           edition_id=None, offset=0, limit=15, comparison_trade_date=None):
        _validate_page(offset, limit, 30)
        stream = (market, trade_date, kind)
        if edition_id is None:
            if not all(stream) or offset:
                raise ValueError("the first page requires a complete stream, later pages an edition ID")
            _trade_date(trade_date)
            if market != "KR" or kind not in self._kinds:
                raise ValueError("the market edition stream is unavailable")
        elif not edition_id or any(value is not None for value in stream):
            raise ValueError("select either a stream or an edition ID")
        if comparison_trade_date is not None:
            _trade_date(comparison_trade_date)
            if edition_id is not None or comparison_trade_date >= trade_date:
                raise ValueError("a comparison requires a stream and an earlier trading date")
        try:
            found = self._read(edition_id=edition_id, stream=stream if edition_id is None else None,
                               comparison_trade_date=comparison_trade_date)
            if found is None:
                if edition_id is None:
                    return {"status": "not_published", "market": market, "trade_date": trade_date, "kind": kind}
                return {"status": "not_found"}
            row, payload, previous = found
            header = self._edition_header(row, payload)
            candidates = [_fields(item, CANDIDATE_FIELDS) for item in payload["report"]["candidates"]]
            if comparison_trade_date is not None:
                header.update(comparison_trade_date=comparison_trade_date, previous_edition_id=previous)
            return _page(header, "candidates", candidates, offset, limit)
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            return {"status": "unavailable"}

    def get_market_edition_detail(self, *, edition_id: str) -> dict:
        """Read one committed edition with its ordered candidates and source references."""
        try:
            found = self._read(edition_id=edition_id)
            if found is None:
                return {"status": "not_found"}
            row, payload, _ = found
            candidates = []
            for item in payload["report"]["candidates"]:
                candidate = _fields(item, CANDIDATE_FIELDS)
                candidate["evidence"] = [_fields(evidence, ("type", "text", "source_ids"))
                                         for evidence in item["evidence"]]
                if "evidence_gap" in item:
                    candidate["evidence_gap"] = item["evidence_gap"]
                candidates.append(candidate)
            return {
                **self._edition_header(row, payload),
                "candidates": candidates,
                "sources": [{key: source[key] for key in SOURCE_FIELDS if key in source}
                            for source in payload["snapshot"]["sources"]],
            }
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            return {"status": "unavailable"}

    def get_original_report(self, *, edition_id: str) -> dict:
        """Return the original report text and fingerprint for one committed edition."""
        try:
            found = self._read(edition_id=edition_id, include_hash=True)
            if found is None:
                return {"status": "not_found"}
            row, payload, _ = found
            return {"status": "ok", **_fields(row, ("edition_id", "revision", "payload_sha256")),
                    "body_markdown": payload["report"]["body_markdown"]}
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            return {"status": "unavailable"}

    def get_market_candidate_evidence(self, *, edition_id, candidate_id, offset=0, limit=3):
        _validate_page(offset, limit, 8)
        if not edition_id or not candidate_id:
            raise ValueError("an edition ID and candidate ID are required")
        try:
            found = self._read(edition_id=edition_id)
            if found is None:
                return {"status": "not_found"}
            row, payload, _ = found
            candidate = next((item for item in payload["report"]["candidates"]
                              if item["candidate_id"] == candidate_id), None)
            if candidate is None:
                return {"status": "not_found"}
            snapshot = payload["snapshot"]
            sources = {
                source["source_id"]: {key: source[key] for key in SOURCE_FIELDS if key in source}
                for source in snapshot["sources"]
            }
            evidence = [{
                **_fields(item, ("type", "text")),
                "sources": [sources[key] for key in item["source_ids"]],
            } for item in candidate["evidence"]]
            header = {
                "status": "ok",
                **_fields(row, ("edition_id", "revision")),
                "snapshot_id": snapshot["snapshot_id"],
                "source_cutoff_at": payload["source_cutoff_at"],
                **_fields(candidate, ("candidate_id", "name", "reason", "recheck")),
                "candidate_status": candidate["status"],
                "evidence_total": len(evidence),
                "evidence_gap": candidate.get("evidence_gap"),
            }
            if row["kind"] == "intraday":
                header.update(baseline_edition_id=payload["baseline_edition_id"],
                              parent_edition_id=payload["parent_edition_id"])
            return _page(header, "evidence", evidence, offset, limit)
        except (sqlite3.Error, ValueError, TypeError, KeyError):
            return {"status": "unavailable"}
