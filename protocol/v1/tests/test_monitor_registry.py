from __future__ import annotations

from datetime import datetime, timezone

import pytest

from protocol.v1.runtime.monitor_registry import (
    MonitorRegistryError,
    MonitorRegistryStore,
    apply_monitor_update,
    build_monitor_update_preview,
    normalize_monitor,
)


NOW = datetime(2026, 9, 23, 3, 30, tzinfo=timezone.utc)


def _price_monitor(**overrides):
    value = {
        "title": "테크윙 5만원 돌파",
        "status": "active",
        "source": {"kind": "symbols", "symbols": ["089030"]},
        "rule": {"kind": "price_threshold", "direction": "above", "price": "50000", "trigger_mode": "crossing"},
        "delivery": {"channels": ["telegram"]},
        "source_ref": "user:chat:monitor-request",
    }
    value.update(overrides)
    return value


def test_monitor_normalization_resolves_canonical_krx_symbol() -> None:
    row = normalize_monitor(_price_monitor(source={"kind": "symbols", "symbols": ["테크윙"]}), now=NOW)
    assert row["source"]["symbols"] == ["089030"]
    assert row["rule"]["price"] == "50000"
    assert row["monitor_id"].startswith("monitor:")


def test_monitor_rejects_unresolved_or_non_runtime_symbol() -> None:
    with pytest.raises(MonitorRegistryError, match="monitor_symbol_unresolved"):
        normalize_monitor(_price_monitor(source={"kind": "symbols", "symbols": ["없는종목"]}), now=NOW)


def test_monitor_store_preview_apply_and_disable(tmp_path) -> None:
    store = MonitorRegistryStore(tmp_path / "monitors")
    preview = build_monitor_update_preview(store, {"action": "upsert", "monitor": _price_monitor()}, now=NOW)
    assert preview["status"] == "review_required"
    result = apply_monitor_update(store, preview)
    assert result["status"] == "applied"
    monitor_id = result["monitor_id"]
    assert store.list_monitors()[0]["status"] == "active"

    disable = build_monitor_update_preview(store, {
        "action": "disable",
        "monitor_id": monitor_id,
        "source_ref": "user:chat:disable-monitor",
    }, now=NOW)
    result = apply_monitor_update(store, disable)
    assert result["monitor_status"] == "disabled"


def test_session_candidate_momentum_monitor_is_supported() -> None:
    row = normalize_monitor({
        "title": "오늘 재료 종목 급등",
        "source": {"kind": "session_candidates", "session_scope": "current"},
        "rule": {
            "kind": "momentum_volume",
            "window_minutes": 3,
            "min_price_change_pct": "1.2",
            "volume_baseline_bars": 10,
            "min_volume_ratio": "2.5",
            "cooldown_seconds": 600,
            "repeat_while_true": True,
        },
        "delivery": {"channels": ["telegram"]},
        "source_ref": "system:session-material-monitor",
    }, now=NOW)
    assert row["source"] == {"kind": "session_candidates", "session_scope": "current"}
    assert row["rule"]["kind"] == "momentum_volume"
