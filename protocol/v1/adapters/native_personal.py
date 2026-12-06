from __future__ import annotations

import copy
from typing import Any

from protocol.v1.adapters.common import ADAPTER_VERSION, result_envelope, timepoint
from protocol.v1.runtime.knowledge_search import (
    KnowledgeSearchFilters, period_coverage_gaps, search_coverage_gap, search_text,
)
from protocol.v1.runtime.knowledge_source_evidence import SOURCE_EXCERPT, source_excerpt
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.personal_data_store import PersonalDataStore


def get_portfolio_state(store: PersonalDataStore, portfolio_id: str) -> dict[str, Any]:
    data = store.portfolio(portfolio_id)
    gaps = list(data.get("migration_gaps") or [])
    return result_envelope(
        capability="portfolio.state",
        producer="trademind.native.personal-data",
        status="partial" if gaps else "ok",
        data=data,
        authority="portfolio_fact",
        generated_at=data.get("generated_at") or timepoint(),
        freshness="local",
        source_mode="local_store",
        provenance=[{
            "source_type": "personal_data_bundle",
            "source_id": str(store.load_manifest().get("bundle_id") or "unknown-bundle"),
            "producer": "trademind.native.personal-data",
            "producer_version": ADAPTER_VERSION,
        }],
        warnings=[str(gap.get("reason") or "") for gap in gaps if isinstance(gap, dict)],
        gaps=gaps,
        permissions_used=["portfolio.read.positions", "portfolio.read.cash", "transaction.read", "policy.read"],
    )


def get_current_knowledge(
    store: PersonalDataStore | None,
    *,
    max_outlook: int = 20,
    native_knowledge: NativeKnowledgeStore | None = None,
) -> dict[str, Any]:
    if max_outlook < 1 or max_outlook > 100:
        raise ValueError("max_outlook must be between 1 and 100")
    overlay = native_knowledge.overlay() if native_knowledge is not None else None
    return _current_knowledge_from_overlay(store, overlay, max_outlook)


def _current_knowledge_from_overlay(
    store: PersonalDataStore | None, overlay: dict[str, Any] | None, max_outlook: int,
) -> dict[str, Any]:
    if store is None and overlay is None:
        raise ValueError("knowledge store is unavailable")
    stored = copy.deepcopy(store.knowledge_current()) if store is not None else result_envelope(
        capability="knowledge.current",
        producer="investkitchen.native.knowledge",
        status="ok",
        data={},
        authority="knowledge_claim",
        freshness="local",
        source_mode="local_store",
        permissions_used=["knowledge.read"],
    )
    data = stored.get("data") if isinstance(stored.get("data"), dict) else {}
    if overlay is not None:
        current_patch = copy.deepcopy(overlay["current_state"])
        # Keep the existing client-facing Knowledge current shape stable even
        # though native writes validate these fields as TimePoint objects.
        for key in ("as_of", "valid_until"):
            point = current_patch.get(key)
            if isinstance(point, dict) and isinstance(point.get("value"), str):
                current_patch[key] = point["value"]
        data.update(current_patch)
        data["generation"] = copy.deepcopy(overlay["knowledge_generation"])
    outlook = data.get("outlook") if isinstance(data.get("outlook"), list) else []
    truncated = len(outlook) > max_outlook
    data["outlook"] = outlook[:max_outlook]
    gaps = [
        gap for gap in stored.get("gaps") or []
        if isinstance(gap, dict) and gap.get("gap_code") != "knowledge_outlook_truncated"
    ]
    if truncated:
        gaps.append({
            "gap_code": "knowledge_outlook_truncated",
            "required_capability": "knowledge.current",
            "scope": {"returned": max_outlook, "available": len(outlook)},
            "reason": "The current Knowledge read is intentionally bounded.",
            "impact": "Additional durable outlook entries exist outside this response.",
            "recoverable": True,
        })
    status = str(stored.get("status") or "ok")
    freshness = str(stored.get("freshness") or "local")
    if overlay is not None and overlay["current_state"]:
        native_freshness = str(overlay["current_state"].get("freshness_status") or "unknown")
        freshness = native_freshness if native_freshness in {"current", "recent", "stale"} else "local"
        if native_freshness == "stale":
            status = "stale"
        elif status == "stale":
            status = "ok"
    if truncated and status == "ok":
        status = "partial"
    producer_id = "investkitchen.native.knowledge" if overlay is not None else "trademind.native.personal-data"
    provenance = list(stored.get("provenance") or [])
    if overlay is not None:
        provenance.append({
            "source_type": "native_knowledge_journal",
            "source_id": str(overlay["knowledge_generation"]["generation_id"]),
            "producer": "investkitchen.native.knowledge",
            "producer_version": ADAPTER_VERSION,
        })
    return {
        **stored,
        "producer": {"id": producer_id, "version": ADAPTER_VERSION},
        "status": status,
        "data": data,
        "gaps": gaps,
        "freshness": freshness,
        "generated_at": copy.deepcopy(overlay["generated_at"]) if overlay is not None else stored.get("generated_at") or timepoint(),
        "provenance": provenance,
        "warnings": list(dict.fromkeys([
            *[str(value) for value in stored.get("warnings") or []],
            *(["The current Knowledge read is intentionally bounded."] if truncated else []),
        ])),
        "source_mode": "local_store",
        "permissions_used": ["knowledge.read"],
    }


def search_knowledge(
    store: PersonalDataStore | None,
    query: str,
    *,
    limit: int = 20,
    filters: dict[str, str] | None = None,
    native_knowledge: NativeKnowledgeStore | None = None,
) -> dict[str, Any]:
    if limit < 1 or limit > 50:
        raise ValueError("limit must be between 1 and 50")
    scope = KnowledgeSearchFilters.parse(filters)
    terms = search_text(query).split()
    cutoff = scope.as_of
    baseline = store.knowledge_projection() if store is not None and cutoff is None else {}
    overlay = native_knowledge.overlay(as_of=cutoff) if native_knowledge is not None else None
    if store is None and overlay is None and (cutoff is None or native_knowledge is None):
        raise ValueError("knowledge store is unavailable")
    by_claim = {
        str(row.get("claim_id")): dict(row)
        for row in baseline.get("claims") or []
        if isinstance(row, dict) and row.get("claim_id")
    }
    source_evidence: dict[str, dict[str, Any]] = {}
    if overlay is not None:
        for row in overlay["claims"]:
            by_claim[str(row["claim_id"])] = dict(row)
        source_evidence = {
            row["evidence_id"]: source_excerpt(row) for row in overlay["evidence"]
            if row["evidence_kind"] == SOURCE_EXCERPT
        }
    claim_selector = query.strip()
    exact = by_claim.get(claim_selector)
    exact_match = exact is not None and (
        exact.get("registration_state") == "canonical" or (
            claim_selector.startswith("claim:pasted:") and exact.get("registration_state") == "superseded"
        )
    )
    ranked: list[tuple[int, str, dict[str, Any]]] = []
    if exact_match:
        if scope.matches(exact):
            ranked.append((1, "", exact))
    else:
        for row in by_claim.values():
            if row.get("registration_state") != "canonical" or not scope.matches(row):
                continue
            sources = [source_evidence[ref]["source"] for ref in row.get("evidence_refs", []) if ref in source_evidence]
            searchable = search_text(" ".join([
                str(row.get("statement") or ""),
                " ".join(str(value) for value in row.get("subject_refs") or []),
                str(row.get("speaker") or ""),
                str(row.get("claim_type") or ""),
                str(row.get("stance") or ""),
                *(str(source.get(field) or "") for source in sources
                  for field in ("provider_or_publisher", "url_or_external_id", "document_id")),
            ]))
            score = sum(searchable.count(term) for term in terms) if terms else 1
            if score > 0:
                effective = row.get("effective_at") if isinstance(row.get("effective_at"), dict) else {}
                ranked.append((score, str(effective.get("value") or ""), row))
    ranked.sort(key=lambda item: (item[0], item[1], str(item[2].get("claim_id") or "")), reverse=True)
    results = []
    for score, _, row in ranked[:limit]:
        result = _knowledge_search_hit(row, source_evidence)
        prior = by_claim.get(row.get("supersedes_claim_id"))
        if prior is not None and prior.get("registration_state") == "superseded":
            result["prior_revision"] = _knowledge_search_hit(prior, source_evidence)
        results.append({**result, "match_score": score})
    gaps = period_coverage_gaps(scope)
    producer = "investkitchen.native.knowledge" if overlay is not None or (
        cutoff is not None and native_knowledge is not None
    ) else "trademind.native.personal-data"
    if cutoff is None:
        current = _current_knowledge_from_overlay(store, overlay, 1)
        generation = (current.get("data") or {}).get("generation") or {}
        provenance = list(current.get("provenance") or [])
    else:
        gaps.append(search_coverage_gap(
            "knowledge_historical_scope",
            "Historical search uses journaled approvals and evidence available by the cutoff, within known time precision.",
        ))
        if store is not None:
            gaps.append(search_coverage_gap(
                "knowledge_baseline_history_unavailable",
                "The migrated Knowledge snapshot has no revision history for historical search.",
            ))
        generation = (overlay or {}).get("knowledge_generation", {})
        provenance = [{
            "source_type": "native_knowledge_journal",
            "source_id": generation["generation_id"],
            "producer": "investkitchen.native.knowledge",
            "producer_version": ADAPTER_VERSION,
        }] if generation else []
    return result_envelope(
        capability="knowledge.search",
        producer=producer,
        status="partial" if gaps else "ok",
        data={
            "query": query,
            "result_count": len(results),
            "matched_count": len(ranked),
            "truncated": len(ranked) > limit,
            "results": results,
            "generation_id": generation.get("generation_id"),
        },
        authority="knowledge_claim",
        freshness="local",
        source_mode="local_store",
        provenance=provenance,
        warnings=[gap["reason"] for gap in gaps],
        gaps=gaps,
        permissions_used=["knowledge.read"],
    )


def _knowledge_search_hit(row: dict[str, Any], source_evidence: dict[str, dict[str, Any]]) -> dict[str, Any]:
    result = {
        "claim_id": row.get("claim_id"),
        "statement": row.get("statement"),
        "subject_refs": row.get("subject_refs", []),
        "speaker": row.get("speaker"),
        "claim_type": row.get("claim_type"),
        "stance": row.get("stance"),
        "horizon": row.get("horizon"),
        "conditions": row.get("conditions", []),
        "invalidation": row.get("invalidation", []),
        "effective_at": row.get("effective_at"),
        "valid_until": row.get("valid_until"),
        "confidence": row.get("confidence"),
        "evidence_refs": row.get("evidence_refs", []),
        "registration_state": row.get("registration_state"),
        "provenance_verification": row.get("provenance_verification"),
        "semantic_fidelity": row.get("semantic_fidelity"),
        "truth_status": row.get("truth_status"),
        "applicability_status": row.get("applicability_status"),
    }
    evidence = [source_evidence[ref] for ref in result["evidence_refs"] if ref in source_evidence]
    if evidence:
        result["evidence"] = evidence
    if row.get("supersedes_claim_id") is not None:
        result["supersedes_claim_id"] = row["supersedes_claim_id"]
    if "mentor_history" in row:
        result["mentor_history"] = row["mentor_history"]
    return result
