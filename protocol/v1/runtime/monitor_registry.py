from __future__ import annotations

import copy
import fcntl
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping

from protocol.v1.adapters.common import canonical_json, digest, timepoint
from protocol.v1.runtime.krx_symbol_resolver import KRXSymbolResolverError, resolve_krx_securities


MONITOR_SCHEMA_VERSION = "1.0"
STORE_SCHEMA_VERSION = 1
_MONITOR_ID = re.compile(r"^[A-Za-z0-9:_-]{3,128}$")
_DECIMAL = re.compile(r"^[0-9]+(?:\.[0-9]+)?$")


class MonitorRegistryError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _positive_decimal(value: Any, *, allow_zero: bool = False) -> str:
    text = str(value or "").strip()
    if not _DECIMAL.fullmatch(text):
        raise MonitorRegistryError("monitor_decimal_invalid")
    try:
        number = Decimal(text)
    except InvalidOperation as exc:
        raise MonitorRegistryError("monitor_decimal_invalid") from exc
    if number < 0 or (number == 0 and not allow_zero):
        raise MonitorRegistryError("monitor_decimal_invalid")
    return format(number, "f")


def _canonical_symbols(values: Any) -> list[str]:
    if not isinstance(values, list) or not values or len(values) > 30:
        raise MonitorRegistryError("monitor_symbols_invalid")
    raw = [str(value or "").strip() for value in values]
    if any(not value for value in raw):
        raise MonitorRegistryError("monitor_symbols_invalid")
    try:
        result = resolve_krx_securities(raw, max_suggestions=0)
    except KRXSymbolResolverError as exc:
        raise MonitorRegistryError(exc.code) from exc
    rows = result.get("data", {}).get("results", [])
    if len(rows) != len(raw):
        raise MonitorRegistryError("monitor_symbols_invalid")
    symbols: list[str] = []
    for row in rows:
        if row.get("status") != "resolved" or row.get("trading_runtime_compatible") is not True:
            raise MonitorRegistryError("monitor_symbol_unresolved")
        symbol = str(row.get("symbol") or "")
        if symbol not in symbols:
            symbols.append(symbol)
    if not symbols:
        raise MonitorRegistryError("monitor_symbols_invalid")
    return symbols


def _valid_timepoint(value: Any, *, code: str) -> dict[str, str]:
    raw = value.get("value") if isinstance(value, Mapping) else None
    precision = value.get("precision") if isinstance(value, Mapping) else None
    if not isinstance(raw, str) or not raw or not isinstance(precision, str) or not precision:
        raise MonitorRegistryError(code)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise MonitorRegistryError(code) from exc
    if parsed.tzinfo is None:
        raise MonitorRegistryError(code)
    return {"value": raw, "precision": precision}


def normalize_monitor(value: Mapping[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise MonitorRegistryError("monitor_definition_invalid")
    allowed = {
        "monitor_id", "title", "status", "source", "rule", "delivery",
        "source_ref", "note", "created_at", "updated_at", "schema_version",
    }
    if set(value) - allowed:
        raise MonitorRegistryError("monitor_definition_invalid")

    title = str(value.get("title") or "").strip()
    if not title or len(title) > 160:
        raise MonitorRegistryError("monitor_title_invalid")
    status = str(value.get("status") or "active")
    if status not in {"active", "disabled"}:
        raise MonitorRegistryError("monitor_status_invalid")

    source = value.get("source")
    if not isinstance(source, Mapping):
        raise MonitorRegistryError("monitor_source_invalid")
    source_kind = str(source.get("kind") or "")
    if source_kind == "symbols":
        if set(source) - {"kind", "symbols"}:
            raise MonitorRegistryError("monitor_source_invalid")
        normalized_source = {"kind": "symbols", "symbols": _canonical_symbols(source.get("symbols"))}
    elif source_kind == "session_candidates":
        if set(source) - {"kind", "session_scope"}:
            raise MonitorRegistryError("monitor_source_invalid")
        session_scope = str(source.get("session_scope") or "current")
        if session_scope != "current":
            raise MonitorRegistryError("monitor_session_scope_invalid")
        normalized_source = {"kind": "session_candidates", "session_scope": session_scope}
    else:
        raise MonitorRegistryError("monitor_source_invalid")

    rule = value.get("rule")
    if not isinstance(rule, Mapping):
        raise MonitorRegistryError("monitor_rule_invalid")
    kind = str(rule.get("kind") or "")
    if kind == "price_threshold":
        if set(rule) - {"kind", "direction", "price", "trigger_mode", "trigger_on_start"}:
            raise MonitorRegistryError("monitor_rule_invalid")
        direction = str(rule.get("direction") or "")
        if direction not in {"above", "below"}:
            raise MonitorRegistryError("monitor_rule_invalid")
        trigger_mode = str(rule.get("trigger_mode") or "crossing")
        if trigger_mode not in {"crossing", "while_true"}:
            raise MonitorRegistryError("monitor_rule_invalid")
        normalized_rule = {
            "kind": kind,
            "direction": direction,
            "price": _positive_decimal(rule.get("price")),
            "trigger_mode": trigger_mode,
        }
        if "trigger_on_start" in rule:
            trigger_on_start = rule["trigger_on_start"]
            if not isinstance(trigger_on_start, bool):
                raise MonitorRegistryError("monitor_rule_invalid")
            # Keep older records byte-equivalent for the registry digest.
            normalized_rule["trigger_on_start"] = trigger_on_start
    elif kind == "momentum_volume":
        allowed_rule = {
            "kind", "window_minutes", "min_price_change_pct", "volume_baseline_bars",
            "min_volume_ratio", "cooldown_seconds", "repeat_while_true",
        }
        if set(rule) - allowed_rule:
            raise MonitorRegistryError("monitor_rule_invalid")
        try:
            window = int(rule.get("window_minutes", 3))
            baseline = int(rule.get("volume_baseline_bars", 10))
            cooldown = int(rule.get("cooldown_seconds", 600))
        except (TypeError, ValueError) as exc:
            raise MonitorRegistryError("monitor_rule_invalid") from exc
        if not 1 <= window <= 30 or not 3 <= baseline <= 60 or not 0 <= cooldown <= 3600:
            raise MonitorRegistryError("monitor_rule_invalid")
        volume_ratio = _positive_decimal(rule.get("min_volume_ratio", "2.5"))
        if Decimal(volume_ratio) < 1:
            raise MonitorRegistryError("monitor_rule_invalid")
        normalized_rule = {
            "kind": kind,
            "window_minutes": window,
            "min_price_change_pct": _positive_decimal(rule.get("min_price_change_pct", "1.2"), allow_zero=True),
            "volume_baseline_bars": baseline,
            "min_volume_ratio": volume_ratio,
            "cooldown_seconds": cooldown,
            "repeat_while_true": bool(rule.get("repeat_while_true", True)),
        }
    else:
        raise MonitorRegistryError("monitor_rule_invalid")

    delivery = value.get("delivery")
    if not isinstance(delivery, Mapping) or set(delivery) - {"channels"}:
        raise MonitorRegistryError("monitor_delivery_invalid")
    channels = delivery.get("channels")
    if not isinstance(channels, list) or not channels or len(channels) > 8:
        raise MonitorRegistryError("monitor_delivery_invalid")
    normalized_channels = list(dict.fromkeys(str(channel) for channel in channels))
    if any(channel not in {"telegram"} for channel in normalized_channels):
        raise MonitorRegistryError("monitor_delivery_invalid")

    source_ref = str(value.get("source_ref") or "").strip()
    if not source_ref or len(source_ref) > 256:
        raise MonitorRegistryError("monitor_source_ref_invalid")
    identity_material = {
        "title": title,
        "source": normalized_source,
        "rule": normalized_rule,
        "delivery": {"channels": normalized_channels},
    }
    monitor_id = str(value.get("monitor_id") or "").strip() or "monitor:" + digest(identity_material)[:24]
    if not _MONITOR_ID.fullmatch(monitor_id):
        raise MonitorRegistryError("monitor_id_invalid")

    if now is None and isinstance(value.get("updated_at"), Mapping):
        updated_at = _valid_timepoint(value.get("updated_at"), code="monitor_updated_at_invalid")
    else:
        point = now or datetime.now(timezone.utc)
        if point.tzinfo is None:
            point = point.replace(tzinfo=timezone.utc)
        updated_at = timepoint(point.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"))
    created_at = (
        _valid_timepoint(value.get("created_at"), code="monitor_created_at_invalid")
        if isinstance(value.get("created_at"), Mapping)
        else copy.deepcopy(updated_at)
    )
    normalized = {
        "schema_version": MONITOR_SCHEMA_VERSION,
        "monitor_id": monitor_id,
        "title": title,
        "status": status,
        "source": normalized_source,
        "rule": normalized_rule,
        "delivery": {"channels": normalized_channels},
        "source_ref": source_ref,
        "created_at": copy.deepcopy(created_at),
        "updated_at": updated_at,
    }
    note = value.get("note")
    if isinstance(note, str) and note.strip():
        normalized["note"] = note.strip()[:1000]
    return normalized


def _private_write(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    encoded = (canonical_json(value) + "\n").encode("utf-8")
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


class MonitorRegistryStore:
    def __init__(self, root: Path, *, read_only: bool = False) -> None:
        self.read_only = read_only
        self.root = root.expanduser().resolve()
        self.monitors_path = self.root / "monitors.json"
        self.manifest_path = self.root / "manifest.json"
        self.lock_path = self.root / ".monitor-registry.lock"

    def exists(self) -> bool:
        return self.monitors_path.is_file() and self.manifest_path.is_file()

    def _ensure(self) -> None:
        if self.exists():
            return
        if self.monitors_path.exists() or self.manifest_path.exists():
            raise MonitorRegistryError("monitor_store_incomplete")
        _private_write(self.monitors_path, [])
        _private_write(self.manifest_path, {
            "schema_version": STORE_SCHEMA_VERSION,
            "monitors_digest": digest([]),
            "mutation_history": [],
        })

    def _lock(self):
        if self.read_only:
            raise MonitorRegistryError("monitor_store_read_only")
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(self.lock_path, os.O_RDWR | os.O_CREAT, 0o600)
        handle = os.fdopen(fd, "r+")
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        return handle

    def list_monitors(self, *, include_disabled: bool = True) -> list[dict[str, Any]]:
        if not self.exists():
            if self.monitors_path.exists() or self.manifest_path.exists():
                raise MonitorRegistryError("monitor_store_incomplete")
            return []
        rows = json.loads(self.monitors_path.read_text(encoding="utf-8"))
        if not isinstance(rows, list):
            raise MonitorRegistryError("monitor_store_invalid")
        normalized = [normalize_monitor(row) for row in rows if isinstance(row, Mapping)]
        if len(normalized) != len(rows):
            raise MonitorRegistryError("monitor_store_invalid")
        if not include_disabled:
            normalized = [row for row in normalized if row["status"] == "active"]
        return sorted(normalized, key=lambda row: str(row["monitor_id"]))

    def revision_digest(self) -> str:
        return digest(self.list_monitors())

    def replace(self, rows: list[dict[str, Any]], *, expected_digest: str, mutation: dict[str, Any]) -> str:
        normalized = [normalize_monitor(row) for row in rows]
        ids = [row["monitor_id"] for row in normalized]
        if len(ids) != len(set(ids)):
            raise MonitorRegistryError("monitor_id_conflict")
        handle = self._lock()
        try:
            self._ensure()
            current = self.list_monitors()
            if digest(current) != expected_digest:
                raise MonitorRegistryError("monitor_preview_stale")
            manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
            if manifest.get("schema_version") != STORE_SCHEMA_VERSION or manifest.get("monitors_digest") != expected_digest:
                raise MonitorRegistryError("monitor_store_manifest_mismatch")
            normalized.sort(key=lambda row: row["monitor_id"])
            _private_write(self.monitors_path, normalized)
            history = list(manifest.get("mutation_history") or [])
            history.append(copy.deepcopy(mutation))
            _private_write(self.manifest_path, {
                "schema_version": STORE_SCHEMA_VERSION,
                "monitors_digest": digest(normalized),
                "mutation_history": history[-200:],
            })
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            handle.close()
        return self.revision_digest()


def build_monitor_update_preview(store: MonitorRegistryStore, request: Mapping[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    if not isinstance(request, Mapping) or set(request) - {"action", "monitor", "monitor_id", "source_ref", "note"}:
        raise MonitorRegistryError("monitor_update_request_invalid")
    action = str(request.get("action") or "upsert")
    rows = store.list_monitors()
    base_digest = digest(rows)
    current_by_id = {row["monitor_id"]: row for row in rows}
    if action == "upsert":
        raw = request.get("monitor")
        if not isinstance(raw, Mapping):
            raise MonitorRegistryError("monitor_update_request_invalid")
        candidate = dict(raw)
        candidate.setdefault("source_ref", request.get("source_ref"))
        if request.get("note") is not None:
            candidate.setdefault("note", request.get("note"))
        monitor_id = str(candidate.get("monitor_id") or "")
        if monitor_id and monitor_id in current_by_id:
            candidate.setdefault("created_at", current_by_id[monitor_id].get("created_at"))
        next_monitor = normalize_monitor(candidate, now=now)
        monitor_id = next_monitor["monitor_id"]
        next_rows = [row for row in rows if row["monitor_id"] != monitor_id] + [next_monitor]
    elif action == "disable":
        monitor_id = str(request.get("monitor_id") or "").strip()
        if monitor_id not in current_by_id:
            raise MonitorRegistryError("monitor_not_found")
        next_monitor = normalize_monitor({
            **current_by_id[monitor_id],
            "status": "disabled",
            "source_ref": str(request.get("source_ref") or current_by_id[monitor_id].get("source_ref") or ""),
            "note": request.get("note", current_by_id[monitor_id].get("note")),
        }, now=now)
        next_rows = [row for row in rows if row["monitor_id"] != monitor_id] + [next_monitor]
    else:
        raise MonitorRegistryError("monitor_update_action_invalid")
    next_rows = sorted(next_rows, key=lambda row: row["monitor_id"])
    candidate_digest = digest({"base_digest": base_digest, "action": action, "next_monitor": next_monitor})
    return {
        "status": "review_required",
        "preview_id": "monitor-preview:" + candidate_digest[:24],
        "candidate_digest": candidate_digest,
        "base_digest": base_digest,
        "action": action,
        "monitor_id": monitor_id,
        "next_monitor": next_monitor,
        "next_rows": next_rows,
        "confirmation": f"APPROVE MONITOR UPDATE {candidate_digest[:12]}",
    }


def apply_monitor_update(store: MonitorRegistryStore, preview: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(preview, Mapping) or preview.get("status") != "review_required":
        raise MonitorRegistryError("monitor_preview_invalid")
    if store.revision_digest() != preview.get("base_digest"):
        raise MonitorRegistryError("monitor_preview_stale")
    next_rows = preview.get("next_rows")
    if not isinstance(next_rows, list):
        raise MonitorRegistryError("monitor_preview_invalid")
    applied_at = timepoint()
    new_digest = store.replace(
        [dict(row) for row in next_rows if isinstance(row, Mapping)],
        expected_digest=str(preview["base_digest"]),
        mutation={
            "kind": "monitor_update",
            "action": preview.get("action"),
            "monitor_id": preview.get("monitor_id"),
            "applied_at": applied_at,
        },
    )
    read_back = next((row for row in store.list_monitors() if row["monitor_id"] == preview.get("monitor_id")), None)
    if read_back is None:
        raise MonitorRegistryError("monitor_readback_mismatch")
    return {
        "status": "applied",
        "monitor_id": read_back["monitor_id"],
        "monitor_status": read_back["status"],
        "store_digest": new_digest,
        "applied_at": applied_at,
        "read_back": copy.deepcopy(read_back),
    }


__all__ = [
    "MONITOR_SCHEMA_VERSION",
    "MonitorRegistryError",
    "MonitorRegistryStore",
    "apply_monitor_update",
    "build_monitor_update_preview",
    "normalize_monitor",
]
