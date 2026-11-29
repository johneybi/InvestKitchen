from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from protocol.v1.adapters.common import canonical_json, digest, timepoint
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore, validate_knowledge_request
from protocol.v1.runtime.session_materializer import (
    SessionMaterializationError,
    apply_session_materialization,
    build_session_materialization_preview,
)
from protocol.v1.session_authority import SessionAuthorityProducer


SESSION = "2026-09-21"
T0 = datetime(2026, 9, 21, 0, 30, tzinfo=timezone.utc)
T1 = datetime(2026, 9, 21, 1, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 9, 21, 1, 30, tzinfo=timezone.utc)


def _tp(value: str) -> dict[str, str]:
    return {"value": value, "precision": "source_exact"}


def _evidence(evidence_id: str, *, speaker: str = "mentor") -> dict[str, Any]:
    return {
        "evidence_id": evidence_id,
        "evidence_kind": "user_supplied_structured_note",
        "subject_refs": [],
        "source": {
            "source_type": "chatgpt_structured_input",
            "provider_or_publisher": "user-session",
            "speaker": speaker,
            "document_id": f"doc:{evidence_id}",
            "url_or_external_id": None,
        },
        "source_locator": f"knowledge:{evidence_id}",
        "authority_class": "user_supplied",
        "observed_at": {"value": SESSION, "precision": "date_only"},
        "recorded_at": _tp("2026-09-21T00:20:00Z"),
        "verification": "verified",
        "freshness": "current",
        "lifecycle_scope": "canonical",
    }


def _claim(
    claim_id: str,
    evidence_id: str,
    *,
    subjects: list[str],
    statement: str,
    horizon: str = "당일~수일",
    applicability: str = "applicable",
    claim_type: str = "trading_material",
    explicit_trading_material: bool = True,
) -> dict[str, Any]:
    subject_refs = list(subjects)
    if explicit_trading_material and any(str(value).startswith("asset:") for value in subject_refs):
        subject_refs.append("trading:material")
    return {
        "claim_id": claim_id,
        "statement": statement,
        "subject_refs": subject_refs,
        "speaker": "mentor",
        "claim_type": claim_type,
        "stance": "조건부",
        "horizon": horizon,
        "conditions": [f"{claim_id} confirmation"],
        "invalidation": [f"{claim_id} invalidation"],
        "effective_at": {"value": SESSION, "precision": "date_only"},
        "valid_until": {"value": SESSION, "precision": "date_only"},
        "evidence_refs": [evidence_id],
        "derivation_type": "paraphrase",
        "registration_state": "canonical",
        "provenance_verification": "verified",
        "semantic_fidelity": "faithful_paraphrase",
        "truth_status": "attributed_opinion",
        "applicability_status": applicability,
        "confidence": "medium",
    }


def _request(
    generation_id: str,
    *,
    claims: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    request = {
        "protocol_version": "1.0-draft",
        "request_type": "knowledge.commit",
        "generation_id": generation_id,
        "generated_at": _tp("2026-09-21T00:20:00Z"),
        "current_state": {},
        "evidence": evidence,
        "claims": claims,
    }
    validate_knowledge_request(request)
    return request


def _append_generation(store: NativeKnowledgeStore, request: dict[str, Any]) -> None:
    store.root.mkdir(parents=True, exist_ok=True, mode=0o700)
    entry = {
        "journal_version": 1,
        "event_type": "knowledge_generation_committed",
        "generation_id": request["generation_id"],
        "payload_digest": digest(request),
        "request": request,
        "approval_verification_ref": "test:verified",
        "committed_at": timepoint("2026-09-21T00:21:00Z"),
    }
    with store.journal_path.open("a", encoding="utf-8") as handle:
        handle.write(canonical_json(entry) + "\n")


def test_first_materialization_publishes_brief_and_context_and_reloads_exactly(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    samsung_evidence = _evidence("evidence:samsung")
    market_evidence = _evidence("evidence:market")
    _append_generation(store, _request(
        "knowledge-generation:first",
        claims=[
            _claim(
                "claim:samsung", "evidence:samsung",
                subjects=["asset:005930", "theme:semiconductor"],
                statement="Samsung is conditionally actionable for the session.",
            ),
            _claim(
                "claim:market", "evidence:market",
                subjects=["market:korea", "flow:foreign"],
                statement="Foreign flow is a session context input.",
            ),
        ],
        evidence=[samsung_evidence, market_evidence],
    ))
    exchange = tmp_path / "exchange"

    preview = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T0)
    assert preview["status"] == "review_required"
    assert preview["candidate_symbols"] == ["005930"]
    assert preview["candidate_selection"] == "explicit_trading_material_only"
    assert preview["changes"] == {
        "initial_brief": True,
        "candidate_adds": 0,
        "candidate_replacements": 0,
        "candidate_withdrawals": 0,
        "candidate_restores": 0,
        "context_additions": 2,
    }
    result = apply_session_materialization(preview, store, exchange_root=exchange)
    assert result["status"] == "applied"
    assert result["candidate_symbols"] == ["005930"]
    assert result["event_count"] == 2

    target = exchange / SESSION
    brief_manifest = target / f"events/authority-{SESSION}/0001-SessionBrief/manifest.json"
    context_manifest = target / f"events/context-{SESSION}/0001-MaterialContext/manifest.json"
    assert brief_manifest.is_file()
    assert context_manifest.is_file()
    first_bytes = brief_manifest.read_bytes()

    reloaded = SessionAuthorityProducer.from_exchange(exchange, SESSION)
    assert reloaded.authority_state()["records"][f"knowledge-idea:{SESSION}:005930"]["candidate_ref"]["canonical_symbol"] == "005930"
    assert len(reloaded.context_events) == 1

    current = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T1)
    assert current["status"] == "already_current"
    assert brief_manifest.read_bytes() == first_bytes


def test_automatic_trading_material_rejects_unverified_registry_symbol(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = _evidence("evidence:fake-auto")
    _append_generation(store, _request(
        "knowledge-generation:fake-auto",
        claims=[_claim(
            "claim:fake-auto",
            "evidence:fake-auto",
            subjects=["asset:999999"],
            statement="Canonical-looking but unlisted symbol must not become Session Authority.",
        )],
        evidence=[evidence],
    ))

    with pytest.raises(SessionMaterializationError) as caught:
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=tmp_path / "exchange",
            now=T0,
        )
    assert caught.value.code == "session_materialization_candidate_symbol_unverified"
    assert caught.value.details == {"symbols": ["999999"]}


def test_candidate_symbols_rejects_unverified_registry_symbol_but_valid_symbol_remains_supported(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    fake_evidence = _evidence("evidence:fake-compat")
    valid_evidence = _evidence("evidence:valid-compat")
    _append_generation(store, _request(
        "knowledge-generation:compat-registry",
        claims=[
            _claim(
                "claim:fake-compat",
                "evidence:fake-compat",
                subjects=["asset:999999"],
                statement="Fake compatibility-path symbol.",
                claim_type="attributed_sector_view",
                explicit_trading_material=False,
            ),
            _claim(
                "claim:valid-compat",
                "evidence:valid-compat",
                subjects=["asset:005930"],
                statement="Valid compatibility-path symbol.",
                claim_type="attributed_sector_view",
                explicit_trading_material=False,
            ),
        ],
        evidence=[fake_evidence, valid_evidence],
    ))

    with pytest.raises(SessionMaterializationError) as caught:
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=tmp_path / "fake-exchange",
            candidate_symbols=["999999"],
            now=T0,
        )
    assert caught.value.code == "session_materialization_candidate_symbol_unverified"
    assert caught.value.details == {"symbols": ["999999"]}

    valid = build_session_materialization_preview(
        store,
        session_date=SESSION,
        exchange_root=tmp_path / "valid-exchange",
        candidate_symbols=["005930"],
        now=T0,
    )
    assert valid["candidate_symbols"] == ["005930"]
    assert valid["candidate_selection"] == "caller_semantic_selection"


def test_incremental_knowledge_appends_add_replace_and_context_without_rewriting_brief(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = [_evidence("evidence:samsung"), _evidence("evidence:market")]
    first_claims = [
        _claim(
            "claim:samsung", "evidence:samsung",
            subjects=["asset:005930", "theme:semiconductor"],
            statement="Samsung first session view.",
        ),
        _claim(
            "claim:market", "evidence:market",
            subjects=["market:korea"],
            statement="Market first context.",
        ),
    ]
    _append_generation(store, _request("knowledge-generation:first", claims=first_claims, evidence=evidence))
    exchange = tmp_path / "exchange"
    first = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T0)
    apply_session_materialization(first, store, exchange_root=exchange)
    brief_path = exchange / SESSION / f"events/authority-{SESSION}/0001-SessionBrief/manifest.json"
    original_brief = brief_path.read_bytes()

    hynix_evidence = _evidence("evidence:hynix")
    second_claims = [
        {
            **copy.deepcopy(first_claims[0]),
            "statement": "Samsung revised session view.",
            "conditions": ["revised confirmation"],
        },
        first_claims[1],
        _claim(
            "claim:hynix", "evidence:hynix",
            subjects=["asset:000660", "theme:semiconductor"],
            statement="Hynix is newly session actionable.",
        ),
    ]
    _append_generation(store, _request(
        "knowledge-generation:second",
        claims=second_claims,
        evidence=[*evidence, hynix_evidence],
    ))

    preview = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T1)
    assert preview["status"] == "review_required"
    assert preview["candidate_symbols"] == ["000660", "005930"]
    assert preview["changes"]["candidate_adds"] == 1
    assert preview["changes"]["candidate_replacements"] == 1
    assert preview["changes"]["context_additions"] == 2
    result = apply_session_materialization(preview, store, exchange_root=exchange)
    assert result["status"] == "applied"
    assert brief_path.read_bytes() == original_brief

    reloaded = SessionAuthorityProducer.from_exchange(exchange, SESSION)
    state = reloaded.authority_state()
    samsung = state["records"][f"knowledge-idea:{SESSION}:005930"]
    hynix = state["records"][f"knowledge-idea:{SESSION}:000660"]
    assert samsung["record_version"] == 2
    assert samsung["catalyst"] == "Samsung revised session view."
    assert hynix["record_version"] == 1
    assert len(reloaded.events) == 3
    assert len(reloaded.context_events) == 2


def test_adding_lower_sorted_candidate_does_not_replace_existing_candidate_for_order_only_change(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    samsung_evidence = _evidence("evidence:samsung-order")
    samsung_claim = _claim(
        "claim:samsung-order",
        "evidence:samsung-order",
        subjects=["asset:005930", "theme:semiconductor"],
        statement="Samsung session view remains unchanged.",
    )
    _append_generation(store, _request(
        "knowledge-generation:order-first",
        claims=[samsung_claim],
        evidence=[samsung_evidence],
    ))
    exchange = tmp_path / "exchange"
    first = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T0)
    apply_session_materialization(first, store, exchange_root=exchange)

    first_state = SessionAuthorityProducer.from_exchange(exchange, SESSION).authority_state()
    samsung_id = f"knowledge-idea:{SESSION}:005930"
    assert first_state["records"][samsung_id]["record_version"] == 1
    assert first_state["records"][samsung_id]["document_order"] == 0
    assert first_state["records"][samsung_id]["source_priority"]["document_order"] == 0

    hynix_evidence = _evidence("evidence:hynix-order")
    hynix_claim = _claim(
        "claim:hynix-order",
        "evidence:hynix-order",
        subjects=["asset:000660", "theme:semiconductor"],
        statement="Hynix is a newly added session candidate.",
    )
    _append_generation(store, _request(
        "knowledge-generation:order-second",
        claims=[samsung_claim, hynix_claim],
        evidence=[samsung_evidence, hynix_evidence],
    ))

    preview = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T1)
    assert preview["candidate_symbols"] == ["000660", "005930"]
    assert preview["changes"]["candidate_adds"] == 1
    assert preview["changes"]["candidate_replacements"] == 0

    result = apply_session_materialization(preview, store, exchange_root=exchange)
    assert result["status"] == "applied"
    second_state = SessionAuthorityProducer.from_exchange(exchange, SESSION).authority_state()
    assert second_state["records"][samsung_id]["record_version"] == 1
    assert second_state["records"][samsung_id]["document_order"] == 0
    assert second_state["records"][samsung_id]["source_priority"]["document_order"] == 0


def test_stale_preview_and_non_symbol_claims_fail_safe(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    e1 = _evidence("evidence:context")
    context_only = _claim(
        "claim:context", "evidence:context",
        subjects=["theme:semiconductor", "market:korea"],
        statement="Theme context without an explicit canonical asset symbol.",
        claim_type="market_context",
        explicit_trading_material=False,
    )
    _append_generation(store, _request("knowledge-generation:first", claims=[context_only], evidence=[e1]))
    exchange = tmp_path / "exchange"
    preview = build_session_materialization_preview(store, session_date=SESSION, exchange_root=exchange, now=T0)
    assert preview["candidate_symbols"] == []
    assert preview["plan"]["initialization"]["session_disposition"] == "NO_TRADE_SESSION"

    e2 = _evidence("evidence:late")
    stale_claim = _claim(
        "claim:late", "evidence:late",
        subjects=["asset:000660"],
        statement="This supersedes the pending materialization input.",
    )
    _append_generation(store, _request("knowledge-generation:second", claims=[stale_claim], evidence=[e2]))
    with pytest.raises(SessionMaterializationError, match="session_materialization_preview_stale"):
        apply_session_materialization(preview, store, exchange_root=exchange)


def test_claim_bound_selection_reopens_existing_no_trade_exchange_with_amendment(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    context_evidence = _evidence("evidence:base-context")
    context_claim = _claim(
        "claim:base-context",
        "evidence:base-context",
        subjects=["market:korea"],
        statement="Base context only.",
        claim_type="market_context",
        explicit_trading_material=False,
    )
    _append_generation(store, _request(
        "knowledge-generation:base-context",
        claims=[context_claim],
        evidence=[context_evidence],
    ))
    exchange = tmp_path / "exchange"
    initial = build_session_materialization_preview(
        store, session_date=SESSION, exchange_root=exchange, now=T0,
    )
    assert initial["plan"]["initialization"]["session_disposition"] == "NO_TRADE_SESSION"
    apply_session_materialization(initial, store, exchange_root=exchange)
    brief_path = exchange / SESSION / f"events/authority-{SESSION}/0001-SessionBrief/manifest.json"
    original_brief = brief_path.read_bytes()

    trading_evidence = _evidence("evidence:theme-trading")
    trading_claim = _claim(
        "claim:theme-trading",
        "evidence:theme-trading",
        subjects=["theme:cybersecurity"],
        statement="Theme trading material selected semantically after the base no-trade brief.",
        explicit_trading_material=False,
    )
    _append_generation(store, _request(
        "knowledge-generation:theme-trading",
        claims=[context_claim, trading_claim],
        evidence=[context_evidence, trading_evidence],
    ))

    preview = build_session_materialization_preview(
        store,
        session_date=SESSION,
        exchange_root=exchange,
        candidate_selections=[{"symbol": "005930", "claim_ids": ["claim:theme-trading"]}],
        now=T1,
    )
    assert preview["plan"]["initialization"] is None
    assert preview["changes"]["candidate_adds"] == 1
    assert preview["candidate_symbols"] == ["005930"]
    result = apply_session_materialization(preview, store, exchange_root=exchange)
    assert result["status"] == "applied"
    assert brief_path.read_bytes() == original_brief

    reloaded = SessionAuthorityProducer.from_exchange(exchange, SESSION)
    assert len(reloaded.events) == 2
    assert reloaded.events[1].manifest["event_type"] == "SessionBriefAmendment"
    assert reloaded.authority_state()["records"][f"knowledge-idea:{SESSION}:005930"]["candidate_ref"]["canonical_symbol"] == "005930"


def test_preview_is_bound_to_exact_exchange_target(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = _evidence("evidence:target")
    _append_generation(store, _request(
        "knowledge-generation:target",
        claims=[_claim(
            "claim:target",
            "evidence:target",
            subjects=["asset:005930"],
            statement="Target binding candidate.",
        )],
        evidence=[evidence],
    ))
    first_root = tmp_path / "exchange-a"
    second_root = tmp_path / "exchange-b"
    preview = build_session_materialization_preview(
        store,
        session_date=SESSION,
        exchange_root=first_root,
        now=T0,
    )
    with pytest.raises(SessionMaterializationError, match="session_materialization_preview_stale"):
        apply_session_materialization(preview, store, exchange_root=second_root)


def test_generic_asset_mention_is_context_only_unless_caller_selects_symbol(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = _evidence("evidence:generic")
    generic = _claim(
        "claim:generic",
        "evidence:generic",
        subjects=["asset:196170", "theme:biotech"],
        statement="A generic sector view may mention the asset without granting candidate authority.",
        claim_type="attributed_sector_view",
        explicit_trading_material=False,
    )
    _append_generation(store, _request(
        "knowledge-generation:generic",
        claims=[generic],
        evidence=[evidence],
    ))
    exchange = tmp_path / "exchange"

    conservative = build_session_materialization_preview(
        store, session_date=SESSION, exchange_root=exchange, now=T0
    )
    assert conservative["candidate_symbols"] == []
    assert conservative["candidate_selection"] == "explicit_trading_material_only"

    selected = build_session_materialization_preview(
        store,
        session_date=SESSION,
        exchange_root=exchange,
        candidate_symbols=["196170"],
        now=T0,
    )
    assert selected["candidate_symbols"] == ["196170"]
    assert selected["candidate_selection"] == "caller_semantic_selection"

    with pytest.raises(SessionMaterializationError, match="session_materialization_candidate_not_supported"):
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            candidate_symbols=["005930"],
            now=T0,
        )


def test_trading_material_without_candidate_authority_requires_semantic_selection(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = _evidence("evidence:ambiguous")
    ambiguous = _claim(
        "claim:ambiguous",
        "evidence:ambiguous",
        subjects=["asset:196170", "theme:biotech"],
        statement="This is trading material, but candidate authority was not selected semantically.",
        explicit_trading_material=False,
    )
    _append_generation(store, _request(
        "knowledge-generation:ambiguous",
        claims=[ambiguous],
        evidence=[evidence],
    ))
    exchange = tmp_path / "exchange"

    with pytest.raises(SessionMaterializationError) as error:
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            now=T0,
        )
    assert error.value.code == "session_materialization_semantic_selection_required"
    assert error.value.details == {
        "session_date": SESSION,
        "claim_ids": ["claim:ambiguous"],
        "supported_symbols": ["196170"],
    }
    assert not exchange.exists()

    with pytest.raises(SessionMaterializationError, match="session_materialization_semantic_selection_required"):
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            candidate_symbols=[],
            now=T0,
        )

    selected = build_session_materialization_preview(
        store,
        session_date=SESSION,
        exchange_root=exchange,
        candidate_symbols=["196170"],
        now=T0,
    )
    assert selected["candidate_symbols"] == ["196170"]
    assert selected["plan"]["initialization"]["session_disposition"] == "TRADE_SESSION"


def test_theme_only_trading_material_never_silently_publishes_no_trade_session(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = _evidence("evidence:theme-only")
    context_evidence = _evidence("evidence:theme-context")
    theme_only = _claim(
        "claim:theme-only",
        "evidence:theme-only",
        subjects=["theme:semiconductor", "theme:cybersecurity"],
        statement="Theme-level trading material still needs semantic candidate selection.",
        explicit_trading_material=False,
    )
    context_only = _claim(
        "claim:theme-context",
        "evidence:theme-context",
        subjects=["market:korea"],
        statement="Context cannot be used as semantic candidate evidence.",
        claim_type="market_context",
        explicit_trading_material=False,
    )
    _append_generation(store, _request(
        "knowledge-generation:theme-only",
        claims=[theme_only, context_only],
        evidence=[evidence, context_evidence],
    ))
    exchange = tmp_path / "exchange"

    with pytest.raises(SessionMaterializationError) as error:
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            now=T0,
        )

    assert error.value.code == "session_materialization_semantic_selection_required"
    assert error.value.details == {
        "session_date": SESSION,
        "claim_ids": ["claim:theme-only"],
        "supported_symbols": [],
    }
    assert not exchange.exists()

    with pytest.raises(SessionMaterializationError, match="session_materialization_candidate_claim_not_supported"):
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            candidate_selections=[{"symbol": "005930", "claim_ids": ["claim:missing"]}],
            now=T0,
        )

    with pytest.raises(SessionMaterializationError, match="session_materialization_candidate_claim_not_trading_material"):
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            candidate_selections=[{"symbol": "005930", "claim_ids": ["claim:theme-context"]}],
            now=T0,
        )

    with pytest.raises(SessionMaterializationError, match="session_materialization_candidate_selection_conflict"):
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            candidate_symbols=["005930"],
            candidate_selections=[{"symbol": "005930", "claim_ids": ["claim:theme-only"]}],
            now=T0,
        )

    with pytest.raises(SessionMaterializationError, match="session_materialization_candidate_symbol_unverified"):
        build_session_materialization_preview(
            store,
            session_date=SESSION,
            exchange_root=exchange,
            candidate_selections=[{"symbol": "999999", "claim_ids": ["claim:theme-only"]}],
            now=T0,
        )

    selected = build_session_materialization_preview(
        store,
        session_date=SESSION,
        exchange_root=exchange,
        candidate_selections=[{"symbol": "005930", "claim_ids": ["claim:theme-only"]}],
        now=T0,
    )
    assert selected["candidate_symbols"] == ["005930"]
    assert selected["candidate_selections"] == [
        {"symbol": "005930", "claim_ids": ["claim:theme-only"]}
    ]
    assert selected["candidate_selection"] == "caller_semantic_claim_selection"
    initialization = selected["plan"]["initialization"]
    assert initialization["session_disposition"] == "TRADE_SESSION"
    assert initialization["candidate_ideas"][0]["candidate_ref"]["canonical_symbol"] == "005930"
    assert initialization["candidate_ideas"][0]["provenance"]["source_locator"] == "knowledge:claim:claim:theme-only"
    material_by_fact = {
        material["supporting_facts"][0]["text"]: material
        for material in selected["plan"]["context_payload"]["materials"]
    }
    assert material_by_fact[theme_only["statement"]]["related_idea_ids"] == [
        f"knowledge-idea:{SESSION}:005930"
    ]


def test_expired_or_different_day_claim_never_enters_session(tmp_path: Path) -> None:
    store = NativeKnowledgeStore(tmp_path / "knowledge")
    evidence = _evidence("evidence:old")
    claim = _claim(
        "claim:old", "evidence:old",
        subjects=["asset:005930"],
        statement="Old material must not leak into today.",
        applicability="stale",
    )
    request = _request("knowledge-generation:old", claims=[claim], evidence=[evidence])
    _append_generation(store, request)
    with pytest.raises(SessionMaterializationError, match="session_materialization_no_applicable_claims"):
        build_session_materialization_preview(store, session_date=SESSION, exchange_root=tmp_path / "exchange", now=T2)
