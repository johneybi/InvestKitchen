"""Temporal and scope rules shared by native and compatibility Knowledge reads."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from typing import Any
from unicodedata import normalize


APPLICABILITY_STATUSES = frozenset({"applicable", "conditional", "stale", "expired", "out_of_scope", "unresolved"})
_FILTER_FIELDS = {"subject_ref", "as_of", "from", "to", "horizon", "applicability_status"}
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_INSTANT = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def search_text(value: str) -> str:
    return normalize("NFC", value).casefold()


def _time_bounds(raw: str, *, day: bool) -> tuple[datetime, datetime]:
    if _DATE.fullmatch(raw):
        calendar_day = date.fromisoformat(raw)
        zone = timezone.utc
    elif _INSTANT.fullmatch(raw):
        instant = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if not day:
            instant = instant.astimezone(timezone.utc)
            return instant, instant
        calendar_day, zone = instant.date(), instant.tzinfo
    else:
        raise ValueError("Expected a date or a timestamp with an explicit timezone")
    return (
        datetime.combine(calendar_day, time.min, zone).astimezone(timezone.utc),
        datetime.combine(calendar_day, time.max, zone).astimezone(timezone.utc),
    )


def knowledge_time_bounds(point: Any) -> tuple[datetime, datetime] | None:
    if not isinstance(point, dict) or point.get("precision") not in {"source_exact", "date_only"}:
        return None
    raw = point.get("value")
    if not isinstance(raw, str):
        return None
    try:
        return _time_bounds(raw, day=point["precision"] == "date_only")
    except (ValueError, OverflowError):
        return None


def known_by(point: Any, cutoff: datetime) -> bool:
    bounds = knowledge_time_bounds(point)
    return bounds is not None and bounds[1] <= cutoff


class KnowledgeSearchFilterError(ValueError):
    pass


@dataclass(frozen=True)
class KnowledgeSearchFilters:
    subject_ref: str | None = None
    as_of: datetime | None = None
    start: datetime | None = None
    end: datetime | None = None
    horizon: str | None = None
    applicability_status: str | None = None

    @classmethod
    def parse(cls, payload: dict[str, str] | None) -> KnowledgeSearchFilters:
        if payload is None:
            return cls()
        if not isinstance(payload, dict) or payload.keys() - _FILTER_FIELDS or any(
            not isinstance(value, str) or not value.strip() or len(value) > 256 for value in payload.values()
        ):
            raise KnowledgeSearchFilterError("Invalid Knowledge search filters")
        bounds = {}
        for field in ("from", "to", "as_of"):
            if field in payload:
                try:
                    lower, upper = _time_bounds(payload[field], day=False)
                except (ValueError, OverflowError):
                    raise KnowledgeSearchFilterError(f"Invalid Knowledge search {field}") from None
                bounds[field] = lower if field == "from" else upper
        start, end = bounds.get("from"), bounds.get("to")
        if start is not None and end is not None and start > end:
            raise KnowledgeSearchFilterError("Invalid Knowledge search time range")
        status = payload.get("applicability_status")
        if status is not None and status not in APPLICABILITY_STATUSES:
            raise KnowledgeSearchFilterError("Invalid Knowledge search applicability_status")
        subject_ref = payload.get("subject_ref")
        return cls(
            subject_ref=search_text(subject_ref) if subject_ref is not None else None,
            as_of=bounds.get("as_of"),
            start=start,
            end=end,
            horizon=payload.get("horizon"),
            applicability_status=status,
        )

    def matches(self, row: dict[str, Any]) -> bool:
        if self.subject_ref is not None and not any(
            self.subject_ref == search_text(ref) for ref in row.get("subject_refs") or []
            if isinstance(ref, str)
        ):
            return False
        if self.horizon is not None and row.get("horizon") != self.horizon:
            return False
        if self.applicability_status is not None and row.get("applicability_status") != self.applicability_status:
            return False
        if self.start is None and self.end is None:
            return True
        bounds = knowledge_time_bounds(row.get("effective_at"))
        return bounds is not None and ((self.start is None or self.start <= bounds[0])
                                       and (self.end is None or bounds[1] <= self.end))


def search_coverage_gap(code: str, reason: str) -> dict[str, Any]:
    return {
        "gap_code": code,
        "required_capability": "knowledge.search",
        "scope": None,
        "reason": reason,
        "impact": "The result can omit relevant claims.",
        "recoverable": False,
    }


def period_coverage_gaps(filters: KnowledgeSearchFilters) -> list[dict[str, Any]]:
    if filters.start is None and filters.end is None:
        return []
    return [search_coverage_gap(
        "knowledge_effective_time_required",
        "A period filter requires a sufficiently precise effective time wholly within the requested bounds.",
    )]
