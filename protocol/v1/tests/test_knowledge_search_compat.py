from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest

from protocol.v1.adapters.gateway_facade import ReadOnlyGatewayFacade
from protocol.v1.runtime.knowledge_search import KnowledgeSearchFilterError, KnowledgeSearchFilters, known_by
from protocol.v1.transport.stdio_rpc import LocalToolRouter


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("filters", [
    [], {"subject": "가상냉각"}, {"subject_ref": " "}, {"applicability_status": "active"},
    {"as_of": "2026-09-16T12:00:00"}, {"from": "2026-09-17", "to": "2026-09-16"},
    {"as_of": "2026-09-16T12:00:00+00:60"}, {"from": "2026-02-30"},
])
def test_invalid_filters_fail_closed(filters):
    with pytest.raises(KnowledgeSearchFilterError):
        KnowledgeSearchFilters.parse(filters)


def test_date_bounds_do_not_equate_a_date_to_an_intraday_instant():
    point = {"value": "2026-09-16", "precision": "date_only"}
    intraday = KnowledgeSearchFilters.parse({"as_of": "2026-09-16T23:59:00Z"}).as_of
    end_of_day = KnowledgeSearchFilters.parse({"as_of": "2026-09-16"}).as_of
    assert not known_by(point, intraday)
    assert known_by(point, end_of_day)
    assert known_by({"value": "2026-09-16T23:59:00+09:00", "precision": "date_only"}, intraday)
    assert not known_by({**point, "precision": "unknown"}, end_of_day)
    row = {"effective_at": point}
    assert KnowledgeSearchFilters.parse({"from": "2026-09-16", "to": "2026-09-16"}).matches(row)
    assert not KnowledgeSearchFilters.parse({"from": "2026-09-16T00:00:01Z"}).matches(row)
    assert not KnowledgeSearchFilters.parse({"to": "2026-09-16T23:59:59Z"}).matches(row)
    assert not KnowledgeSearchFilters.parse({"to": "2026-09-16"}).matches({})


def test_legacy_gateway_applies_filters_and_marks_historical_snapshot_gap(tmp_path):
    knowledge = tmp_path / "knowledge"
    (knowledge / "events").mkdir(parents=True)
    (knowledge / "views").mkdir()
    (knowledge / "views" / "public_manifest.json").write_text(
        '{"generation_id":"synthetic-current-view"}', encoding="utf-8",
    )
    wanted = {
        "claim_id": "synthetic-claim", "claim": "냉각 계약이 확인되면 검토", "subject": "가상냉각",
        "speaker": "가상 멘토", "time_horizon": "swing", "applicability_status": "conditional",
        "effective_at": "2026-09-16", "effective_at_precision": "date_only", "source_locator": "lines 3-3",
    }
    rows = [{**wanted, "claim_id": f"other-{i}", "claim": "냉 냉 냉 냉", **change}
            for i, change in enumerate((
                {"subject": "가상열"}, {"time_horizon": "intraday"},
                {"applicability_status": "expired"}, {"effective_at": "2026-09-17"},
            ))]
    (knowledge / "events" / "claims.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in [*rows, wanted]), encoding="utf-8",
    )
    gateway = ReadOnlyGatewayFacade(workspace=tmp_path, manifest=ROOT / "fixtures/full-reference.instance.json")
    router = LocalToolRouter(gateway)
    args = {
        "query": "냉", "limit": 1,
        "filters": {"subject_ref": unicodedata.normalize("NFD", "가상냉각"), "from": "2026-09-16",
                    "to": "2026-09-16", "horizon": "swing", "applicability_status": "conditional"},
    }
    unscoped = gateway.search_knowledge("냉", limit=1)["data"]
    assert unscoped["truncated"] and unscoped["matched_count"] == 5
    assert unscoped["results"][0]["claim_id"] != "synthetic-claim"
    selected = router.call_tool("search_knowledge", args)["data"]
    assert selected["matched_count"] == 1 and not selected["truncated"]
    assert selected["results"][0]["claim_id"] == "synthetic-claim"
    assert gateway.search_knowledge("synthetic-claim")["data"]["result_count"] == 1
    historic = router.call_tool("search_knowledge", {**args, "filters": {**args["filters"], "as_of": "2026-09-16"}})
    assert historic["status"] == "partial"
    assert historic["data"]["results"] == [] and historic["data"]["generation_id"] is None
    assert historic["provenance"] == []
    assert "knowledge_legacy_history_unavailable" in {gap["gap_code"] for gap in historic["gaps"]}
    assert "synthetic-current-view" not in json.dumps(historic)
