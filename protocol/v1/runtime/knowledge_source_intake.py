"""Turn one pasted source into the existing, approval-bound Knowledge commit."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

from protocol.v1.adapters.common import PROTOCOL_VERSION, digest, timepoint
from protocol.v1.runtime.knowledge_source_evidence import SOURCE_EXCERPT, source_excerpt
from protocol.v1.runtime.native_knowledge_store import (
    KnowledgeRejected,
    NativeKnowledgeStore,
    build_knowledge_preview,
    parse_knowledge_timepoint,
    validate_mentor_links,
)


SOURCE_BODY = "pasted_source_body"
MAX_BODY = 12000
MAX_QUOTE = 2500
MAX_CANDIDATES = 8
LINK_ONLY = re.compile(r"(?:<?https?://\S+>?|\[[^\]\n]+\]\(https?://[^)\s]+\))", re.IGNORECASE)


def _newlines(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _source_identity(source: dict[str, Any], published_at: dict[str, Any] | None) -> dict[str, Any]:
    identity: dict[str, Any] = {}
    for key in ("provider_or_publisher", "speaker", "url_or_external_id"):
        if value := source.get(key):
            identity[key] = value.strip()
    if identity.get("provider_or_publisher") == "user-paste":
        del identity["provider_or_publisher"]
    if published_at is not None:
        instant = parse_knowledge_timepoint(published_at, "evidence_published_at")
        identity["published_at"] = (published_at["precision"], instant.isoformat())
    return identity


def _matching_source_bodies(
    evidence: list[dict[str, Any]], normalized_body: str, identity: dict[str, Any],
) -> list[dict[str, Any]]:
    matches = []
    for row in evidence:
        if (row["evidence_kind"] != SOURCE_BODY or not row["source"].get("document_id")
                or not isinstance(row.get("content_ref_or_value"), str)
                or _newlines(row["content_ref_or_value"]).strip() != normalized_body):
            continue
        stored_identity = _source_identity(row["source"], row.get("published_at"))
        if all(stored_identity.get(key) == value for key, value in identity.items()):
            matches.append(row)
    return matches


def prepare_pasted_knowledge_preview(
    update: dict[str, Any], store: NativeKnowledgeStore, *, allow_corrections: bool = False,
    now: datetime | None = None,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    material = update.get("source_material")
    if set(update) != {"source_material"} or not isinstance(material, dict) or set(material) - {
        "text", "source_kind", "publisher", "source_url", "speaker", "published_at", "candidates",
    }:
        raise KnowledgeRejected("knowledge_source_fields_invalid")

    raw = material.get("text", "")
    if not isinstance(raw, str) or len(raw) > MAX_BODY or "\x00" in raw:
        raise KnowledgeRejected("knowledge_source_text_invalid")
    body = _newlines(raw)
    if not body.strip() or LINK_ONLY.fullmatch(body.strip()):
        return None, {"status": "source_unavailable", "reason": "pasted_source_body_required", "claim_count": 0}

    kind = material.get("source_kind", "pasted_text")
    if kind not in ("mentor_note", "article", "pasted_text"):
        raise KnowledgeRejected("knowledge_source_kind_invalid")
    for field in ("publisher", "speaker"):
        if field in material and (
            not isinstance(material[field], str) or not material[field].strip() or len(material[field]) > 256
        ):
            raise KnowledgeRejected(f"knowledge_source_{field}_invalid")
    source = {"source_type": kind, "provider_or_publisher": material.get("publisher", "user-paste").strip()}
    if "speaker" in material:
        source["speaker"] = material["speaker"].strip()
    if "source_url" in material:
        value = material["source_url"]
        try:
            url = urlsplit(value) if isinstance(value, str) and len(value) <= 2048 and not any(ch.isspace() for ch in value) else None
            if (url is None or url.scheme not in {"https", "http"} or not url.hostname
                    or url.username is not None or url.password is not None):
                raise ValueError
        except ValueError:
            raise KnowledgeRejected("knowledge_source_url_invalid") from None
        source["url_or_external_id"] = value

    overlay = store.overlay() or {}
    stored_evidence = overlay.get("evidence", [])
    evidence_by_id = {row["evidence_id"]: row for row in stored_evidence}
    claims_by_id = {row["claim_id"]: row for row in overlay.get("claims", [])}
    base_generation = overlay.get("knowledge_generation", {}).get("generation_id")
    published_at = material.get("published_at")
    if "published_at" in material and published_at is None:
        raise KnowledgeRejected("evidence_published_at_invalid")
    normalized_body = body.strip()
    identity = _source_identity(source, published_at)
    matches = _matching_source_bodies(stored_evidence, normalized_body, identity)
    if len(matches) > 1:
        return None, {"status": "needs_review", "reason": "source_identity_ambiguous", "claim_count": 0}
    existing_body = matches[0] if matches else None
    if existing_body is not None:
        # Keep approved coordinates and identifiers, including pre-attribution IDs.
        source = existing_body["source"]
        source_id = source["document_id"]
        kind = source["source_type"]
        published_at = existing_body.get("published_at")
        body = _newlines(existing_body["content_ref_or_value"])
        if "candidates" not in material:
            return None, {"status": "no_changes", "reason": "source_already_registered",
                          "source_id": source_id, "claim_count": 0}
    else:
        source_hash = digest([normalized_body, identity])
        source_id = f"source:pasted:{source_hash}"
        source["document_id"] = source_id

    candidates = material.get("candidates")
    if candidates is None and "candidates" not in material:
        if len(body.strip()) > MAX_QUOTE:
            return None, {"status": "needs_review", "reason": "select_source_excerpts", "claim_count": 0}
        candidates = [{"quote": body.strip()}]
    if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_CANDIDATES:
        raise KnowledgeRejected("knowledge_source_candidates_invalid")

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    recorded_at = timepoint(now.isoformat().replace("+00:00", "Z"))
    evidence_fields = {
        "source": source, "authority_class": "user_supplied", "verification": "partial",
        "freshness": "unknown", "recorded_at": recorded_at,
        **({"published_at": published_at} if published_at is not None else {}),
    }
    evidence = {}
    if existing_body is None:
        body_id = f"evidence:pasted:{source_hash}"
        evidence[body_id] = {
            **evidence_fields, "evidence_id": body_id, "evidence_kind": SOURCE_BODY,
            "subject_refs": [], "content_ref_or_value": body, "lifecycle_scope": "context_only",
        }
    claims: list[dict[str, Any]] = []
    review: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    seen_excerpts: set[str] = set()
    corrected: set[str] = set()
    for index, candidate in enumerate(candidates, start=1):
        if not isinstance(candidate, dict) or set(candidate) - {
            "quote", "subject_refs", "conditions", "invalidation", "effective_at", "valid_until",
            "supersedes_claim_id", "horizon", "mentor_history",
        }:
            raise KnowledgeRejected("knowledge_source_candidate_fields_invalid")
        raw_quote = candidate.get("quote")
        if not isinstance(raw_quote, str) or not raw_quote.strip() or len(raw_quote) > MAX_QUOTE:
            raise KnowledgeRejected("knowledge_source_quote_invalid")
        quote = _newlines(raw_quote)
        if "horizon" in candidate and (not isinstance(candidate["horizon"], str)
                                       or not candidate["horizon"].strip() or len(candidate["horizon"]) > 256):
            raise KnowledgeRejected("knowledge_source_horizon_invalid")
        start = body.find(quote)
        end = start + len(quote)
        if start < 0 or body.find(quote, start + 1) >= 0 or quote in seen_excerpts:
            issues.append({"candidate": index, "reason": "quote_must_match_one_distinct_source_span"})
            continue
        seen_excerpts.add(quote)
        conditions = candidate.get("conditions", [])
        invalidation = candidate.get("invalidation", [])
        if any(not isinstance(values, list) or len(values) > 8 or any(
            not isinstance(value, str) or not value.strip() or _newlines(value) not in quote for value in values
        ) for values in (conditions, invalidation)):
            issues.append({"candidate": index, "reason": "conditions_must_quote_the_candidate_excerpt"})
            continue

        span_id = digest([source_id, start, end])
        claim_id = f"claim:pasted:{span_id}"
        if {"supersedes_claim_id", "mentor_history"}.intersection(candidate) and not allow_corrections:
            return None, {"status": "blocked", "reason": "knowledge_lifecycle_change_requires_review",
                          "next_tool": "preview_knowledge_update"}
        prior_id = candidate.get("supersedes_claim_id")
        registered = claims_by_id.get(claim_id)
        if registered is not None:
            if "supersedes_claim_id" in candidate and (
                not isinstance(prior_id, str) or registered.get("supersedes_claim_id") != prior_id
            ):
                issues.append({"candidate": index, "reason": "correction_requires_new_source_span"})
            elif "mentor_history" in candidate and candidate["mentor_history"] != registered.get("mentor_history"):
                if (registered["registration_state"] != "canonical" or "mentor_history" in registered
                        or any(candidate[field] != registered.get(field) for field in (
                            "subject_refs", "conditions", "invalidation", "effective_at", "valid_until", "horizon",
                        ) if field in candidate)):
                    issues.append({"candidate": index, "reason": "mentor_annotation_requires_unchanged_approved_excerpt"})
                    continue
                claim = {**registered, "mentor_history": candidate["mentor_history"]}
                excerpts = [evidence_by_id[ref] for ref in claim["evidence_refs"]]
                evidence.update({row["evidence_id"]: row for row in excerpts})
                if correction_of := claim.get("supersedes_claim_id"):
                    prior = claims_by_id[correction_of]
                    claims.append(prior)
                    for ref in prior["evidence_refs"]:
                        evidence[ref] = evidence_by_id[ref]
                claims.append(claim)
                review.append({**claim, "registration_state": "candidate", "annotation_only": True,
                               "evidence": [source_excerpt(row) for row in excerpts]})
            continue
        prior = None
        if "supersedes_claim_id" in candidate:
            prior = claims_by_id.get(prior_id) if isinstance(prior_id, str) else None
            if (prior is None or prior["registration_state"] != "canonical" or prior_id in corrected
                    or not all(evidence_by_id[ref]["evidence_kind"] == SOURCE_EXCERPT for ref in prior["evidence_refs"])):
                issues.append({"candidate": index, "reason": "correction_requires_active_pasted_claim"})
                continue
            if prior.get("speaker") and prior["speaker"].strip() != (source.get("speaker") or "").strip():
                issues.append({"candidate": index, "reason": "correction_speaker_mismatch"})
                continue

        excerpt_id = f"evidence:excerpt:{span_id}"
        subjects = candidate.get("subject_refs", [])
        if not isinstance(subjects, list) or len(subjects) > 12 or any(
            not isinstance(value, str) or not value.strip() or len(value) > 256 for value in subjects
        ):
            raise KnowledgeRejected("knowledge_source_subject_refs_invalid")
        first_line = body.count("\n", 0, start) + 1
        last_line = body.count("\n", 0, end - 1) + 1
        excerpt = {
            **evidence_fields, "evidence_id": excerpt_id, "evidence_kind": SOURCE_EXCERPT,
            "subject_refs": subjects, "content_ref_or_value": quote, "lifecycle_scope": "canonical",
            "source_locator": f"lines {first_line}-{last_line}, chars [{start},{end})",
        }
        evidence[excerpt_id] = excerpt
        claim = {
            "claim_id": claim_id, "statement": quote, "subject_refs": subjects,
            "speaker": source.get("speaker"), "claim_type": kind,
            "conditions": conditions, "invalidation": invalidation,
            "evidence_refs": [excerpt_id], "derivation_type": "direct_statement",
            "registration_state": "canonical", "provenance_verification": "partial",
            "semantic_fidelity": "direct",
            "truth_status": "attributed_opinion" if kind == "mentor_note" and source.get("speaker") else "unknown",
            "applicability_status": "conditional" if conditions else "unresolved",
            **{key: candidate[key] for key in ("effective_at", "valid_until", "horizon", "mentor_history") if key in candidate},
        }
        candidate_review = {**claim, "registration_state": "candidate", "evidence": [source_excerpt(excerpt)]}
        if prior is not None:
            corrected.add(prior_id)
            for ref in prior["evidence_refs"]:
                evidence[ref] = evidence_by_id[ref]
            claims.append({**prior, "registration_state": "superseded"})
            claim["supersedes_claim_id"] = prior_id
            candidate_review.update({"supersedes_claim_id": prior_id, "prior_revision": {
                "claim_id": prior_id, "statement": prior["statement"], "conditions": prior["conditions"],
                "evidence": [source_excerpt(evidence[ref]) for ref in prior["evidence_refs"]],
            }})
        claims.append(claim)
        review.append(candidate_review)

    if issues:
        return None, {"status": "needs_review", "issues": issues, "claim_count": 0}
    if not review:
        return None, {"status": "no_changes", "reason": "source_already_registered",
                      "source_id": source_id, "claim_count": 0}
    claim_ids = sorted(row["claim_id"] for row in review)
    annotations = sorted(row["claim_id"] for row in review if row.get("annotation_only"))
    generation_hash = digest([source_id, claim_ids, annotations] if annotations else [source_id, claim_ids])
    request = {
        "protocol_version": PROTOCOL_VERSION, "request_type": "knowledge.commit",
        "generation_id": f"knowledge-generation:pasted:{generation_hash}", "generated_at": recorded_at,
        "current_state": {}, "evidence": list(evidence.values()), "claims": claims,
    }
    preview = build_knowledge_preview(
        request, base_generation_id=base_generation, now=now, allow_corrections=allow_corrections,
    )
    if any("mentor_history" in row for row in claims):
        validate_mentor_links(request, claims_by_id, evidence_by_id)
    metadata = {"publisher": source.get("provider_or_publisher") != "user-paste",
                "speaker": source.get("speaker"), "published_at": published_at}
    return preview, {
        "source_id": source_id, "claim_count": len(review), "superseded_claim_count": len(corrected),
        "candidates": review,
        "unconfirmed": [field for field, known in metadata.items() if not known] + ["external_source_verification"],
    }
