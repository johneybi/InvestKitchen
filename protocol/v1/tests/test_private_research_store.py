from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta

import pytest

from protocol.v1.runtime.private_research import PrivateResearchRejected, PrivateResearchStore, instant


ACCOUNT = {"portfolio_id": "portfolio-alpha", "account_id": "account-alpha"}
OTHER = {**ACCOUNT, "account_id": "account-beta"}
DAY, NEXT = "2026-11-20", "2026-11-23"
CUTOFF = f"{DAY}T07:00:00+09:00"
SAVED = instant(f"{DAY}T17:00:00+09:00")
PIN = {"thesis_id": "synthetic:orders-thesis", "version": 1}


def condition(request_id="obs-1", scope=ACCOUNT, **fields):
    return {**scope, "request_id": request_id, "kind": "observation", "record": {
        "condition_id": "check:close", "symbol": "000001", "market": "KR", "venue": "KRX", "currency": "KRW",
        "kind": "last_price", "comparator": ">=", "threshold": "20000", "reference_edition_id": "edition:preopen",
        "reference_as_of": CUTOFF, "reference_sha256": "a" * 64, "check_on": NEXT, "research": PIN, **fields,
    }}


def briefing(phase="preopen", request_id="brief-1"):
    return {**ACCOUNT, "request_id": request_id, "kind": "briefing", "record": {
        "phase": phase, "trade_date": DAY, "as_of": CUTOFF,
        "edition": {"edition_id": "edition:preopen", "baseline_edition_id": "edition:preopen",
                    "previous_intraday_edition_id": None, "parent_edition_id": None,
                    "available_at": CUTOFF, "sha256": "a" * 64},
        "context": {"observation": {"observation_id": "position:old", "observed_at": f"{DAY}T06:40:00+09:00",
                                    "positions": [{"instrument_id": "KRX:000001", "quantity": 7, "previous_close": 19000}]},
                    "plan_status": "pinned", "plans": [{"plan_id": "fixture:plan", "version": "v1", "available_at": CUTOFF}]},
        "research": [PIN], "priorities": [{"instrument_id": "KRX:000001", "reason": "선택 계좌의 당시 관찰 1순위"}],
        "notes": ["합성 비공개 브리핑"],
    }}


def test_windows_compatible_store_isolates_scope_and_replays_the_approved_copy(tmp_path):
    store = PrivateResearchStore(tmp_path / "private")
    old = briefing()
    later = deepcopy(old)
    later["request_id"] = "brief-2"
    later["record"]["context"]["plans"][0]["version"] = "v2"
    later["record"]["context"]["observation"]["positions"][0]["quantity"] = 3
    status, original = store._save("owner", old, SAVED + timedelta(minutes=5), lambda: SAVED)
    assert status == "applied"
    clock = SAVED + timedelta(minutes=2)
    store._save("owner", later, clock + timedelta(minutes=5), lambda: clock)
    fresh = PrivateResearchStore(store.root)
    assert fresh.read("owner", "briefing", **ACCOUNT, day=DAY, as_of=SAVED.isoformat())["items"] == [original]
    assert fresh.read("owner", "briefing", **ACCOUNT, day=DAY, limit=1)["truncated"] is True
    assert fresh.read("owner", "briefing", **ACCOUNT, request_id="brief-1")["saved"] == original
    assert fresh.read("owner", "briefing", **OTHER, request_id="brief-1")["status"] == "not_found"
    assert fresh.read("other-owner", "briefing", **ACCOUNT)["items"] == []


def test_request_retry_is_serialized_and_failed_write_is_atomic(tmp_path):
    store = PrivateResearchStore(tmp_path / "private")
    update = condition()
    deadline = SAVED + timedelta(minutes=5)
    with ThreadPoolExecutor(max_workers=2) as worker:
        statuses = list(worker.map(lambda _: store._save("owner", update, deadline, lambda: SAVED)[0], range(2)))
    assert sorted(statuses) == ["already_saved", "applied"]
    with pytest.raises(PrivateResearchRejected, match="request_id_conflict"):
        store._save("owner", condition(threshold="30000"), deadline, lambda: SAVED)
    with pytest.raises(PrivateResearchRejected, match="approval_expired"):
        store._save("owner", condition("late"), deadline, lambda: deadline)
    assert len(store.read("owner", "observation", **ACCOUNT, day=NEXT)["items"]) == 1
