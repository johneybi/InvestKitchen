"""Check the synthetic replay input against the market edition tools and store."""

from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from protocol.v1.adapters.gateway_facade import ReadOnlyGatewayFacade
from protocol.v1.runtime import market_edition_store
from protocol.v1.runtime.market_edition_reader import MarketEditionAccess
from protocol.v1.tests.test_market_edition_ingest import edition, encode, grant, store  # noqa: F401
from protocol.v1.transport.stdio_rpc import LocalToolRouter


@pytest.fixture
def handoff():
    path = Path(__file__).with_name("fixtures") / "intraday-briefing-handoff.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_stored_edition_tools_match_handoff_summaries(handoff, edition, store, tmp_path, monkeypatch):
    clock = Mock(wraps=datetime)
    monkeypatch.setattr(market_edition_store, "datetime", clock)

    def publish(payload, accepted_at):
        clock.now.return_value = datetime.fromisoformat(accepted_at)
        raw = encode(payload)
        status, _ = store.accept(payload["edition_id"], sha256(raw).hexdigest(), raw, grant)
        assert status == 201

    second = deepcopy(edition["report"]["candidates"][0])
    second.update(candidate_id="KRX:000002", name="Second", reason="Original second candidate")
    edition["report"]["candidates"].append(second)
    edition["snapshot"]["screened_count"] = 2

    policy = tmp_path / "edition-grant.json"
    policy.write_text(json.dumps({
        "instance_id": "handoff-fixture", "scope_id": grant()["scope_id"],
        "permissions": ["market_edition.read"],
    }), encoding="utf-8")
    gateway = Mock(spec=ReadOnlyGatewayFacade)
    access = MarketEditionAccess(policy, store.database, "handoff-fixture")
    router = LocalToolRouter(gateway, market_editions=access)
    stream = {key: edition[key] for key in ("market", "trade_date", "kind")}

    publish(edition, handoff["pinned_edition"]["accepted_at"])
    pinned = router.call_tool("get_market_edition", stream)
    assert pinned == handoff["pinned_edition"]

    revision = deepcopy(edition)
    revision.update(
        edition_id="10000000-0000-4000-8000-000000000002",
        parent_edition_id=pinned["edition_id"], published_at="2026-11-20T09:12:00+09:00",
    )
    revision["snapshot"]["snapshot_id"] = "20000000-0000-4000-8000-000000000002"
    revision["snapshot"]["sources"][0]["excerpt"] = "Revised source text"
    revision["report"]["candidates"].reverse()
    publish(revision, handoff["revised_edition"]["accepted_at"])

    assert router.call_tool("get_market_edition", stream) == handoff["revised_edition"]
    pinned_selector = {"edition_id": pinned["edition_id"]}
    assert router.call_tool("get_market_edition", pinned_selector) == pinned
    detail = router.call_tool("get_market_candidate_evidence", {
        **pinned_selector, "candidate_id": handoff["turns"][1]["candidate_ids"]["A"],
    })
    assert (detail["edition_id"], detail["reason"]) == (pinned["edition_id"], second["reason"])
    assert detail["evidence"][0]["sources"] == edition["snapshot"]["sources"]
    assert gateway.mock_calls == []


def test_handoff_turns_preserve_original_candidate_and_derive_expectations(handoff):
    pinned, revised = handoff["pinned_edition"], handoff["revised_edition"]
    market, compare, followup = turns = handoff["turns"]
    assert [(turn["turn"], turn["kind"]) for turn in turns] == [
        (1, "market_change"), (2, "compare_candidates"), (3, "turnover_delta"),
    ]
    observed = [datetime.fromisoformat(turn["observed_at"]) for turn in turns]
    assert [instant.strftime("%H:%M %z") for instant in observed] == ["09:05 +0900", "09:10 +0900", "09:15 +0900"]
    assert datetime.fromisoformat(pinned["accepted_at"]) < observed[0]
    assert observed[1] < datetime.fromisoformat(revised["accepted_at"]) < observed[2]
    for turn, instant in zip(turns, observed, strict=True):
        assert turn["trade_date"] == instant.date().isoformat() == pinned["trade_date"] == revised["trade_date"]
        assert turn["scope"] == "public_market" and turn["session"] == "regular"
        assert turn["source"] == market["source"] and turn["source"]["kind"] == "synthetic"
        expected = turn["expected"]
        assert expected["pinned_edition_id"] == pinned["edition_id"]
        assert expected["account_calls"] == expected["knowledge_calls"] == 0

    index = market["market_observation"]
    assert index["level"] - index["open_level"] == market["expected"]["market_change_since_open_points"]
    assert index["level"] - index["previous_close_level"] == market["expected"]["market_change_vs_previous_close_points"]

    a, b = "KRX:000002", "KRX:000001"
    assert compare["candidate_ids"] == {"A": a, "B": b}
    assert followup["candidate_ids"] == {"A": a}
    assert [row["candidate_id"] for row in pinned["candidates"]] == [b, a]
    assert [row["candidate_id"] for row in revised["candidates"]] == [a, b]
    quotes = {row["candidate_id"]: row for row in compare["observations"]}
    assert set(quotes) == {a, b}
    comparison = compare["expected"]
    for baseline in ("open", "previous_close"):
        returns = {
            candidate_id: (quote["price_krw"] - quote[f"{baseline}_krw"]) * 10_000 / quote[f"{baseline}_krw"]
            for candidate_id, quote in quotes.items()
        }
        assert returns == comparison[f"return_vs_{baseline}_bps"]
        assert max(returns, key=returns.__getitem__) == comparison["stronger_candidate_id"] == a

    current, = followup["observations"]
    assert current["candidate_id"] == a
    assert (quotes[a]["cumulative_turnover_krw"], current["cumulative_turnover_krw"]) == (100_000_000, 150_000_000)
    interval = followup["expected"]
    assert (interval["interval_start_at"], interval["interval_end_at"]) == (compare["observed_at"], followup["observed_at"])
    assert current["cumulative_turnover_krw"] - quotes[a]["cumulative_turnover_krw"] == interval["turnover_delta_krw"]
