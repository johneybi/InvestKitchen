from __future__ import annotations

import copy
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
from zoneinfo import ZoneInfo

from protocol.v1.adapters.common import digest
from protocol.v1.runtime.krx_symbol_resolver import KRXSymbolResolverError, resolve_krx_securities
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.session_authority import SessionAuthorityProducer, record_hash
from protocol.v1.session_authority.contracts import SessionAuthorityContractError


_KST = ZoneInfo("Asia/Seoul")
_SYMBOL_REF = re.compile(r"^asset:([0-9]{6})$")
_SESSION_HORIZON_TOKENS = (
    "당일", "수일", "단기", "장중", "장전", "session", "intraday", "preopen", "opening",
)
_EXPLICIT_SESSION_TYPES = {"trading_material", "risk_condition"}
_ELIGIBLE_APPLICABILITY = {"applicable", "conditional"}


class SessionMaterializationError(RuntimeError):
    def __init__(self, code: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.details = copy.deepcopy(details) if details else None


def _utc_z(value: datetime) -> str:
    point = value.astimezone(timezone.utc)
    return point.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _session_date_from_timepoint(value: Any) -> str | None:
    raw = value.get("value") if isinstance(value, Mapping) else None
    if not isinstance(raw, str) or not raw:
        return None
    try:
        if "T" not in raw:
            return date.fromisoformat(raw).isoformat()
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return None
        return parsed.astimezone(_KST).date().isoformat()
    except ValueError:
        return None


def trading_material_session_dates(request: Mapping[str, Any]) -> list[str]:
    dates: set[str] = set()
    claims = request.get("claims") if isinstance(request, Mapping) else None
    if not isinstance(claims, list):
        return []
    for claim in claims:
        if not isinstance(claim, Mapping):
            continue
        if str(claim.get("claim_type") or "").casefold() != "trading_material":
            continue
        if claim.get("registration_state") != "canonical":
            continue
        if claim.get("truth_status") == "contradicted":
            continue
        if claim.get("applicability_status") not in _ELIGIBLE_APPLICABILITY:
            continue
        session_date = _session_date_from_timepoint(claim.get("effective_at"))
        if session_date:
            dates.add(session_date)
    return sorted(dates)


def _timepoint_date_matches(value: Any, session_date: str) -> bool:
    return _session_date_from_timepoint(value) == session_date


def _unique_strings(values: Iterable[Any]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = str(value).strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _claim_is_selected(claim: Mapping[str, Any], session_date: str) -> bool:
    return bool(
        claim.get("registration_state") == "canonical"
        and claim.get("truth_status") != "contradicted"
        and claim.get("applicability_status") in _ELIGIBLE_APPLICABILITY
        and _timepoint_date_matches(claim.get("effective_at"), session_date)
    )


def _claim_symbols(claim: Mapping[str, Any]) -> list[str]:
    symbols: list[str] = []
    for ref in claim.get("subject_refs") or []:
        match = _SYMBOL_REF.fullmatch(str(ref))
        if match and match.group(1) not in symbols:
            symbols.append(match.group(1))
    return symbols


def _session_actionable(claim: Mapping[str, Any], session_date: str) -> bool:
    del session_date  # selection is already scoped to one effective session date.
    if not _claim_symbols(claim):
        return False
    # Automatic authority promotion is deliberately much stricter than context
    # inclusion.  Generic security/sector/scenario claims may mention assets as
    # examples, holdings, or even negative/watch-only cases.  Only a Knowledge
    # claim explicitly authored as trading material and tagged trading:material
    # may become a candidate without caller semantic selection.
    claim_type = str(claim.get("claim_type") or "").casefold()
    refs = {str(value) for value in claim.get("subject_refs") or []}
    return claim_type == "trading_material" and "trading:material" in refs


def _horizon(value: Any) -> str:
    text = str(value or "").casefold()
    if any(token in text for token in ("장중", "intraday")):
        return "INTRADAY"
    if any(token in text for token in ("당일", "수일", "단기", "session", "장전", "preopen", "opening")):
        return "SESSION"
    if any(token in text for token in ("스윙", "중기", "수주", "swing")):
        return "SWING"
    if any(token in text for token in ("장기", "수개월", "수년", "long")):
        return "LONG_TERM"
    return "UNKNOWN"


def _split_text(text: str, limit: int = 512) -> list[str]:
    text = text.strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= limit:
            chunks.append(remaining)
            break
        cut = max(remaining.rfind(". ", 0, limit + 1), remaining.rfind("다. ", 0, limit + 1))
        if cut < limit // 3:
            cut = remaining.rfind(" ", 0, limit + 1)
        if cut < limit // 3:
            cut = limit
        else:
            cut += 1
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    return [chunk for chunk in chunks if chunk]


def _knowledge_snapshot(store: NativeKnowledgeStore, session_date: str) -> dict[str, Any]:
    overlay = store.overlay()
    if overlay is None:
        raise SessionMaterializationError("session_materialization_knowledge_missing")
    evidence = {
        str(row.get("evidence_id")): copy.deepcopy(row)
        for row in overlay.get("evidence") or []
        if isinstance(row, Mapping) and row.get("evidence_id")
    }
    claims = [
        copy.deepcopy(row)
        for row in overlay.get("claims") or []
        if isinstance(row, Mapping) and _claim_is_selected(row, session_date)
    ]
    claims.sort(key=lambda row: str(row.get("claim_id") or ""))
    if not claims:
        raise SessionMaterializationError(
            "session_materialization_no_applicable_claims",
            details={"session_date": session_date},
        )
    missing_refs = sorted({
        str(ref)
        for claim in claims
        for ref in claim.get("evidence_refs") or []
        if str(ref) not in evidence
    })
    if missing_refs:
        raise SessionMaterializationError(
            "session_materialization_evidence_missing",
            details={"evidence_refs": missing_refs[:20]},
        )
    material = {
        "session_date": session_date,
        "claims": claims,
        "evidence": [evidence[key] for key in sorted({str(ref) for claim in claims for ref in claim.get("evidence_refs") or []})],
    }
    return {
        "base_generation_id": store.latest_generation_id(),
        "material_digest": digest(material),
        "claims": claims,
        "evidence": evidence,
        "material": material,
    }


def _source_for_claims(
    session_date: str,
    *,
    symbol: str | None,
    claims: list[dict[str, Any]],
    role: str,
    document_order: int,
) -> dict[str, Any]:
    source_material = [{
        "claim_id": row.get("claim_id"),
        "statement": row.get("statement"),
        "evidence_refs": row.get("evidence_refs") or [],
        "conditions": row.get("conditions") or [],
        "invalidation": row.get("invalidation") or [],
        "stance": row.get("stance"),
        "horizon": row.get("horizon"),
    } for row in claims]
    source_hash = digest(source_material)
    scope = symbol or "context"
    document_id = f"knowledge-session:{session_date}:{scope}:{source_hash[:16]}"
    return {
        "document_id": document_id,
        "source_sha256": source_hash,
        "registration_intent": "SESSION_TRADING_INPUT",
        "applicable_session_date": session_date,
        "source_role": role,
        "intent_authority": "USER_EXPLICIT",
        "intent_evidence_ref": f"user:session-materialize:{session_date}",
        "document_type": "canonical_knowledge_compilation",
        "document_order": document_order,
    }


def _source_document(source: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: copy.deepcopy(source[key])
        for key in (
            "document_id", "source_sha256", "registration_intent", "applicable_session_date",
            "source_role", "intent_authority", "intent_evidence_ref", "document_type",
        )
        if key in source
    }


def _amendment_source(source: Mapping[str, Any], locator: str) -> dict[str, Any]:
    return {
        "document_id": str(source["document_id"]),
        "source_hash": str(source["source_sha256"]),
        "source_locator": locator,
        "registration_intent": "SESSION_TRADING_INPUT",
        "applicable_session_date": str(source["applicable_session_date"]),
        "source_role": "INTRADAY_UPDATE",
        "intent_authority": "USER_EXPLICIT",
        "intent_evidence_ref": str(source["intent_evidence_ref"]),
    }


def _candidate_record(
    session_date: str,
    symbol: str,
    claims: list[dict[str, Any]],
    *,
    document_order: int,
    record_version: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    sorted_claims = sorted(
        claims,
        key=lambda row: (
            {"high": 3, "medium": 2, "low": 1, "unknown": 0}.get(str(row.get("confidence") or "unknown"), 0),
            str(row.get("claim_id") or ""),
        ),
        reverse=True,
    )
    source = _source_for_claims(
        session_date,
        symbol=symbol,
        claims=sorted_claims,
        role="PRIMARY_CHECKPOINT" if document_order == 0 else "PREOPEN_SUPPLEMENT",
        document_order=document_order,
    )
    primary = sorted_claims[0]
    primary_locator = f"knowledge:claim:{primary['claim_id']}"
    themes = [
        str(ref).split(":", 1)[1]
        for claim in sorted_claims
        for ref in claim.get("subject_refs") or []
        if str(ref).startswith("theme:") and ":" in str(ref)
    ]
    confirmations = _unique_strings(value for claim in sorted_claims for value in claim.get("conditions") or [])
    invalidations = _unique_strings(value for claim in sorted_claims for value in claim.get("invalidation") or [])
    grounds = []
    conditions = []
    for claim_index, claim in enumerate(sorted_claims, start=1):
        locator = f"knowledge:claim:{claim['claim_id']}"
        grounds.append({
            "ground_id": f"knowledge-idea:{session_date}:{symbol}:ground:{claim_index}",
            "ground_version": "1.0",
            "relation": "SUPPORTING",
            "status": "ACTIVE",
            "source_evidence": {
                "document_id": source["document_id"],
                "source_locator": locator,
                "text_sha256": digest(str(claim.get("statement") or "")),
            },
        })
        for kind, values in (("CONFIRMATION", claim.get("conditions") or []), ("INVALIDATION", claim.get("invalidation") or [])):
            for value in values:
                text = str(value).strip()
                if not text:
                    continue
                conditions.append({
                    "kind": kind,
                    "text": text[:512],
                    "source_locator": locator,
                    "executionability": "NON_EXECUTABLE",
                    "rule_ref": None,
                })
    record = {
        "idea_id": f"knowledge-idea:{session_date}:{symbol}",
        "record_version": record_version,
        "candidate": symbol,
        "candidate_ref": {
            "kind": "SYMBOL",
            "source_value": symbol,
            "mapping_status": "RESOLVED",
            "canonical_symbol": symbol,
            "mapping_provenance": {
                "document_id": source["document_id"],
                "source_locator": primary_locator,
            },
        },
        "theme": themes[0] if themes else str(primary.get("claim_type") or "knowledge"),
        "catalyst": str(primary.get("statement") or ""),
        "source_priority": {
            "scale_id": "source:none",
            "scale_version": "1.0",
            "label": "UNSPECIFIED",
            "source_stated": False,
            "document_order": document_order,
            "section_order": 0,
            "item_order": 0,
            "profile_id": None,
            "profile_version": None,
        },
        "confirmation": confirmations,
        "invalidation": invalidations,
        "grounds": grounds,
        "conditions": conditions,
        "session_relevance": "ACTIONABLE_TODAY",
        "provenance": {
            "document_id": source["document_id"],
            "source_locator": primary_locator,
        },
        "scope_type": "security",
        "document_order": document_order,
    }
    return record, source


def _context_item(session_date: str, claim: Mapping[str, Any], related_idea_ids: list[str]) -> dict[str, Any]:
    claim_material = {
        "claim_id": claim.get("claim_id"),
        "statement": claim.get("statement"),
        "subject_refs": claim.get("subject_refs") or [],
        "speaker": claim.get("speaker"),
        "claim_type": claim.get("claim_type"),
        "stance": claim.get("stance"),
        "horizon": claim.get("horizon"),
        "conditions": claim.get("conditions") or [],
        "invalidation": claim.get("invalidation") or [],
        "evidence_refs": claim.get("evidence_refs") or [],
    }
    claim_hash = digest(claim_material)
    context_id = f"knowledge-context:{session_date}:{claim['claim_id']}:{claim_hash[:12]}"
    document_id = f"knowledge-context-source:{session_date}:{claim_hash[:16]}"
    facts = []
    for index, chunk in enumerate(_split_text(str(claim.get("statement") or "")), start=1):
        facts.append({
            "fact_id": f"{context_id}:fact:{index}",
            "text": chunk,
            "provenance": {
                "document_id": document_id,
                "source_locator": f"knowledge:claim:{claim['claim_id']}",
                "text_sha256": digest(chunk),
            },
        })
    return {
        "context_id": context_id,
        "record_version": 1,
        "horizon": _horizon(claim.get("horizon")),
        "supporting_facts": facts,
        "related_idea_ids": related_idea_ids,
        "candidate_authority": "NONE",
    }


def _exchange_fingerprint(exchange_root: Path, session_date: str) -> str | None:
    index_path = exchange_root.expanduser() / session_date / "index.json"
    if not index_path.exists():
        return None
    if index_path.is_symlink() or not index_path.is_file():
        raise SessionMaterializationError("session_exchange_index_unsafe")
    try:
        value = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SessionMaterializationError("session_exchange_index_invalid") from exc
    if not isinstance(value, dict):
        raise SessionMaterializationError("session_exchange_index_invalid")
    return digest(value)


def _exchange_target_id(exchange_root: Path) -> str:
    return "session-exchange-target:" + digest(str(exchange_root.expanduser().resolve()))[:24]


def _semantic_record(record: Mapping[str, Any]) -> dict[str, Any]:
    value = copy.deepcopy(dict(record))
    value.pop("record_version", None)
    value.pop("document_order", None)
    source_priority = value.get("source_priority")
    if isinstance(source_priority, dict):
        source_priority.pop("document_order", None)
    return value


def _validate_candidate_registry_symbols(symbols: Iterable[str]) -> None:
    requested = sorted({str(symbol) for symbol in symbols if str(symbol)})
    if not requested:
        return
    try:
        identity = resolve_krx_securities(requested)
    except KRXSymbolResolverError as exc:
        raise SessionMaterializationError("session_materialization_candidate_registry_unavailable") from exc
    identity_rows = {
        str(row.get("input_name") or ""): row
        for row in identity.get("data", {}).get("results", [])
        if isinstance(row, Mapping)
    }
    invalid_registry_symbols = sorted(
        symbol
        for symbol in requested
        if (
            identity_rows.get(symbol, {}).get("status") != "resolved"
            or identity_rows.get(symbol, {}).get("symbol") != symbol
            or identity_rows.get(symbol, {}).get("trading_runtime_compatible") is not True
        )
    )
    if invalid_registry_symbols:
        raise SessionMaterializationError(
            "session_materialization_candidate_symbol_unverified",
            details={"symbols": invalid_registry_symbols[:20]},
        )


def _resolve_candidate_selections(
    claims: list[dict[str, Any]],
    selections: Iterable[Mapping[str, Any]],
    *,
    session_date: str,
) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    try:
        raw_selections = list(selections)
    except TypeError as exc:
        raise SessionMaterializationError("session_materialization_candidate_selection_invalid") from exc
    if len(raw_selections) > 30:
        raise SessionMaterializationError(
            "session_materialization_candidate_limit_exceeded",
            details={"candidate_count": len(raw_selections), "maximum": 30},
        )

    claims_by_id = {str(claim.get("claim_id") or ""): claim for claim in claims}
    normalized: list[dict[str, Any]] = []
    selected_claims: dict[str, list[dict[str, Any]]] = {}
    for selection in raw_selections:
        if not isinstance(selection, Mapping) or set(selection) != {"symbol", "claim_ids"}:
            raise SessionMaterializationError("session_materialization_candidate_selection_invalid")
        symbol = str(selection.get("symbol") or "").strip()
        if not re.fullmatch(r"[0-9]{6}", symbol):
            raise SessionMaterializationError(
                "session_materialization_candidate_symbol_invalid",
                details={"symbols": [symbol] if symbol else []},
            )
        if symbol in selected_claims:
            raise SessionMaterializationError(
                "session_materialization_candidate_selection_invalid",
                details={"reason": "duplicate_symbol", "symbol": symbol},
            )
        raw_claim_ids = selection.get("claim_ids")
        if not isinstance(raw_claim_ids, list) or not raw_claim_ids or len(raw_claim_ids) > 30:
            raise SessionMaterializationError(
                "session_materialization_candidate_selection_invalid",
                details={"reason": "claim_ids_invalid", "symbol": symbol},
            )
        claim_ids = [str(value).strip() for value in raw_claim_ids]
        if any(not value for value in claim_ids) or len(set(claim_ids)) != len(claim_ids):
            raise SessionMaterializationError(
                "session_materialization_candidate_selection_invalid",
                details={"reason": "claim_ids_invalid", "symbol": symbol},
            )
        missing = [claim_id for claim_id in claim_ids if claim_id not in claims_by_id]
        if missing:
            raise SessionMaterializationError(
                "session_materialization_candidate_claim_not_supported",
                details={"symbol": symbol, "session_date": session_date, "claim_ids": missing[:20]},
            )
        non_trading = [
            claim_id
            for claim_id in claim_ids
            if str(claims_by_id[claim_id].get("claim_type") or "").casefold() != "trading_material"
        ]
        if non_trading:
            raise SessionMaterializationError(
                "session_materialization_candidate_claim_not_trading_material",
                details={"symbol": symbol, "claim_ids": non_trading[:20]},
            )
        normalized_claim_ids = sorted(claim_ids)
        normalized.append({"symbol": symbol, "claim_ids": normalized_claim_ids})
        selected_claims[symbol] = [claims_by_id[claim_id] for claim_id in normalized_claim_ids]
    normalized.sort(key=lambda row: row["symbol"])
    return normalized, selected_claims


def build_session_materialization_preview(
    store: NativeKnowledgeStore,
    *,
    session_date: str,
    exchange_root: Path,
    candidate_symbols: Iterable[str] | None = None,
    candidate_selections: Iterable[Mapping[str, Any]] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    try:
        session_date = date.fromisoformat(session_date).isoformat()
    except ValueError as exc:
        raise SessionMaterializationError("session_materialization_date_invalid") from exc
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    snapshot = _knowledge_snapshot(store, session_date)
    claims = snapshot["claims"]
    candidate_claims: dict[str, list[dict[str, Any]]] = {}
    requested_symbols: list[str] | None = None
    requested_selections: list[dict[str, Any]] | None = None
    if candidate_symbols is not None and candidate_selections is not None:
        raise SessionMaterializationError("session_materialization_candidate_selection_conflict")
    if candidate_selections is not None:
        requested_selections, candidate_claims = _resolve_candidate_selections(
            claims,
            candidate_selections,
            session_date=session_date,
        )
    elif candidate_symbols is not None:
        requested_symbols = sorted({str(value).strip() for value in candidate_symbols if str(value).strip()})
        invalid = [value for value in requested_symbols if not re.fullmatch(r"[0-9]{6}", value)]
        if invalid:
            raise SessionMaterializationError(
                "session_materialization_candidate_symbol_invalid",
                details={"symbols": invalid[:20]},
            )
        if len(requested_symbols) > 30:
            raise SessionMaterializationError(
                "session_materialization_candidate_limit_exceeded",
                details={"candidate_count": len(requested_symbols), "maximum": 30},
            )
        for symbol in requested_symbols:
            supporting = [claim for claim in claims if symbol in _claim_symbols(claim)]
            if not supporting:
                raise SessionMaterializationError(
                    "session_materialization_candidate_not_supported",
                    details={"symbol": symbol, "session_date": session_date},
                )
            candidate_claims[symbol] = supporting
    else:
        for claim in claims:
            if not _session_actionable(claim, session_date):
                continue
            for symbol in _claim_symbols(claim):
                candidate_claims.setdefault(symbol, []).append(claim)
    trading_material_claims = [
        claim
        for claim in claims
        if str(claim.get("claim_type") or "").casefold() == "trading_material"
    ]
    if not candidate_claims and not requested_symbols and not requested_selections and trading_material_claims:
        raise SessionMaterializationError(
            "session_materialization_semantic_selection_required",
            details={
                "session_date": session_date,
                "claim_ids": [
                    str(claim.get("claim_id") or "") for claim in trading_material_claims[:30]
                ],
                "supported_symbols": sorted({
                    symbol
                    for claim in trading_material_claims
                    for symbol in _claim_symbols(claim)
                })[:30],
            },
        )
    if len(candidate_claims) > 30:
        raise SessionMaterializationError(
            "session_materialization_candidate_limit_exceeded",
            details={"candidate_count": len(candidate_claims), "maximum": 30},
        )
    _validate_candidate_registry_symbols(candidate_claims)

    desired_records: dict[str, dict[str, Any]] = {}
    desired_sources: dict[str, dict[str, Any]] = {}
    related_idea_ids_by_claim: dict[str, list[str]] = {}
    for order, symbol in enumerate(sorted(candidate_claims)):
        record, source = _candidate_record(
            session_date,
            symbol,
            candidate_claims[symbol],
            document_order=order,
            record_version=1,
        )
        desired_records[record["idea_id"]] = record
        desired_sources[record["idea_id"]] = source
        for claim in candidate_claims[symbol]:
            claim_id = str(claim.get("claim_id") or "")
            if claim_id:
                related_idea_ids_by_claim.setdefault(claim_id, []).append(record["idea_id"])

    try:
        producer = SessionAuthorityProducer.from_exchange(exchange_root, session_date)
    except SessionAuthorityContractError as exc:
        raise SessionMaterializationError("session_exchange_invalid") from exc

    context_ids = {
        str(item.get("context_id"))
        for event in producer.context_events
        for item in event.payload.get("materials") or []
        if isinstance(item, Mapping) and item.get("context_id")
    }
    desired_idea_ids = set(desired_records)
    new_context_items = []
    for claim in claims:
        related = [
            f"knowledge-idea:{session_date}:{symbol}"
            for symbol in _claim_symbols(claim)
            if f"knowledge-idea:{session_date}:{symbol}" in desired_idea_ids
        ]
        for idea_id in related_idea_ids_by_claim.get(str(claim.get("claim_id") or ""), []):
            if idea_id not in related:
                related.append(idea_id)
        item = _context_item(session_date, claim, related)
        if item["context_id"] not in context_ids:
            new_context_items.append(item)

    initialization = None
    amendments: list[dict[str, Any]] = []
    current_records: dict[str, dict[str, Any]] = {}
    current_statuses: dict[str, str | None] = {}
    if not producer.events:
        source_documents = [_source_document(desired_sources[key]) for key in sorted(desired_sources)]
        if not source_documents:
            fallback_source = _source_for_claims(
                session_date,
                symbol=None,
                claims=claims,
                role="PRIMARY_CHECKPOINT",
                document_order=0,
            )
            source_documents = [_source_document(fallback_source)]
        initialization = {
            "contract": "SessionBrief",
            "contract_version": "1.0",
            "applicable_session_date": session_date,
            "market_timezone": "Asia/Seoul",
            "session_disposition": "TRADE_SESSION" if desired_records else "NO_TRADE_SESSION",
            "source_documents": source_documents,
            "candidate_ideas": [desired_records[key] for key in sorted(desired_records)],
            "context_materials": [],
            "extraction": {
                "source_order_preserved": True,
                "source_priority_lossless": True,
                "unresolved_symbols": [],
                "conflicts": [],
                "status": "COMPLETE" if desired_records else "NO_ACTIONABLE_SIGNAL",
                "blocked_reasons": [],
            },
        }
    else:
        state = producer.authority_state()
        current_records = {str(key): copy.deepcopy(value) for key, value in state["records"].items()}
        current_statuses = {str(key): value for key, value in state["statuses"].items()}
        for idea_id in sorted(desired_records):
            desired = desired_records[idea_id]
            source = desired_sources[idea_id]
            current_record = current_records.get(idea_id)
            status = current_statuses.get(idea_id)
            if current_record is None:
                amendments.append({
                    "kind": "add",
                    "idea_id": idea_id,
                    "source": source,
                    "record": desired,
                })
            elif _semantic_record(current_record) != _semantic_record(desired):
                replacement = copy.deepcopy(desired)
                replacement["record_version"] = int(current_record["record_version"]) + 1
                amendments.append({
                    "kind": "replace",
                    "idea_id": idea_id,
                    "source": source,
                    "record": replacement,
                    "prior_record": current_record,
                })
            if status == "withdraw_eligibility":
                amendments.append({
                    "kind": "restore_eligibility",
                    "idea_id": idea_id,
                    "source": source,
                    "prior_record": current_record,
                })
        for idea_id in sorted(set(current_records) - set(desired_records)):
            status = current_statuses.get(idea_id)
            if status is None:
                current_record = current_records[idea_id]
                withdrawal_hash = digest({"idea_id": idea_id, "knowledge_digest": snapshot["material_digest"]})
                source = {
                    "document_id": f"knowledge-session-withdrawal:{session_date}:{withdrawal_hash[:16]}",
                    "source_sha256": withdrawal_hash,
                    "registration_intent": "SESSION_TRADING_INPUT",
                    "applicable_session_date": session_date,
                    "source_role": "INTRADAY_UPDATE",
                    "intent_authority": "USER_EXPLICIT",
                    "intent_evidence_ref": f"user:session-materialize:{session_date}",
                    "document_type": "canonical_knowledge_withdrawal",
                }
                amendments.append({
                    "kind": "withdraw_eligibility",
                    "idea_id": idea_id,
                    "source": source,
                    "prior_record": current_record,
                })

    plan = {
        "plan_version": 1,
        "session_date": session_date,
        "base_generation_id": snapshot["base_generation_id"],
        "knowledge_material_digest": snapshot["material_digest"],
        "base_exchange_fingerprint": _exchange_fingerprint(exchange_root, session_date),
        "exchange_target_id": _exchange_target_id(exchange_root),
        "event_time": _utc_z(current),
        "initialization": initialization,
        "amendments": amendments,
        "context_payload": (
            {
                "contract": "MaterialContext",
                "contract_version": "1.0",
                "applicable_session_date": session_date,
                "materials": new_context_items,
                "candidate_authority": "NONE",
            }
            if new_context_items else None
        ),
        "candidate_symbols": sorted(candidate_claims),
        "candidate_selections": copy.deepcopy(requested_selections or []),
        "candidate_selection": (
            "caller_semantic_claim_selection"
            if requested_selections is not None
            else "caller_semantic_selection"
            if requested_symbols is not None
            else "explicit_trading_material_only"
        ),
        "selected_claim_ids": [str(row["claim_id"]) for row in claims],
    }
    plan_digest = digest(plan)
    changes = {
        "initial_brief": initialization is not None,
        "candidate_adds": sum(1 for row in amendments if row["kind"] == "add"),
        "candidate_replacements": sum(1 for row in amendments if row["kind"] == "replace"),
        "candidate_withdrawals": sum(1 for row in amendments if row["kind"] == "withdraw_eligibility"),
        "candidate_restores": sum(1 for row in amendments if row["kind"] == "restore_eligibility"),
        "context_additions": len(new_context_items),
    }
    no_change = not initialization and not amendments and not new_context_items
    return {
        "status": "already_current" if no_change else "review_required",
        "plan": plan,
        "plan_digest": plan_digest,
        "confirmation": None if no_change else f"APPROVE SESSION MATERIALIZATION {plan_digest[:12]}",
        "session_date": session_date,
        "base_generation_id": snapshot["base_generation_id"],
        "candidate_symbols": sorted(candidate_claims),
        "candidate_selections": copy.deepcopy(plan["candidate_selections"]),
        "candidate_selection": plan["candidate_selection"],
        "selected_claim_count": len(claims),
        "changes": changes,
    }


def apply_session_materialization(
    preview: Mapping[str, Any],
    store: NativeKnowledgeStore,
    *,
    exchange_root: Path,
) -> dict[str, Any]:
    if not isinstance(preview, Mapping) or not isinstance(preview.get("plan"), Mapping):
        raise SessionMaterializationError("session_materialization_preview_invalid")
    plan = copy.deepcopy(dict(preview["plan"]))
    if preview.get("plan_digest") != digest(plan):
        raise SessionMaterializationError("session_materialization_preview_digest_mismatch")
    session_date = str(plan.get("session_date") or "")
    snapshot = _knowledge_snapshot(store, session_date)
    if (
        snapshot["base_generation_id"] != plan.get("base_generation_id")
        or snapshot["material_digest"] != plan.get("knowledge_material_digest")
    ):
        raise SessionMaterializationError("session_materialization_preview_stale")
    if _exchange_fingerprint(exchange_root, session_date) != plan.get("base_exchange_fingerprint"):
        raise SessionMaterializationError("session_materialization_preview_stale")
    if _exchange_target_id(exchange_root) != plan.get("exchange_target_id"):
        raise SessionMaterializationError("session_materialization_preview_stale")
    try:
        producer = SessionAuthorityProducer.from_exchange(exchange_root, session_date)
        event_time = str(plan["event_time"])
        initialization = plan.get("initialization")
        if initialization is not None:
            if producer.events:
                raise SessionMaterializationError("session_materialization_preview_stale")
            producer.append_brief(initialization, occurred_at=event_time, effective_at=event_time)
        elif not producer.events:
            raise SessionMaterializationError("session_materialization_preview_stale")

        for spec in plan.get("amendments") or []:
            if not isinstance(spec, Mapping):
                raise SessionMaterializationError("session_materialization_plan_invalid")
            kind = str(spec.get("kind") or "")
            idea_id = str(spec.get("idea_id") or "")
            source = spec.get("source")
            if not idea_id or not isinstance(source, Mapping):
                raise SessionMaterializationError("session_materialization_plan_invalid")
            state = producer.authority_state()
            base = producer.events[0]
            previous = producer.events[-1]
            current_record = state["records"].get(idea_id)
            locator = f"knowledge:session-materialize:{session_date}:{idea_id}:{kind}"
            amendment_source = _amendment_source(source, locator)
            operation: dict[str, Any]
            if kind == "add":
                operation = {
                    "operation": "add",
                    "record_id": idea_id,
                    "record": copy.deepcopy(spec.get("record")),
                    "expected_prior_record_version": None,
                    "expected_prior_record_hash": None,
                }
            else:
                if not isinstance(current_record, Mapping):
                    raise SessionMaterializationError("session_materialization_preview_stale")
                operation = {
                    "operation": kind,
                    "record_id": idea_id,
                    "record": copy.deepcopy(spec.get("record")) if kind == "replace" else None,
                    "expected_prior_record_version": int(current_record["record_version"]),
                    "expected_prior_record_hash": record_hash(current_record),
                }
                if kind == "restore_eligibility":
                    operation["resolution"] = {
                        "reason": "Canonical Knowledge again marks this candidate as session-applicable.",
                        "source": {
                            "document_id": amendment_source["document_id"],
                            "source_locator": amendment_source["source_locator"],
                            "source_hash": amendment_source["source_hash"],
                        },
                    }
            payload = {
                "contract": "SessionBriefAmendment",
                "contract_version": "1.0",
                "applicable_session_date": session_date,
                "base_brief_id": base.manifest["event_id"],
                "base_brief_hash": base.manifest["event_hash"],
                "previous_authority_event": {
                    "event_id": previous.manifest["event_id"],
                    "event_hash": previous.manifest["event_hash"],
                },
                "changed_record_ids": [idea_id],
                "reason": f"Canonical Knowledge materialization: {kind}",
                "source": amendment_source,
                "operations": [operation],
            }
            producer.append_amendment(payload, occurred_at=event_time, effective_at=event_time)

        context_payload = plan.get("context_payload")
        if isinstance(context_payload, Mapping) and context_payload.get("materials"):
            producer.append_context(context_payload, occurred_at=event_time, effective_at=event_time)
        publication = producer.publish_exchange(exchange_root, published_at=event_time)
    except SessionAuthorityContractError as exc:
        raise SessionMaterializationError("session_materialization_contract_rejected") from exc
    return {
        "status": "applied" if publication.get("status") == "published" else str(publication.get("status")),
        "session_date": session_date,
        "plan_digest": preview["plan_digest"],
        "candidate_symbols": list(plan.get("candidate_symbols") or []),
        "candidate_selections": copy.deepcopy(list(plan.get("candidate_selections") or [])),
        "candidate_selection": str(plan.get("candidate_selection") or ""),
        "selected_claim_count": len(plan.get("selected_claim_ids") or []),
        "event_count": publication.get("event_count"),
        "last_event_id": publication.get("last_event_id"),
        "read_back": {
            "exchange_fingerprint": _exchange_fingerprint(exchange_root, session_date),
            "authority_event_id": producer.authority_state()["event_id"],
            "authority_event_hash": producer.authority_state()["event_hash"],
        },
    }


__all__ = [
    "SessionMaterializationError",
    "apply_session_materialization",
    "build_session_materialization_preview",
    "trading_material_session_dates",
]
