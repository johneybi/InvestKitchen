from __future__ import annotations

import json
from statistics import median
from time import perf_counter

import pytest

from protocol.v1.adapters.common import digest, timepoint
from protocol.v1.runtime.knowledge_source_intake import SOURCE_EXCERPT
from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.reference_composition import build_reference_gateway
from protocol.v1.tests.test_mcp_stdio import _request as mcp_request
from protocol.v1.tests.test_native_knowledge_store import PROTOCOL, ROOT, _request, _synthetic_bundle, _validate
from protocol.v1.transport.mcp_stdio import TradeMindMCPServer
from protocol.v1.transport.stdio_rpc import LocalToolRouter


def _claim(suffix, statement, **changes):
    return {
        **_request()["claims"][0],
        "claim_id": f"claim:pasted:{suffix}",
        "evidence_refs": [f"evidence:excerpt:{suffix}"],
        "statement": statement,
        "subject_refs": ["가상냉각"],
        "conditions": ["납품 확인"],
        "speaker": "모의 멘토",
        "effective_at": timepoint("2026-09-17", precision="date_only"),
        "valid_until": timepoint("2026-09-20"),
        "applicability_status": "conditional",
        **changes,
    }


def _evidence(claim, **clocks):
    return {
        **_request()["evidence"][0],
        "evidence_id": claim["evidence_refs"][0],
        "evidence_kind": SOURCE_EXCERPT,
        "source": {"source_type": "mentor_note", "provider_or_publisher": "합성연구실",
                   "document_id": "source:synthetic", "speaker": claim["speaker"]},
        "content_ref_or_value": claim["statement"],
        "source_locator": f"lines 3-3, chars [7,{7 + len(claim['statement'])})",
        **clocks,
    }


def _append(native, name, committed, claims, evidence=None, **request_changes):
    request = {
        **_request(generation_id=name), "current_state": {}, "claims": claims,
        "evidence": evidence if evidence is not None else [_evidence(claim) for claim in claims],
        **request_changes,
    }
    row = {"journal_version": 1, "generation_id": name, "committed_at": timepoint(committed),
           "payload_digest": digest(request), "request": request}
    native.root.mkdir(exist_ok=True)
    native.lock_path.touch(exist_ok=True)
    with native.journal_path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _gateway(native, personal=None):
    return build_reference_gateway(
        runtime_root=ROOT, manifest=PROTOCOL / "fixtures/full-reference.instance.json",
        personal_data_root=personal, native_store_root=native.root,
    )


@pytest.mark.parametrize("with_bundle", [False, True])
def test_scoped_search_reaches_beyond_top_fifty_across_both_native_routers(tmp_path, with_bundle):
    native = NativeKnowledgeStore(tmp_path / "native")
    personal = _synthetic_bundle(tmp_path / "personal") if with_bundle else None
    target = _claim("target", "냉각 납품 확인")
    competing = [_claim(f"wrong-subject-{i}", "냉 냉 냉", subject_refs=["가상열"]) for i in range(55)]
    competing += [
        _claim("wrong-horizon", "냉 냉 냉", horizon="intraday"),
        _claim("wrong-status", "냉 냉 냉", applicability_status="expired"),
        _claim("wrong-period", "냉 냉 냉", effective_at=timepoint("2026-09-18")),
        _claim("imprecise-period", "냉 냉 냉", effective_at=timepoint("2026-09-17", precision="unknown")),
    ]
    _append(native, "synthetic-ranking", "2026-09-18T02:00:00Z", [*competing, target])
    gateway = _gateway(native, personal)
    unscoped = gateway.search_knowledge("냉", limit=50)["data"]
    assert unscoped["matched_count"] == 60 and unscoped["truncated"]
    assert target["claim_id"] not in {row["claim_id"] for row in unscoped["results"]}
    args = {
        "query": "냉", "limit": 1,
        "filters": {"subject_ref": "가상냉각", "from": "2026-09-17", "to": "2026-09-17",
                    "as_of": "2026-09-19T09:00:00+09:00", "horizon": "session",
                    "applicability_status": "conditional"},
    }
    local = LocalToolRouter(gateway).handle_request({
        "request_id": 1, "method": "tools.call", "params": {"name": "search_knowledge", "arguments": args},
    })
    modern = TradeMindMCPServer(gateway).handle_request(
        mcp_request("tools/call", {"name": "search_knowledge", "arguments": args}),
    )["result"]
    result = local["result"]
    _validate(result, "capability-result.schema.json")
    assert not modern["isError"] and modern["structuredContent"]["data"] == result["data"]
    data = result["data"]
    assert data["result_count"] == data["matched_count"] == 1 and data["truncated"] is False
    assert data["results"][0]["claim_id"] == target["claim_id"]
    assert data["results"][0]["evidence"][0]["source_locator"] == _evidence(target)["source_locator"]
    assert data["generation_id"] is None  # One claim in the generation has unknown effective time.
    current_filters = {key: value for key, value in args["filters"].items() if key != "as_of"}
    assert gateway.search_knowledge("냉", filters=current_filters)["data"]["matched_count"] == 1
    capped = gateway.search_knowledge("냉", limit=1, filters={"subject_ref": "가상냉각"})["data"]
    assert capped["result_count"] == 1 and capped["matched_count"] == 5 and capped["truncated"]
    assert gateway.search_knowledge(target["claim_id"])["data"]["result_count"] == 1
    invalid = LocalToolRouter(gateway).handle_request({
        "request_id": 2, "method": "tools.call", "params": {
            "name": "search_knowledge", "arguments": {**args, "filters": {"as_of": "2026-09-17T00:00:00"}},
        },
    })
    assert invalid["error"]["code"] == "invalid_arguments"


def test_historical_revision_and_metadata_wait_for_publication_and_acquisition(tmp_path):
    native = NativeKnowledgeStore(tmp_path / "native")
    personal = _synthetic_bundle(tmp_path / "personal")
    original = _claim("original", "냉각 기존 조건")
    _append(native, "original-generation", "2026-09-18T00:00:00Z", [original])
    prior = {**original, "registration_state": "superseded"}
    revision = _claim("correction", "냉각 정정 조건", supersedes_claim_id=original["claim_id"],
                      applicability_status="expired")
    sibling = _claim("sibling", "냉각 독립 자료", subject_refs=["가상열"])
    _append(native, "correction-generation", "2026-09-18T01:00:00Z", [prior, revision, sibling], [
        _evidence(prior),
        _evidence(revision, published_at=timepoint("2026-09-19", precision="date_only"),
                  retrieved_at=timepoint("2026-09-20T00:00:00Z"), recorded_at=timepoint("2026-09-20T01:00:00Z")),
        _evidence(sibling),
    ])
    _append(native, "future-status-generation", "2026-09-21T00:00:00Z",
            [{**revision, "applicability_status": "unresolved", "supersedes_claim_id": original["claim_id"]}, prior])
    gateway = _gateway(native, personal)

    def search(cutoff, *, query="냉", subject="가상냉각", **filters):
        return gateway.search_knowledge(query, filters={"as_of": cutoff, "subject_ref": subject, **filters})

    before_commit = search("2026-09-17T23:59:59Z")
    assert before_commit["data"]["results"] == [] and before_commit["data"]["generation_id"] is None
    assert before_commit["provenance"] == []
    assert "knowledge_baseline_history_unavailable" in {gap["gap_code"] for gap in before_commit["gaps"]}
    assert "baseline" not in json.dumps(before_commit["provenance"])

    for cutoff in ("2026-09-18T00:59:59Z", "2026-09-19T12:00:00Z", "2026-09-20T00:59:59Z"):
        historic = search(cutoff, applicability_status="conditional")
        item, = historic["data"]["results"]
        assert historic["data"]["generation_id"] == "original-generation"
        assert [entry["source_id"] for entry in historic["provenance"]] == ["original-generation"]
        assert item["claim_id"] == original["claim_id"] and item["registration_state"] == "canonical"
        assert "prior_revision" not in item and "supersedes_claim_id" not in item
        assert search(cutoff, applicability_status="expired")["data"]["results"] == []
        assert search(cutoff, query=revision["claim_id"])["data"]["results"] == []
        serialized = json.dumps(historic, ensure_ascii=False)
        assert all(value not in serialized for value in (
            revision["statement"], revision["claim_id"], "correction-generation", "future-status-generation",
        ))
    assert search("2026-09-19T12:00:00Z", subject="가상열")["data"]["results"][0]["claim_id"] == sibling["claim_id"]

    after = search("2026-09-20T01:00:00Z", applicability_status="expired")
    hit, = after["data"]["results"]
    assert after["data"]["generation_id"] == "correction-generation"
    assert hit["claim_id"] == revision["claim_id"] and hit["applicability_status"] == "expired"
    assert hit["prior_revision"]["registration_state"] == "superseded"
    assert hit["prior_revision"]["evidence"] == search("2026-09-18", query=original["claim_id"])["data"]["results"][0]["evidence"]
    assert search("2026-09-20T01:00:00Z", query=original["claim_id"])["data"]["results"][0]["registration_state"] == "superseded"
    assert search("2026-09-21T00:00:00Z", applicability_status="unresolved")["data"]["result_count"] == 1


@pytest.mark.parametrize("field", ["published_at", "retrieved_at", "recorded_at", "observed_at"])
def test_each_source_clock_can_withhold_a_claim_and_generation(tmp_path, field):
    native = NativeKnowledgeStore(tmp_path / "native")
    known = _claim("known", "냉각 기존 조건")
    _append(native, "known-generation", "2026-09-18T00:00:00Z", [known])
    gateway = _gateway(native)
    filters = {"as_of": "2026-09-18T12:00:00Z"}
    before = gateway.search_knowledge("냉", filters=filters)
    future = _claim("future", "냉 다음 자료")
    clocks = {field: timepoint("2026-09-19T00:00:00Z")}
    if field == "retrieved_at":
        clocks["recorded_at"] = timepoint("2026-09-19T01:00:00Z")
    _append(native, "new-generation", "2026-09-18T01:00:00Z", [future], [_evidence(future, **clocks)])

    historic = gateway.search_knowledge("냉", filters=filters)
    for key in ("data", "provenance", "warnings", "gaps"):
        assert historic[key] == before[key]
    assert gateway.search_knowledge("냉", filters={"as_of": "2026-09-19"})["data"]["matched_count"] == 2


@pytest.mark.parametrize("size", [64, 512])
def test_small_journal_lookup_cost_and_recall(tmp_path, size):
    native = NativeKnowledgeStore(tmp_path / "native")
    rivals = [_claim(f"rival-{i}", "냉 냉 냉", subject_refs=["가상열"]) for i in range(size - 1)]
    last = _claim("target", "냉각 계약 확인")
    claims = [*rivals, last]
    for start in range(0, size, 16):
        _append(native, f"synthetic-benchmark-{start}", "2026-09-18T00:00:00Z", claims[start:start + 16])
    router = LocalToolRouter(_gateway(native))
    assert router.call_tool("search_knowledge", {"query": "냉", "limit": 1})["data"]["results"][0]["claim_id"] != last["claim_id"]
    for label, filters in [
        ("current", {"subject_ref": "가상냉각"}),
        ("as_of", {"subject_ref": "가상냉각", "as_of": "2026-09-18"}),
    ]:
        args = {"query": "냉", "limit": 1, "filters": filters}
        samples = []
        for _ in range(20):
            start_time = perf_counter()
            data = router.call_tool("search_knowledge", args)["data"]
            samples.append((perf_counter() - start_time) * 1000)
            assert data["matched_count"] == 1 and data["results"][0]["claim_id"] == last["claim_id"]
        print(f"{size} claims {label}: recall@1 20/20, p50 {median(samples):.1f} ms, p95 {sorted(samples)[18]:.1f} ms")
