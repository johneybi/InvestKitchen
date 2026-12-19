from __future__ import annotations

import json
import os
import re
import uuid
from copy import deepcopy
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from protocol.v1.runtime.journal_lock import journal_lock, replace_with_appended_row
from protocol.v1.runtime.knowledge_search import APPLICABILITY_STATUSES, known_by
from protocol.v1.runtime.mentor_history import (
    FOLLOW_UPS, SOURCE_EXCERPT, TRANSITIONS, event_kind, history_metadata, previous_id, speaker_status, t25_excerpt,
)

from protocol.v1.adapters.common import PROTOCOL_VERSION, canonical_json, digest, timepoint
from protocol.v1.runtime.native_write_store import ApplyRejected, ApplyValidation, validate_apply


_EVIDENCE_AUTHORITY = {
    "primary", "transcript", "official", "secondary", "user_supplied",
    "derived", "model_generated", "unverified",
}
_EVIDENCE_VERIFICATION = {"verified", "partial", "unverified", "conflicted", "workflow_verified"}
_FRESHNESS = {"current", "recent", "stale", "historical", "unknown"}
_DERIVATION = {"direct_statement", "paraphrase", "inference", "derived", "unknown"}
_REGISTRATION = {"candidate", "canonical", "rejected", "superseded"}
_PROVENANCE = {"verified", "partial", "unverified", "conflicted"}
_FIDELITY = {"direct", "faithful_paraphrase", "inference", "unknown"}
_TRUTH = {"observed_fact", "attributed_opinion", "estimate", "hypothesis", "contradicted", "unknown"}
_CONFIDENCE = {"low", "medium", "high", "unknown"}
_PRECISION = {"source_exact", "date_only", "session", "inferred", "unknown"}
MAX_GENERATION_CONTENT_BYTES = 65536


class KnowledgeRejected(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class KnowledgeStoreCorrupt(RuntimeError):
    pass


class KnowledgeStoreConflict(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _identifier(value: Any, label: str) -> str:
    if not _nonempty(value) or len(value) > 256:
        raise KnowledgeRejected(f"{label}_invalid")
    return str(value)


def parse_knowledge_timepoint(value: Any, label: str) -> datetime:
    if not isinstance(value, dict) or set(value) - {"value", "precision", "inference_basis"}:
        raise KnowledgeRejected(f"{label}_invalid")
    raw = value.get("value")
    precision = value.get("precision")
    if not _nonempty(raw) or precision not in _PRECISION:
        raise KnowledgeRejected(f"{label}_invalid")
    if precision in {"session", "inferred"} and not _nonempty(value.get("inference_basis")):
        raise KnowledgeRejected(f"{label}_invalid")
    if precision not in {"session", "inferred"} and "inference_basis" in value:
        raise KnowledgeRejected(f"{label}_invalid")
    try:
        if "T" in raw:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError
            return parsed.astimezone(timezone.utc)
        parsed_date = date.fromisoformat(raw)
        return datetime.combine(parsed_date, time.min, tzinfo=timezone.utc)
    except ValueError as exc:
        raise KnowledgeRejected(f"{label}_invalid") from exc


def _strings(value: Any, label: str) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise KnowledgeRejected(f"{label}_invalid")
    return value


def _validate_source(source: Any) -> None:
    fields = {"source_type", "provider_or_publisher", "speaker", "document_id", "url_or_external_id"}
    if not isinstance(source, dict) or set(source) - fields:
        raise KnowledgeRejected("evidence_source_invalid")
    if not _nonempty(source.get("source_type")) or not _nonempty(source.get("provider_or_publisher")):
        raise KnowledgeRejected("evidence_source_invalid")
    for key in ("speaker", "document_id", "url_or_external_id"):
        if key in source and source[key] is not None and not _nonempty(source[key]):
            raise KnowledgeRejected("evidence_source_invalid")


def _validate_evidence(row: Any) -> str:
    required = {
        "evidence_id", "evidence_kind", "subject_refs", "source", "authority_class",
        "verification", "freshness", "recorded_at",
    }
    allowed = required | {
        "source_locator", "content_ref_or_value", "published_at", "effective_at", "observed_at",
        "retrieved_at", "content_hash", "lifecycle_scope", "context_id",
    }
    if not isinstance(row, dict) or required - set(row) or set(row) - allowed:
        raise KnowledgeRejected("evidence_fields_invalid")
    evidence_id = _identifier(row.get("evidence_id"), "evidence_identity")
    if not _nonempty(row.get("evidence_kind")):
        raise KnowledgeRejected("evidence_identity_invalid")
    _strings(row.get("subject_refs"), "evidence_subject_refs")
    _validate_source(row.get("source"))
    if row.get("authority_class") not in _EVIDENCE_AUTHORITY:
        raise KnowledgeRejected("evidence_authority_invalid")
    if row.get("verification") not in _EVIDENCE_VERIFICATION:
        raise KnowledgeRejected("evidence_verification_invalid")
    if row.get("freshness") not in _FRESHNESS:
        raise KnowledgeRejected("evidence_freshness_invalid")
    recorded = parse_knowledge_timepoint(row.get("recorded_at"), "evidence_recorded_at")
    for key in ("published_at", "effective_at", "observed_at", "retrieved_at"):
        if key in row:
            parse_knowledge_timepoint(row[key], f"evidence_{key}")
    retrieved = parse_knowledge_timepoint(row["retrieved_at"], "evidence_retrieved_at") if "retrieved_at" in row else None
    if retrieved is not None and recorded < retrieved:
        raise KnowledgeRejected("evidence_recorded_before_retrieved")
    content_hash = row.get("content_hash")
    if content_hash is not None and (
        not isinstance(content_hash, str) or len(content_hash) != 64
        or any(ch not in "0123456789abcdef" for ch in content_hash)
    ):
        raise KnowledgeRejected("evidence_content_hash_invalid")
    if "lifecycle_scope" in row and row.get("lifecycle_scope") not in {"canonical", "context_only"}:
        raise KnowledgeRejected("evidence_lifecycle_invalid")
    for key in ("source_locator", "context_id"):
        if key in row and row[key] is not None and not isinstance(row[key], str):
            raise KnowledgeRejected("evidence_optional_field_invalid")
    return str(evidence_id)


def _validate_claim(row: Any, evidence_ids: set[str], *, allow_corrections: bool) -> str:
    required = {
        "claim_id", "statement", "subject_refs", "claim_type", "conditions", "invalidation",
        "evidence_refs", "derivation_type", "registration_state", "provenance_verification",
        "semantic_fidelity", "truth_status", "applicability_status",
    }
    allowed = required | {"speaker", "stance", "horizon", "effective_at", "valid_until", "confidence"}
    if allow_corrections:
        allowed.update({"supersedes_claim_id", "mentor_history"})
    if not isinstance(row, dict) or required - set(row) or set(row) - allowed:
        raise KnowledgeRejected("claim_fields_invalid")
    claim_id = _identifier(row.get("claim_id"), "claim_identity")
    if "supersedes_claim_id" in row:
        prior_id = _identifier(row["supersedes_claim_id"], "claim_supersedes_claim_id")
        if prior_id == claim_id:
            raise KnowledgeRejected("claim_cannot_supersede_itself")
    if not _nonempty(row.get("statement")) or not _nonempty(row.get("claim_type")):
        raise KnowledgeRejected("claim_identity_invalid")
    _strings(row.get("subject_refs"), "claim_subject_refs")
    _strings(row.get("conditions"), "claim_conditions")
    _strings(row.get("invalidation"), "claim_invalidation")
    refs = _strings(row.get("evidence_refs"), "claim_evidence_refs")
    for ref in refs:
        _identifier(ref, "claim_evidence_ref")
    if not refs or len(refs) != len(set(refs)) or not set(refs) <= evidence_ids:
        raise KnowledgeRejected("claim_evidence_refs_invalid")
    if row.get("derivation_type") not in _DERIVATION:
        raise KnowledgeRejected("claim_derivation_invalid")
    if row.get("registration_state") not in _REGISTRATION:
        raise KnowledgeRejected("claim_registration_invalid")
    if row.get("provenance_verification") not in _PROVENANCE:
        raise KnowledgeRejected("claim_provenance_invalid")
    if row.get("semantic_fidelity") not in _FIDELITY:
        raise KnowledgeRejected("claim_fidelity_invalid")
    if row.get("truth_status") not in _TRUTH:
        raise KnowledgeRejected("claim_truth_status_invalid")
    if row.get("applicability_status") not in APPLICABILITY_STATUSES:
        raise KnowledgeRejected("claim_applicability_invalid")
    if "confidence" in row and row.get("confidence") not in _CONFIDENCE:
        raise KnowledgeRejected("claim_confidence_invalid")
    if "mentor_history" in row:
        _validate_mentor_fields(row)
    for key in ("speaker", "stance", "horizon"):
        if key in row and row[key] is not None and not isinstance(row[key], str):
            raise KnowledgeRejected("claim_optional_field_invalid")
    effective = parse_knowledge_timepoint(row["effective_at"], "claim_effective_at") if "effective_at" in row else None
    valid_until = parse_knowledge_timepoint(row["valid_until"], "claim_valid_until") if "valid_until" in row else None
    if effective is not None and valid_until is not None and valid_until < effective:
        raise KnowledgeRejected("claim_valid_until_before_effective_at")
    return str(claim_id)


def _validate_mentor_fields(claim):
    meta = claim["mentor_history"]
    if not isinstance(meta, dict) or not meta or meta.keys() - {
        "kind", "previous_claim_id", "reason", "speaker_status", "source_role", "origin_claim_id",
    }:
        raise KnowledgeRejected("knowledge_mentor_history_fields_invalid")
    kind = meta.get("kind", "statement")
    if (kind not in ("statement", *FOLLOW_UPS)
            or (kind in FOLLOW_UPS) != ("previous_claim_id" in meta)
            or (kind in FOLLOW_UPS and ("supersedes_claim_id" in claim or "reason" not in meta))
            or ("reason" in meta and kind == "statement" and "supersedes_claim_id" not in claim)):
        raise KnowledgeRejected("knowledge_mentor_event_invalid")
    if "reason" in meta and (not _nonempty(meta["reason"]) or len(meta["reason"]) > 2500
                             or meta["reason"] not in claim["statement"]):
        raise KnowledgeRejected("knowledge_mentor_reason_must_quote_excerpt")
    if (meta.get("speaker_status", "uncertain") != "uncertain"
            or meta.get("source_role", "uncertain") not in ("original", "citation", "uncertain")
            or ("origin_claim_id" in meta and meta.get("source_role") != "citation")):
        raise KnowledgeRejected("knowledge_mentor_attribution_invalid")
    for field in ("previous_claim_id", "origin_claim_id"):
        if field in meta and _identifier(meta[field], field) == claim["claim_id"]:
            raise KnowledgeRejected("knowledge_mentor_self_reference")


def validate_mentor_links(request, approved_claims, approved_evidence):
    rows = request["claims"]
    incoming_evidence = {row["evidence_id"]: row for row in request["evidence"]}
    for key, item in incoming_evidence.items():
        old_item = approved_evidence.get(key)
        if (old_item and old_item["evidence_kind"] in {SOURCE_EXCERPT, "pasted_source_body"}
                and key.startswith(("evidence:excerpt:", "evidence:pasted:")) and item != old_item):
            raise KnowledgeRejected("knowledge_mentor_source_version_immutable")
    updated = {**approved_claims, **{row["claim_id"]: row for row in rows}}
    correction_targets = {row["supersedes_claim_id"] for row in rows
                          if row["registration_state"] == "canonical" and "supersedes_claim_id" in row}
    transition_targets = set()
    for claim in updated.values():
        if claim["registration_state"] in {"canonical", "superseded"} and event_kind(claim) in TRANSITIONS:
            target = previous_id(claim)
            if target in transition_targets and any(previous_id(row) == target for row in rows):
                raise KnowledgeRejected("knowledge_mentor_transition_conflict")
            transition_targets.add(target)

    for claim in rows:
        old = approved_claims.get(claim["claim_id"])
        meta = history_metadata(claim)
        if old and (meta or history_metadata(old) or t25_excerpt(old, approved_evidence)):
            mutable = {"mentor_history", "registration_state"}
            if ({key: value for key, value in claim.items() if key not in mutable}
                    != {key: value for key, value in old.items() if key not in mutable}
                    or (history_metadata(old) and meta != history_metadata(old))
                    or (claim["registration_state"] != old["registration_state"] and not (
                        old["registration_state"] == "canonical" and claim["registration_state"] == "superseded"
                        and claim["claim_id"] in correction_targets
                    ))):
                raise KnowledgeRejected("knowledge_mentor_history_immutable")
        if not meta:
            continue
        if t25_excerpt(claim, incoming_evidence) is None:
            raise KnowledgeRejected("knowledge_mentor_excerpt_required")
        for field in ("previous_claim_id", "origin_claim_id"):
            if field not in meta:
                continue
            target = approved_claims.get(meta[field])
            if (target is None or target["registration_state"] not in {"canonical", "superseded"}
                    or t25_excerpt(target, approved_evidence) is None):
                raise KnowledgeRejected("knowledge_mentor_reference_requires_approved_excerpt")
            if field == "previous_claim_id" and meta["kind"] in TRANSITIONS and (
                speaker_status(claim) != "attributed" or speaker_status(target) != "attributed"
                or claim["speaker"] != target["speaker"]
                or not set(claim["subject_refs"]).intersection(target["subject_refs"])
                or event_kind(target) in {"outcome_evaluation", "withdrawal"}
            ):
                raise KnowledgeRejected("knowledge_mentor_view_scope_mismatch")
            seen = {claim["claim_id"]}
            key = meta[field]
            while key in updated:
                if key in seen:
                    raise KnowledgeRejected("knowledge_mentor_history_cycle")
                seen.add(key)
                other = updated[key]
                key = previous_id(other) if field == "previous_claim_id" else history_metadata(other).get(field)


def _validate_current_state(value: Any) -> dict[str, Any]:
    allowed = {
        "as_of", "valid_until", "freshness_status", "situational_usable", "market_state", "stance",
        "confidence", "summary", "action_bias", "confirmation_conditions", "invalidation_conditions",
        "outlook", "reconciliation_scope", "data_quality_notes",
    }
    if not isinstance(value, dict) or set(value) - allowed:
        raise KnowledgeRejected("current_state_fields_invalid")
    if "as_of" in value:
        parse_knowledge_timepoint(value["as_of"], "current_state_as_of")
    if "valid_until" in value:
        parse_knowledge_timepoint(value["valid_until"], "current_state_valid_until")
    if "as_of" in value and "valid_until" in value:
        if parse_knowledge_timepoint(value["valid_until"], "current_state_valid_until") < parse_knowledge_timepoint(value["as_of"], "current_state_as_of"):
            raise KnowledgeRejected("current_state_valid_until_before_as_of")
    if "freshness_status" in value and value.get("freshness_status") not in _FRESHNESS:
        raise KnowledgeRejected("current_state_freshness_invalid")
    if "confidence" in value and value.get("confidence") not in _CONFIDENCE:
        raise KnowledgeRejected("current_state_confidence_invalid")
    if "situational_usable" in value and not isinstance(value["situational_usable"], bool):
        raise KnowledgeRejected("current_state_situational_usable_invalid")
    for key in ("market_state", "stance", "summary", "reconciliation_scope"):
        if key in value and value[key] is not None and not isinstance(value[key], str):
            raise KnowledgeRejected("current_state_value_invalid")
    for key in ("action_bias", "confirmation_conditions", "invalidation_conditions", "data_quality_notes"):
        if key in value:
            _strings(value[key], f"current_state_{key}")
    if "outlook" in value and (
        not isinstance(value["outlook"], list) or any(not isinstance(row, dict) for row in value["outlook"])
    ):
        raise KnowledgeRejected("current_state_outlook_invalid")
    return dict(value)


def validate_knowledge_request(request: Any, *, allow_corrections: bool = False) -> dict[str, Any]:
    required = {
        "protocol_version", "request_type", "generation_id", "generated_at", "current_state", "evidence", "claims",
    }
    if not isinstance(request, dict) or set(request) != required:
        raise KnowledgeRejected("knowledge_request_fields_invalid")
    if request.get("protocol_version") != PROTOCOL_VERSION or request.get("request_type") != "knowledge.commit":
        raise KnowledgeRejected("knowledge_request_version_invalid")
    _identifier(request.get("generation_id"), "knowledge_generation_id")
    parse_knowledge_timepoint(request.get("generated_at"), "knowledge_generated_at")
    evidence = request.get("evidence")
    claims = request.get("claims")
    if not isinstance(evidence, list) or not isinstance(claims, list):
        raise KnowledgeRejected("knowledge_records_invalid")
    evidence_ids = [_validate_evidence(row) for row in evidence]
    if len(evidence_ids) != len(set(evidence_ids)):
        raise KnowledgeRejected("knowledge_duplicate_evidence_id")
    claim_ids = [_validate_claim(row, set(evidence_ids), allow_corrections=allow_corrections) for row in claims]
    if len(claim_ids) != len(set(claim_ids)):
        raise KnowledgeRejected("knowledge_duplicate_claim_id")
    superseded_ids = {row["claim_id"] for row in claims if row["registration_state"] == "superseded"}
    if any(row["registration_state"] == "canonical" and "supersedes_claim_id" in row
           and row["supersedes_claim_id"] not in superseded_ids for row in claims):
        raise KnowledgeRejected("knowledge_correction_missing_superseded_claim")
    _validate_current_state(request.get("current_state"))
    return request


def build_knowledge_preview(
    request: dict[str, Any],
    *,
    base_generation_id: str | None,
    now: datetime | None = None,
    ttl_seconds: int = 600,
    allow_corrections: bool = False,
) -> dict[str, Any]:
    validate_knowledge_request(request, allow_corrections=allow_corrections)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if ttl_seconds < 1 or ttl_seconds > 900:
        raise KnowledgeRejected("knowledge_preview_ttl_invalid")
    operation_id = f"operation:{uuid.uuid4().hex}"
    target = {"generation_id": request["generation_id"]}
    payload_digest = digest(request)
    return {
        "protocol_version": PROTOCOL_VERSION,
        "resource_type": "knowledge",
        "operation": {
            "operation_id": operation_id,
            "request_id": f"request:{uuid.uuid4().hex}",
            "idempotency_key": f"knowledge:{request['generation_id']}",
            "actor": "web-gpt",
            "action": "knowledge.commit",
            "target": target,
            "requested_at": timepoint(current.isoformat().replace("+00:00", "Z")),
            "state": "awaiting_approval",
        },
        "preview": {
            "preview_id": f"preview:{uuid.uuid4().hex}",
            "operation_id": operation_id,
            "action": "knowledge.commit",
            "target": target,
            "base_version": base_generation_id,
            "canonical_payload": dict(request),
            "payload_digest": payload_digest,
            "expected_effect": "Append one validated native Knowledge generation for advisory reads.",
            "warnings": ["This updates Knowledge context only; it does not create a Decision or Transaction."],
            "generated_at": timepoint(current.isoformat().replace("+00:00", "Z")),
            "expires_at": timepoint((current + timedelta(seconds=ttl_seconds)).isoformat().replace("+00:00", "Z")),
        },
        "approval_required": True,
        "approval": None,
        "apply_state": "not_applied",
    }


def _historical_records(
    request: dict[str, Any], cutoff: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    def evidence_known(row: dict[str, Any]) -> bool:
        return all(
            known_by(row[field], cutoff) for field in
            ("recorded_at", "published_at", "retrieved_at", "observed_at", "effective_at") if field in row
        )

    evidence = {row["evidence_id"]: row for row in request["evidence"] if evidence_known(row)}
    claims = {row["claim_id"]: row for row in request["claims"]}
    visible = {
        claim_id for claim_id, row in claims.items()
        if all(ref in evidence for ref in row["evidence_refs"])
        and ("effective_at" not in row or known_by(row["effective_at"], cutoff))
    }

    # A correction and its corresponding state transition become visible together.
    # Only the generation that introduced the pair is evaluated here.
    pairs = [(claim_id, row["supersedes_claim_id"]) for claim_id, row in claims.items()
             if row.get("supersedes_claim_id") in claims]
    deferred_evidence = set()
    while True:
        deferred = {claim_id for pair in pairs if set(pair) - visible for claim_id in pair}
        deferred_evidence.update(ref for claim_id in deferred for ref in claims[claim_id]["evidence_refs"])
        remaining = {claim_id for claim_id in visible if not deferred_evidence.intersection(claims[claim_id]["evidence_refs"])}
        if remaining == visible:
            break
        visible = remaining
    return (
        [row for ref, row in evidence.items() if ref not in deferred_evidence],
        [row for claim_id, row in claims.items() if claim_id in visible],
    )


class NativeKnowledgeStore:
    """Small append-only native Knowledge overlay for personal advisory context."""

    def __init__(self, root: Path, *, read_only: bool = False) -> None:
        self.read_only = read_only
        self.root = root.resolve()
        self.journal_path = self.root / "knowledge-journal.jsonl"
        self.lock_path = self.root / ".knowledge-journal.lock"

    @contextmanager
    def _locked(self, *, exclusive: bool) -> Iterator[None]:
        with journal_lock(self.root, self.lock_path, exclusive=exclusive,
                          read_only=self.read_only):
            yield

    def _read_unlocked(self) -> list[dict[str, Any]]:
        if not self.journal_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.journal_path.open("r", encoding="utf-8") as handle:
            for line_number, raw in enumerate(handle, start=1):
                if not raw.strip():
                    continue
                try:
                    row = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise KnowledgeStoreCorrupt(f"invalid knowledge journal line {line_number}") from exc
                if not isinstance(row, dict) or row.get("journal_version") != 1:
                    raise KnowledgeStoreCorrupt(f"invalid knowledge journal line {line_number}")
                request = row.get("request")
                try:
                    validate_knowledge_request(request, allow_corrections=True)
                except KnowledgeRejected as exc:
                    raise KnowledgeStoreCorrupt(f"invalid knowledge request at line {line_number}") from exc
                if row.get("payload_digest") != digest(request) or row.get("generation_id") != request.get("generation_id"):
                    raise KnowledgeStoreCorrupt(f"knowledge digest mismatch at line {line_number}")
                rows.append(row)
        return rows

    def read_journal(self) -> list[dict[str, Any]]:
        with self._locked(exclusive=False):
            return self._read_unlocked()

    def latest_generation_id(self) -> str | None:
        rows = self.read_journal()
        return str(rows[-1]["generation_id"]) if rows else None

    def get_generation(self, generation_id: str, *, expected_payload_digest: str | None = None,
                       include_content: bool = True) -> dict[str, Any]:
        """Observe one committed generation, never infer that an absent write failed.

        Return a curated domain projection, not journal rows or approval evidence.
        No pending-preview state is needed, so this works after process restart.
        """
        _identifier(generation_id, "generation_id")
        if (expected_payload_digest is not None and
                (not isinstance(expected_payload_digest, str)
                 or re.fullmatch(r"[0-9a-f]{64}", expected_payload_digest) is None)):
            raise KnowledgeRejected("expected_payload_digest_invalid")
        if not isinstance(include_content, bool):
            raise KnowledgeRejected("include_content_invalid")
        rows = self.read_journal()
        row = next((item for item in rows if item["generation_id"] == generation_id), None)
        result = {
            "protocol_version": PROTOCOL_VERSION,
            "status": "ok",
            "generation_id": generation_id,
            "observed_at": timepoint(),
            "store_scope": "native_knowledge",
            "commit_status": "committed" if row is not None else "not_observed",
            "payload_digest": row["payload_digest"] if row is not None else None,
            "expected_payload_matches": (row["payload_digest"] == expected_payload_digest
                                         if row is not None and expected_payload_digest is not None else None),
            "committed_at": deepcopy(row["committed_at"]) if row is not None else None,
            "is_latest": row is not None and rows[-1]["generation_id"] == generation_id,
            "retry_apply_safe": False,
            "content": None,
            "content_status": "not_requested" if not include_content else "not_observed",
            "max_content_bytes": MAX_GENERATION_CONTENT_BYTES,
            "verification": {"commit_and_payload_digest": row is not None,
                             "source_truth_verified": False, "semantic_fidelity_verified": False},
        }
        if row is not None and include_content:
            if len(canonical_json(row["request"]).encode("utf-8")) > MAX_GENERATION_CONTENT_BYTES:
                result["content_status"] = "omitted_size_limit"
            else:
                result["content"] = deepcopy(row["request"])
                result["content_status"] = "complete"
        if result["expected_payload_matches"] is False:
            result["next_action"] = "resolve_payload_conflict_do_not_reapply"
        elif row is not None:
            result["next_action"] = "read_record_do_not_reapply"
        else:
            result["next_action"] = "recheck_or_reconcile_unknown_outcome_do_not_reapply"
        return result

    def has_generations(self) -> bool:
        return bool(self.read_journal())

    def overlay(self, *, as_of: datetime | None = None) -> dict[str, Any] | None:
        rows = self.read_journal()
        evidence: dict[str, dict[str, Any]] = {}
        claims: dict[str, dict[str, Any]] = {}
        current_state: dict[str, Any] = {}
        latest = None
        for row in rows:
            request = row["request"]
            visible_evidence, visible_claims = request["evidence"], request["claims"]
            if as_of is not None:
                # Approval appends against the preceding generation. Keep the causal
                # prefix even if the wall clock moved backwards between commits.
                if not known_by(row.get("committed_at"), as_of):
                    break
                if not known_by(request["generated_at"], as_of):
                    continue
                visible_evidence, visible_claims = _historical_records(request, as_of)
            for item in visible_evidence:
                evidence[str(item["evidence_id"])] = dict(item)
            for item in visible_claims:
                claims[str(item["claim_id"])] = dict(item)
            state = request["current_state"]
            if as_of is not None and (
                len(visible_evidence) != len(request["evidence"]) or len(visible_claims) != len(request["claims"])
                or ("as_of" in state and not known_by(state["as_of"], as_of))
            ):
                continue
            current_state.update(state)
            latest = row
        if latest is None and not claims:
            return None
        return {
            "generated_at": latest["request"]["generated_at"] if latest else None,
            "knowledge_generation": {
                "generation_id": latest["generation_id"],
                "commit_status": "committed",
                "committed_at": latest["committed_at"],
                "registry_or_input_digest": latest["payload_digest"],
                "artifact_refs": [],
            } if latest else {},
            "evidence": list(evidence.values()),
            "claims": list(claims.values()),
            "current_state": current_state,
        }

    def commit(
        self,
        *,
        preview: dict[str, Any],
        validation: ApplyValidation,
        committed_at: datetime,
        allow_corrections: bool = False,
    ) -> dict[str, Any]:
        if self.read_only:
            raise PermissionError("Read-only journal cannot be changed")
        mutation = preview.get("preview") if isinstance(preview, dict) else None
        if not isinstance(mutation, dict) or preview.get("resource_type") != "knowledge":
            raise KnowledgeRejected("knowledge_preview_invalid")
        request = mutation.get("canonical_payload")
        validate_knowledge_request(request, allow_corrections=allow_corrections)
        payload_digest = digest(request)
        if mutation.get("payload_digest") != payload_digest:
            raise KnowledgeRejected("knowledge_payload_digest_invalid")
        generation_id = str(request["generation_id"])
        with self._locked(exclusive=True):
            rows = self._read_unlocked()
            for row in rows:
                if row.get("generation_id") != generation_id:
                    continue
                if row.get("payload_digest") != payload_digest:
                    raise KnowledgeStoreConflict("knowledge_generation_conflict")
                return {
                    "protocol_version": PROTOCOL_VERSION,
                    "generation_id": generation_id,
                    "payload_digest": payload_digest,
                    "committed_at": row["committed_at"],
                    "evidence_count": len(request["evidence"]),
                    "claim_count": len(request["claims"]),
                    "replayed": True,
                }
            current_generation = str(rows[-1]["generation_id"]) if rows else None
            if mutation.get("base_version") != current_generation:
                raise KnowledgeStoreConflict("knowledge_base_version_conflict")
            validate_mentor_links(
                request,
                {claim["claim_id"]: claim for row in rows for claim in row["request"]["claims"]},
                {item["evidence_id"]: item for row in rows for item in row["request"]["evidence"]},
            )
            committed_tp = timepoint(committed_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
            entry = {
                "journal_version": 1,
                "event_type": "knowledge_generation_committed",
                "generation_id": generation_id,
                "payload_digest": payload_digest,
                "request": request,
                "approval_verification_ref": validation.approval_verification_ref,
                "committed_at": committed_tp,
            }
            encoded = (canonical_json(entry) + "\n").encode("utf-8")
            if os.name == "nt":
                replace_with_appended_row(self.journal_path, encoded)
            else:
                fd = os.open(self.journal_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
                try:
                    os.write(fd, encoded)
                    os.fsync(fd)
                finally:
                    os.close(fd)
        return {
            "protocol_version": PROTOCOL_VERSION,
            "generation_id": generation_id,
            "payload_digest": payload_digest,
            "committed_at": committed_tp,
            "evidence_count": len(request["evidence"]),
            "claim_count": len(request["claims"]),
            "replayed": False,
        }


def apply_knowledge_commit(
    preview: dict[str, Any],
    approval: dict[str, Any],
    *,
    principal: dict[str, Any],
    grant: dict[str, Any],
    approval_verifier,
    store: NativeKnowledgeStore,
    now: datetime | None = None,
    allow_corrections: bool = False,
) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    if preview.get("resource_type") != "knowledge":
        raise ApplyRejected("unsupported_resource_type")
    validation = validate_apply(
        preview,
        approval,
        principal=principal,
        grant=grant,
        approval_verifier=approval_verifier,
        now=current,
        current_base_version=store.latest_generation_id(),
    )
    if not validation.allowed:
        raise ApplyRejected(validation.reason_code)
    return store.commit(
        preview=preview, validation=validation, committed_at=current, allow_corrections=allow_corrections,
    )
