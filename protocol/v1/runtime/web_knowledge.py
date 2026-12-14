"""Local web source intake and thesis reviews; no HTTP or model dependency.

Handlers are internal to WebReviews, which authenticates the session and invokes
apply only after the user approves its exact, session-bound review.  Thesis and
review tables must live in the same SQLite database and transaction.
"""
from datetime import datetime, timezone
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import stat
import time

from jsonschema.exceptions import ValidationError

from protocol.v1.adapters.common import digest, timepoint
from protocol.v1.runtime.knowledge_source_intake import SOURCE_BODY, prepare_pasted_knowledge_preview
from protocol.v1.runtime.mentor_history import SOURCE_EXCERPT
from protocol.v1.runtime.native_knowledge_store import (
    KnowledgeRejected, KnowledgeStoreConflict, NativeKnowledgeStore, apply_knowledge_commit,
)
from protocol.v1.runtime.native_write_store import ApplyRejected
from protocol.v1.runtime.research_thesis_store import ThesisError, require_id, token_matches


def _now(clock):
    return datetime.fromtimestamp(clock(), timezone.utc)


def _permission(grant, name):
    if (not isinstance(getattr(grant, "subject", None), str) or not grant.subject.strip()
            or name not in getattr(grant, "permissions", ())):
        raise ThesisError(403, "forbidden")


def _approval(db, grant, domain, target, candidate, approval, clock):
    """Check the coordinator's pending record in its active write transaction."""
    if not isinstance(approval, dict) or approval.get("subject") != grant.subject:
        raise ThesisError(403, "approval_unverified")
    row = db.execute("SELECT * FROM web_reviews WHERE request_id=?", (approval.get("request_id"),)).fetchone()
    if (row is None or row["status"] != "pending" or row["subject"] != grant.subject
            or row["domain"] != domain or row["target"] != target
            or row["session_key"] != approval.get("session_key")
            or not token_matches(approval.get("content_hash"), row["content_hash"])
            or row["expires_at"] <= clock() or json.loads(row["candidate"]) != candidate):
        raise ThesisError(403, "approval_unverified")
    return row


class KnowledgeSourceHandler:
    """One journal per authenticated subject; returned source versions are excerpt IDs."""

    def __init__(self, root, *, clock=time.time):
        self.root = Path(root).resolve()
        self.clock = clock

    def _store(self, grant):
        key = sha256(grant.subject.encode("utf-8")).hexdigest()
        path = self.root / key
        try:
            info = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ThesisError(503, "knowledge_unavailable")
        return NativeKnowledgeStore(path)

    @staticmethod
    def authorize(grant, target):
        _permission(grant, "knowledge.read")
        if target != "":
            raise ThesisError(403, "forbidden")

    def _write(self, grant, target):
        self.authorize(grant, target)
        _permission(grant, "knowledge.write")

    def _sources(self, grant):
        self.authorize(grant, "")
        sources = {}
        for entry in self._store(grant).read_journal():
            for evidence in entry["request"]["evidence"]:
                source = evidence.get("source", {})
                source_id = source.get("document_id")
                if not source_id:
                    continue
                if evidence["evidence_kind"] == SOURCE_BODY:
                    sources.setdefault(source_id, {"source_id": source_id, "source": source,
                        "text": evidence["content_ref_or_value"], "excerpts": []})
                elif evidence["evidence_kind"] == SOURCE_EXCERPT and source_id in sources:
                    excerpts = sources[source_id]["excerpts"]
                    if not any(item["source_version"] == evidence["evidence_id"] for item in excerpts):
                        excerpts.append({"source_id": source_id, "source_version": evidence["evidence_id"],
                            "text": evidence["content_ref_or_value"], "source_locator": evidence.get("source_locator"),
                            "available_at": entry["committed_at"]["value"]})
        return sources

    def list_sources(self, grant):
        return {"items": [{"source_id": source["source_id"], "source": source["source"],
                           "excerpts": source["excerpts"]} for source in self._sources(grant).values()]}

    def source(self, grant, source_id):
        source = self._sources(grant).get(source_id)
        if source is None:
            raise ThesisError(404, "not_found")
        return source

    def preview(self, connection, grant, target, values):
        self._write(grant, target)
        if not isinstance(values, dict):
            raise ThesisError(400, "invalid_request")
        try:
            preview, display = prepare_pasted_knowledge_preview(values, self._store(grant), now=_now(self.clock))
        except KnowledgeRejected as exc:
            raise ThesisError(422, exc.code) from None
        if preview is None:
            raise ThesisError(409, "source_not_ready", review=display)
        return {"preview": preview, "source_id": display["source_id"]}, display

    @staticmethod
    def _ref(request_id):
        return "local-web-knowledge-approval:" + digest(request_id)

    def recover(self, connection, grant, target, request_id):
        self.authorize(grant, target)
        ref = self._ref(request_id)
        for row in self._store(grant).read_journal():
            if row.get("approval_verification_ref") == ref:
                body = next((e for e in row["request"]["evidence"] if e["evidence_kind"] == SOURCE_BODY), None)
                if body is None:
                    body = next((e for e in row["request"]["evidence"] if e["evidence_kind"] == SOURCE_EXCERPT), None)
                return {"source_id": body["source"]["document_id"], "generation_id": row["generation_id"]}
        return None

    def apply(self, connection, grant, target, candidate, approval):
        self._write(grant, target)
        row = _approval(connection, grant, "knowledge-source", target, candidate, approval, self.clock)
        preview = candidate["preview"]
        mutation = preview["preview"]
        now = _now(self.clock)
        expires = timepoint(datetime.fromtimestamp(row["expires_at"], timezone.utc).isoformat())
        identity = {"subject_user_id": grant.subject, "client_id": grant.client_id,
                    "credential_binding_id": approval["session_key"], "expires_at": expires}
        native_grant = {**identity, "permissions": ["knowledge.commit"]}
        receipt = {"target": mutation["target"], "preview_id": mutation["preview_id"],
                   "approved_payload_digest": mutation["payload_digest"], "base_version": mutation["base_version"],
                   "authenticated_user_id": grant.subject, "client_id": grant.client_id,
                   "approved_at": timepoint(now.isoformat()), "expires_at": expires}
        expected = digest([preview, receipt, identity, native_grant])
        ref = self._ref(approval["request_id"])

        def verify(received, principal, checked_grant):
            return {"verified": digest([preview, received, principal, checked_grant]) == expected,
                    "verification_ref": ref}

        try:
            result = apply_knowledge_commit(preview, receipt, principal=identity, grant=native_grant,
                                            approval_verifier=verify, store=self._store(grant), now=now)
        except (ApplyRejected, KnowledgeStoreConflict) as exc:
            raise ThesisError(409, exc.code) from None
        return {"source_id": candidate["source_id"], "generation_id": result["generation_id"]}


class WebThesisHandler:
    """Account-independent T31 editions, with sources resolved from authorized journals."""

    def __init__(self, store, sources):
        self.store = store
        self.sources = sources

    @staticmethod
    def initialize(connection):
        connection.execute("""CREATE TABLE IF NOT EXISTS web_thesis_conditions (
            scope TEXT NOT NULL, thesis_id TEXT NOT NULL, version INTEGER NOT NULL, condition_text TEXT NOT NULL,
            PRIMARY KEY(scope, thesis_id, version),
            FOREIGN KEY(scope, thesis_id, version) REFERENCES thesis_editions(scope, thesis_id, version)
        )""")

    @staticmethod
    def _condition(connection, scope, thesis_id, version):
        row = connection.execute("SELECT condition_text FROM web_thesis_conditions "
                                 "WHERE scope=? AND thesis_id=? AND version=?", (scope, thesis_id, version)).fetchone()
        return row[0] if row else ""

    @staticmethod
    def authorize(grant, target):
        _permission(grant, "research_thesis.read")
        _permission(grant, "knowledge.read")
        if not getattr(grant, "research_thesis_scope_id", None):
            raise ThesisError(403, "forbidden")
        try:
            require_id(target)
        except ValueError:
            raise ThesisError(404, "not_found") from None

    def _write(self, grant, target):
        self.authorize(grant, target)
        _permission(grant, "research_thesis.write")

    def _same_database(self, db):
        path = db.execute("PRAGMA database_list").fetchone()[2]
        if not path or Path(path).resolve() != self.store.database:
            raise RuntimeError("Web reviews and thesis store must share one database")

    def _request(self, grant, values):
        if (not isinstance(values, dict) or set(values) != {"base_version", "selected_groups", "changes"}
                or values["selected_groups"] != ["thesis"] or not isinstance(values["changes"], dict)
                or set(values["changes"]) != {"thesis"}):
            raise ValueError("Invalid thesis proposal")
        change = values["changes"]["thesis"]
        if (not isinstance(change, dict) or not {"record"} <= set(change) <= {"record", "condition_text"}
                or not isinstance(change["record"], dict)):
            raise ValueError("Invalid thesis proposal")
        condition = change.get("condition_text", "")
        if not isinstance(condition, str) or len(condition) > 16000 or "\x00" in condition:
            raise ValueError("Invalid condition text")
        condition.encode("utf-8")
        refs = change["record"].get("evidence_refs")
        if not isinstance(refs, list) or not 1 <= len(refs) <= 100:
            raise ValueError("Invalid source references")
        catalog = self.sources._sources(grant)
        resolved = []
        for ref in refs:
            if not isinstance(ref, dict) or set(ref) != {"source_id", "source_version"}:
                raise ValueError("Invalid source reference")
            require_id(ref["source_id"])
            require_id(ref["source_version"])
            source = catalog.get(ref["source_id"])
            match = next((item for item in source["excerpts"] if item["source_version"] == ref["source_version"]), None) if source else None
            if match is None:
                raise ThesisError(404, "source_not_found")
            resolved.append({key: match[key] for key in ("source_id", "source_version", "available_at", "text")})
        return {"base_version": values["base_version"], "selected_groups": ["thesis"],
                "changes": {"thesis": {"record": change["record"], "sources": resolved}}}

    def preview(self, connection, grant, target, values):
        self._write(grant, target)
        self._same_database(connection)
        self._check_edition(grant, self.store._edition(connection, grant.research_thesis_scope_id, target))
        try:
            request = self._request(grant, values)
            view = self.store._preview(connection, grant.research_thesis_scope_id, target, request)
        except (ValueError, ValidationError):
            raise ThesisError(422, "invalid_thesis") from None
        if view["changes"]["thesis"]["after"]["evidence"]["missing_evidence"]:
            raise ThesisError(409, "missing_evidence")
        before = view["changes"]["thesis"]["before"]
        before_text = self._condition(connection, grant.research_thesis_scope_id, target,
                                      before["thesis"]["version"]) if before else ""
        after_text = values["changes"]["thesis"].get("condition_text", "")
        display = {**view, "changes": {**view["changes"], "thesis": {
            "before": {**before, "condition_text": before_text} if before else None,
            "after": {**view["changes"]["thesis"]["after"], "condition_text": after_text}}}}
        return {"values": values, "request": request, "view": view}, display

    def apply(self, connection, grant, target, candidate, approval):
        self._write(grant, target)
        self._same_database(connection)
        _approval(connection, grant, "web-thesis", target, candidate, approval, self.store.clock)
        self._check_edition(grant, self.store._edition(connection, grant.research_thesis_scope_id, target))
        if self._request(grant, candidate["values"]) != candidate["request"]:
            raise ThesisError(409, "review_changed")
        proposal = {"scope": grant.research_thesis_scope_id, "request": candidate["request"], "view": candidate["view"]}
        session = {"subject": grant.subject, "client_id": grant.client_id}
        row = {"review_id": approval["request_id"], "content_hash": approval["content_hash"]}
        binding = "local-web-thesis-approval:" + digest([approval["request_id"], approval["content_hash"]])
        result = self.store._apply_review(connection, session, row, proposal, binding)
        connection.execute("INSERT INTO web_thesis_conditions VALUES (?, ?, ?, ?)",
                           (grant.research_thesis_scope_id, target, result["version"],
                            candidate["values"]["changes"]["thesis"].get("condition_text", "")))
        return result

    def list_theses(self, grant, *, after="", limit=100):
        self.authorize(grant, "list")
        if not isinstance(after, str) or type(limit) is not int or not 1 <= limit <= 100:
            raise ValueError("Invalid page")
        visible = []
        with closing(self.store._connect()) as db:
            rows = db.execute("""SELECT payload FROM (
                SELECT *, ROW_NUMBER() OVER (PARTITION BY thesis_id ORDER BY version DESC) AS rank
                FROM thesis_editions WHERE scope=? AND thesis_id>?
            ) WHERE rank=1 ORDER BY thesis_id""", (grant.research_thesis_scope_id, after))
            for row in rows:
                edition = json.loads(row["payload"])
                try:
                    self._check_edition(grant, edition)
                except ThesisError as exc:
                    if exc.status != 404:
                        raise
                    continue
                record = edition["thesis"]
                visible.append({key: record[key] for key in ("thesis_id", "version", "subject_id", "horizon", "as_of")})
                if len(visible) > limit:
                    break
        return {"items": visible[:limit], "next_after": visible[limit - 1]["thesis_id"] if len(visible) > limit else None}

    def _check_edition(self, grant, edition):
        if edition is None:
            return
        values = {"base_version": 0, "selected_groups": ["thesis"],
                  "changes": {"thesis": {"record": edition["thesis"]}}}
        permitted = self._request(grant, values)["changes"]["thesis"]["sources"]
        if edition["evidence"]["sources"] != permitted or edition["evidence"]["missing_evidence"]:
            raise ThesisError(404, "source_not_found")

    def detail(self, grant, thesis_id, *, version=None):
        self.authorize(grant, thesis_id)
        if version is not None and (type(version) is not int or version < 1):
            raise ValueError("Invalid thesis version")
        edition = self.store.detail(grant.research_thesis_scope_id, thesis_id, version=version, as_of=None, account_id=None)
        self._check_edition(grant, edition)
        with closing(self.store._connect()) as db:
            edition["condition_text"] = self._condition(db, grant.research_thesis_scope_id, thesis_id,
                                                        edition["thesis"]["version"])
        return edition
