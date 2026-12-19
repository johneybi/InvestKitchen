"""Versioned analysis methods grounded in point-in-time mentor history."""
from contextlib import closing
from datetime import datetime, timezone
from itertools import combinations
from typing import Annotated, Literal
from urllib.parse import urlsplit

import json
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from protocol.v1.runtime.knowledge_search import knowledge_time_bounds
from protocol.v1.runtime.mentor_history import read_mentor_history
from protocol.v1.runtime.research_thesis_store import ResearchThesisStore, ThesisError, digest, encode, timestamp
from protocol.v1.runtime.whisper_reference import TranscriptPin

ID = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1600)]
Terms = Annotated[list[Text], Field(min_length=1, max_length=20)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Scope(Contract):
    roles: Terms
    horizons: Terms
    sectors: Terms
    regimes: Terms


class Cycle(Contract):
    start: str
    end: str


class Case(Contract):
    session_id: ID
    as_of: str
    claim_id: ID
    case_event_id: ID
    subject_ref: Text
    cycle: Cycle | None = None
    kind: Literal["support", "counterexample"]
    reason: Text


class CoverageGate(Contract):
    metric: ID
    months: int = Field(ge=1, le=120)
    reason: Text


class ExceptionRule(Contract):
    flag: ID
    reason: Text


class Definition(Contract):
    title: Text
    scope: Scope
    mentor_roles: dict[Text, Terms] = Field(min_length=1, max_length=20)
    procedure: Terms
    gate: CoverageGate
    exceptions: list[ExceptionRule] = Field(max_length=20)
    cases: list[Case] = Field(min_length=3, max_length=24)


class FalsePositive(Contract):
    application_id: ID
    reason: Text


class Replacement(Contract):
    method_id: ID
    version: int = Field(ge=1, le=2**53 - 1)


class Decision(Contract):
    request_id: ID
    base_version: int = Field(ge=0, le=2**53 - 1)
    action: Literal["propose", "edit", "hold", "limit", "approve", "approve_conditional", "review", "stop", "replace"]
    reason: Text
    definition: Definition | None = None
    scope: Scope | None = None
    false_positives: list[FalsePositive] = Field(default_factory=list, max_length=20)
    replacement: Replacement | None = None


def origin_locator(source):
    pin = TranscriptPin.parse(source.get("transcript_ref"))
    if pin is not None:
        return "whisper", pin.run_id
    if source["url"]:
        parsed = urlsplit(source["url"])
        return "url", parsed.hostname, parsed.path.rstrip("/")
    return "publication", source["publisher"], (source.get("published_at") or {}).get("value")


def independent_pair(first, second):
    a, b = first["case"], second["case"]
    left, right = first["history"], second["history"]
    if (a["session_id"] == b["session_id"] or a["case_event_id"] == b["case_event_id"]
            or left["initial_claim_id"] == right["initial_claim_id"]
            or left["origin"]["source_id"] == right["origin"]["source_id"]
            or origin_locator(left["origin"]) == origin_locator(right["origin"])):
        return False
    if a["subject_ref"] not in right["subject_refs"] and b["subject_ref"] not in left["subject_refs"]:
        return True
    a_cycle, b_cycle = a["cycle"], b["cycle"]
    return bool(a_cycle and b_cycle and (
        timestamp(a_cycle["end"]) < timestamp(b_cycle["start"])
        or timestamp(b_cycle["end"]) < timestamp(a_cycle["start"])
    ))


def validate_definition(definition, lookup, cutoff):
    scope = definition.scope
    if any(len(set(terms)) != len(terms) for terms in scope.model_dump().values()):
        raise ValueError("Repeated scope value")
    if any(not set(roles) <= set(scope.roles) for roles in definition.mentor_roles.values()):
        raise ValueError("Mentor roles exceed scope")
    if len({rule.flag for rule in definition.exceptions}) != len(definition.exceptions):
        raise ValueError("Repeated exception flag")

    evidence = []
    for case in definition.cases:
        if timestamp(case.as_of) > cutoff:
            raise ValueError("Session beyond cutoff")
        rows = lookup({"as_of": case.as_of, "claim_id": case.claim_id}, limit=1)["items"]
        if not rows or rows[0]["claim_id"] != case.claim_id:
            raise ThesisError(400, "claim_unavailable")
        history = rows[0]
        if (case.subject_ref not in history["subject_refs"] or history["origin"] is None
                or history["kind"] in {"withdrawal", "outcome_evaluation"}):
            raise ThesisError(400, "unverified_case")
        if case.kind == "support" and (
            history["speaker_status"] != "attributed" or history["speaker"] not in definition.mentor_roles
            or history["state"] != "active" or history["initial_claim_id"] is None
        ):
            raise ThesisError(400, "unverified_support")
        if case.cycle:
            bounds = knowledge_time_bounds(history["origin"]["published_at"])
            if bounds is None or not (timestamp(case.cycle.start) <= timestamp(bounds[0].isoformat())
                                      <= timestamp(bounds[1].isoformat()) <= timestamp(case.cycle.end)):
                raise ThesisError(400, "unverified_cycle")
        evidence.append({"case": case.model_dump(), "history": history})

    supports = [entry for entry in evidence if entry["case"]["kind"] == "support"]
    examples = [entry for entry in evidence if entry["case"]["kind"] == "counterexample"]
    pair = next(((a, b) for a, b in combinations(supports, 2) if independent_pair(a, b)), None)
    if pair is None:
        raise ThesisError(400, "independent_sessions_required")
    if not any(example["case"]["case_event_id"] not in {entry["case"]["case_event_id"] for entry in supports}
               and example["history"]["initial_claim_id"] not in {entry["history"]["initial_claim_id"] for entry in supports}
               for example in examples):
        raise ThesisError(400, "separate_counterexample_required")
    return evidence, [row["case"]["claim_id"] for row in pair]


class AnalysisMethodStore(ResearchThesisStore):
    review_table = "method_reviews"

    def __init__(self, database, *, lookup=None, lookup_for_scope=None, clock):
        super().__init__(database, clock=clock)
        if (lookup is None) == (lookup_for_scope is None):
            raise ValueError("Configure one mentor history lookup")
        self.lookup_for_scope = lookup_for_scope if lookup_for_scope is not None else lambda scope: lookup

    def _session_key(self, token):
        return digest(["analysis_method", token])

    def initialize(self):
        with self._write() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS method_editions (
                    scope TEXT NOT NULL, method_id TEXT NOT NULL, version INTEGER NOT NULL,
                    saved_at TEXT NOT NULL, request_id TEXT NOT NULL, request_hash TEXT NOT NULL,
                    payload TEXT NOT NULL, receipt_hash TEXT NOT NULL,
                    PRIMARY KEY (scope, method_id, version), UNIQUE (scope, request_id)
                );
                CREATE TABLE IF NOT EXISTS method_reviews (
                    review_id TEXT PRIMARY KEY, session_key TEXT NOT NULL,
                    expires_at INTEGER NOT NULL, content_hash TEXT NOT NULL,
                    proposal TEXT NOT NULL, receipt_hash TEXT, result TEXT,
                    FOREIGN KEY (session_key) REFERENCES thesis_sessions ON DELETE CASCADE
                );
            """)

    @staticmethod
    def _current(db, scope, method_id, *, version=None, as_of=None):
        row = db.execute("""
            SELECT payload FROM method_editions WHERE scope = ? AND method_id = ?
            AND (? IS NULL OR version = ?) AND (? IS NULL OR saved_at <= ?)
            ORDER BY version DESC LIMIT 1
        """, (scope, method_id, version, version, as_of, as_of)).fetchone()
        return json.loads(row["payload"]) if row else None

    def method(self, scope, method_id, *, version=None, as_of=None):
        with closing(self._connect()) as db:
            record = self._current(db, scope, method_id, version=version, as_of=as_of)
        if record is None:
            raise ThesisError(404, "not_found")
        return record

    def methods(self, scope, *, as_of, after, limit):
        with closing(self._connect()) as db:
            rows = db.execute("""
                SELECT edition.payload FROM method_editions edition
                JOIN (SELECT method_id, MAX(version) AS version FROM method_editions
                      WHERE scope = ? AND saved_at <= ? AND method_id > ? GROUP BY method_id) latest
                  ON edition.method_id = latest.method_id AND edition.version = latest.version
                WHERE edition.scope = ? ORDER BY edition.method_id LIMIT ?
            """, (scope, as_of, after, scope, limit + 1)).fetchall()
        items = [json.loads(row["payload"]) for row in rows[:limit]]
        return {"contract_version": 1, "as_of": as_of, "items": items,
                "next_after": items[-1]["method_id"] if len(rows) > limit else None}

    def now(self):
        return timestamp(datetime.fromtimestamp(self.clock(), timezone.utc).isoformat())

    @staticmethod
    def _seen(db, scope, method_id, request):
        row = db.execute("SELECT * FROM method_editions WHERE scope = ? AND request_id = ?",
                         (scope, request["request_id"])).fetchone()
        if row and (row["request_hash"] != digest(request) or row["method_id"] != method_id):
            raise ThesisError(409, "request_id_conflict")
        return json.loads(row["payload"]) if row else None

    def _preview(self, db, scope, method_id, request):
        decision = Decision.model_validate(request)
        existing = self._seen(db, scope, method_id, request)
        if existing:
            return {"method_id": method_id, "base_version": decision.base_version, "proposed": existing["change"]}
        before = self._current(db, scope, method_id)
        version = before["version"] if before else 0
        if version != decision.base_version:
            raise ThesisError(409, "version_conflict", current_version=version)

        action = decision.action
        state = before["change"]["status"] if before else None
        allowed = {
            "propose": {None}, "edit": {"candidate"}, "hold": {"candidate", "review"},
            "limit": {"candidate", "approved", "conditional", "review"},
            "approve": {"candidate", "review"}, "approve_conditional": {"candidate", "review"},
            "review": {"approved", "conditional"}, "stop": {"approved", "conditional", "review"},
            "replace": {"approved", "conditional", "review", "stopped"},
        }
        if state not in allowed[action]:
            raise ThesisError(409, "invalid_transition", current_version=version)
        if ((decision.definition is not None) != (action in {"propose", "edit"})
                or (decision.scope is not None) != (action == "limit")
                or (decision.replacement is not None) != (action == "replace")
                or (decision.false_positives and action != "review")):
            raise ValueError("Fields do not match the requested action")

        if decision.definition is not None:
            evidence, pair = validate_definition(decision.definition, self.lookup_for_scope(scope), self.now())
            definition = decision.definition.model_dump()
        else:
            definition, evidence, pair = (before["change"][key] for key in ("definition", "evidence", "independent_pair"))
        if decision.scope:
            narrowed = decision.scope.model_dump()
            old = definition["scope"]
            if (any(len(set(terms)) != len(terms) or not set(terms) <= set(old[key]) for key, terms in narrowed.items())
                    or all(set(terms) == set(old[key]) for key, terms in narrowed.items())):
                raise ThesisError(400, "scope_not_narrowed")
            mentor_roles = {name: [role for role in roles if role in narrowed["roles"]]
                           for name, roles in definition["mentor_roles"].items()}
            definition = {**definition, "scope": narrowed,
                          "mentor_roles": {name: roles for name, roles in mentor_roles.items() if roles}}
            if not definition["mentor_roles"]:
                raise ThesisError(400, "scope_has_no_mentor_role")
        if decision.false_positives and len({row.application_id for row in decision.false_positives}) != len(decision.false_positives):
            raise ValueError("Duplicate false positive")
        if decision.false_positives and len(decision.false_positives) < 2:
            raise ValueError("Repeated false positives require distinct applications")
        if decision.replacement:
            pin = decision.replacement
            replacement = self._current(db, scope, pin.method_id)
            if (pin.method_id == method_id or replacement is None or replacement["version"] != pin.version
                    or replacement["change"]["status"] not in {"approved", "conditional"}):
                raise ThesisError(409, "replacement_not_active")
        status = {
            "propose": "candidate", "edit": "candidate", "hold": state,
            "limit": "conditional" if state in {"approved", "conditional"} else state,
            "approve": "approved", "approve_conditional": "conditional", "review": "review",
            "stop": "stopped", "replace": "superseded",
        }[action]
        proposed = {"status": status, "definition": definition, "evidence": evidence, "independent_pair": pair,
                    **decision.model_dump(include={"action", "reason", "replacement", "false_positives"})}
        return {"method_id": method_id, "base_version": version, "proposed": proposed}

    def _apply_review(self, db, session, row, proposal, binding):
        view, request, scope = (proposal[key] for key in ("view", "request", "scope"))
        method_id = view["method_id"]
        record = self._seen(db, scope, method_id, request)
        if record:
            return {"status": "already_applied", "method_id": method_id, "version": record["version"]}
        if digest(self._preview(db, scope, method_id, request)) != digest(view):
            raise ThesisError(409, "review_changed")
        version, saved_at = view["base_version"] + 1, self.now()
        record = {"contract_version": 1, "method_id": method_id, "version": version, "saved_at": saved_at,
                  "change": view["proposed"], "approval": {"request_id": request["request_id"],
                  "by": session["subject"], "at": saved_at, "content_hash": row["content_hash"]}}
        db.execute("INSERT INTO method_editions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (scope, method_id, version, saved_at, request["request_id"], digest(request), encode(record), binding))
        return {"status": "applied", "method_id": method_id, "version": version}


def history_lookup(store):
    def lookup(args, *, limit):
        try:
            return read_mentor_history(store, args, limit=limit)
        except OSError as exc:
            raise ThesisError(503, "mentor_history_unavailable") from exc
    return lookup
