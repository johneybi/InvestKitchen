"""Point-in-time history of approved T25 excerpts."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from protocol.v1.adapters.common import digest
from protocol.v1.runtime.knowledge_search import KnowledgeSearchFilters, knowledge_time_bounds, search_text
from protocol.v1.runtime.knowledge_source_evidence import SOURCE_EXCERPT
from protocol.v1.runtime.whisper_reference import TranscriptPin

if TYPE_CHECKING:
    from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore


FOLLOW_UPS = {"view_change", "withdrawal", "outcome_evaluation"}
TRANSITIONS = {"view_change": "changed", "withdrawal": "withdrawn"}


def history_metadata(claim):
    return claim.get("mentor_history", {})


def previous_id(claim):
    return claim.get("supersedes_claim_id") or history_metadata(claim).get("previous_claim_id")


def event_kind(claim):
    return "source_correction" if claim.get("supersedes_claim_id") else history_metadata(claim).get("kind", "statement")


def speaker_status(claim):
    metadata = history_metadata(claim)
    if metadata.get("speaker_status") == "uncertain" or claim.get("provenance_verification") == "conflicted":
        return "uncertain"
    return "attributed" if (claim.get("speaker") or "").strip() else "unknown"


def t25_excerpt(claim, evidence):
    refs = claim["evidence_refs"]
    if not claim["claim_id"].startswith("claim:pasted:") or len(refs) != 1:
        return None
    row = evidence.get(refs[0])
    if (row is not None and row["evidence_kind"] == SOURCE_EXCERPT
            and (row["source"].get("document_id") or "").startswith("source:pasted:")
            and row.get("source_locator") and row.get("content_ref_or_value") == claim["statement"]):
        return row
    return None


def _public_url(value):
    if value:
        try:
            url = urlsplit(value)
            if url.scheme in {"http", "https"} and url.hostname and url.username is None and url.password is None:
                return value
        except ValueError:
            pass
    return None


def _source(claim, excerpt):
    source = excerpt["source"]
    version = source["document_id"]
    publisher = source["provider_or_publisher"]
    reference = source.get("url_or_external_id")
    transcript_pin = TranscriptPin.parse(reference)
    return {
        "source_id": version,
        "version_id": version,
        "evidence_id": excerpt["evidence_id"],
        "claim_id": claim["claim_id"],
        "publisher": publisher if publisher != "user-paste" else None,
        "url": None if transcript_pin else _public_url(reference),
        **({"transcript_ref": reference} if transcript_pin else {}),
        "published_at": excerpt.get("published_at"),
        "locator": excerpt["source_locator"],
        "excerpt": excerpt["content_ref_or_value"],
        "verification": excerpt["verification"],
    }


def _chain(start, records, next_id):
    seen = set()
    key = start
    while key is not None:
        if key in seen or key not in records:
            return None
        seen.add(key)
        next_key = next_id(records[key][0])
        if next_key is None:
            return key
        key = next_key
    return None


def _origin(claim_id, records):
    def cited_by(claim):
        return history_metadata(claim).get("origin_claim_id")

    endpoint = _chain(claim_id, records, cited_by)
    if endpoint is None:
        return None
    claim, excerpt = records[endpoint]
    if history_metadata(claim).get("source_role") != "original":
        return None
    source = _source(claim, excerpt)
    if (source["publisher"] is None or
            (source["url"] is None and not source.get("transcript_ref") and not knowledge_time_bounds(source["published_at"]))
            or source["verification"] == "conflicted"):
        return None
    root = _chain(endpoint, records, lambda row: row.get("supersedes_claim_id"))
    if root is None:
        return None
    # The explicit correction links editions of this origin. Each citation still pins its own edition.
    source["source_id"] = records[root][1]["source"]["document_id"]
    return source


def _recorded_speaker_status(claim, excerpt):
    if TranscriptPin.parse(excerpt["source"].get("url_or_external_id")):
        return "uncertain" if claim.get("speaker") else "unknown"
    return speaker_status(claim)


def read_mentor_history(store: NativeKnowledgeStore, args, *, limit: int):
    cutoff = args["as_of"]
    if "T" not in cutoff:
        raise ValueError("A timestamp with a timezone is required")
    scope = KnowledgeSearchFilters.parse({key: args[key] for key in (
        "subject_ref", "as_of", "horizon", "from", "to",
    ) if key in args})
    selectors = ("claim_id", "mentor", "after")
    if any(key in args and (not args[key].strip() or len(args[key]) > 256) for key in selectors):
        raise ValueError("Invalid history selector")
    if scope.subject_ref is None and not args.get("claim_id"):
        raise ValueError("A subject or claim is required")
    overlay = store.overlay(as_of=scope.as_of) or {}
    evidence = {row["evidence_id"]: row for row in overlay.get("evidence", [])}
    records = {}
    for claim in overlay.get("claims", []):
        if claim["registration_state"] in {"canonical", "superseded"} and (excerpt := t25_excerpt(claim, evidence)):
            records[claim["claim_id"]] = claim, excerpt

    changed = {}
    for claim, _ in records.values():
        if event_kind(claim) in TRANSITIONS and previous_id(claim) in records:
            changed[previous_id(claim)] = TRANSITIONS[event_kind(claim)]

    applicable = []
    missing_time = 0
    period_scope = KnowledgeSearchFilters(subject_ref=scope.subject_ref, horizon=scope.horizon)
    mentor = search_text(args.get("mentor", ""))
    for key, (claim, excerpt) in records.items():
        if args.get("claim_id", key) != key:
            continue
        if mentor and (_recorded_speaker_status(claim, excerpt) != "attributed" or search_text(claim["speaker"]) != mentor):
            continue
        if event_kind(claim) in FOLLOW_UPS and _chain(key, records, previous_id) is None:
            continue
        event_time = claim.get("effective_at", excerpt.get("published_at"))
        row = {**claim, "effective_at": event_time}
        if not scope.matches(row):
            if (scope.start or scope.end) and knowledge_time_bounds(event_time) is None:
                if period_scope.matches(row):
                    missing_time += 1
            continue
        bounds = knowledge_time_bounds(event_time)
        applicable.append((bounds[1] if bounds else datetime.min.replace(tzinfo=timezone.utc), key, event_time))

    applicable.sort(reverse=True)
    start = 0
    if args.get("after"):
        ids = [key for _, key, _ in applicable]
        start = ids.index(args["after"]) + 1
    page = applicable[start:start + limit]
    origins = {key: _origin(key, records) for _, key, _ in applicable}
    items = []
    for _, key, event_time in page:
        claim, excerpt = records[key]
        meta = history_metadata(claim)
        predecessor = previous_id(claim)
        initial = _chain(key, records, previous_id)
        origin = origins[key]
        source = _source(claim, excerpt)
        if meta.get("source_role") == "original" and origin:
            source["source_id"] = origin["source_id"]
        kind = event_kind(claim)
        validity = knowledge_time_bounds(claim.get("valid_until"))
        has_expired = validity is not None and validity[1] < scope.as_of
        state = ("corrected" if claim["registration_state"] == "superseded" else
                 changed.get(key, "recorded" if kind == "outcome_evaluation" else
                             "withdrawn" if kind == "withdrawal" else "expired" if has_expired else "active"))
        items.append({
            "event_id": f"mentor-event:{digest(key)}", "claim_id": key, "kind": kind, "state": state,
            "initial_claim_id": initial, "previous_claim_id": predecessor if predecessor in records else None,
            "subject_refs": claim["subject_refs"], "horizon": claim.get("horizon"), "event_time": event_time,
            "valid_until": claim.get("valid_until"), "speaker": claim.get("speaker"),
            "speaker_status": _recorded_speaker_status(claim, excerpt), "statement": claim["statement"],
            "conditions": claim["conditions"], "invalidation": claim["invalidation"],
            "reason": meta.get("reason"), "source": source,
            "source_role": meta.get("source_role", "uncertain"),
            "cited_claim_id": meta.get("origin_claim_id") if meta.get("origin_claim_id") in records else None,
            "origin": origin,
        })
    return {
        "contract_version": 1, "as_of": cutoff, "items": items, "matched_count": len(applicable),
        "independent_source_count": len({origin["source_id"] for origin in origins.values() if origin}),
        "unresolved_source_count": sum(origin is None for origin in origins.values()),
        "excluded_unknown_time_count": missing_time,
        "next_after": page[-1][1] if start + limit < len(applicable) else None,
    }
