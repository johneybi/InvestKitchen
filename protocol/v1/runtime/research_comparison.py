"""Validate an account-independent comparison against the editions it cites."""

from datetime import datetime
from decimal import Decimal, localcontext
import re


_IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
_NUMBER = re.compile(r"-?[0-9]{1,30}(?:[.][0-9]{1,40})?(?:[Ee][+-]?[0-9]{1,2})?")
_DISPOSITIONS = {"missing", "retained", "new", "correction", "superseded", "duplicate"}
_COVERAGE = {"completed", "timed_out", "failed", "partial", "search_failed", "not_found_in_searched_scope"}
_CONDITIONS = {"maintained", "weakened", "changed", "new", "undetermined"}


def fields(row, expected):
    if not isinstance(row, dict) or row.keys() != set(expected.split()):
        raise ValueError("Invalid comparison fields")


def rows(value):
    if not isinstance(value, list) or len(value) > 400:
        raise ValueError("Invalid comparison rows")
    return value


def pin(row):
    values = row["source_id"], row["source_version"]
    if not all(isinstance(value, str) and _IDENTIFIER.fullmatch(value) for value in values):
        raise ValueError("Invalid comparison source reference")
    return values


def refs(value):
    result = set()
    for row in rows(value):
        fields(row, "source_id source_version")
        result.add(pin(row))
    if len(result) != len(value):
        raise ValueError("Duplicate comparison references")
    return result


def require_text(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("Invalid comparison text")


def number(value):
    if not isinstance(value, str) or not _NUMBER.fullmatch(value):
        raise ValueError("Invalid audit number")
    parsed = Decimal(value)
    if abs(parsed.adjusted()) >= 30:
        raise ValueError("Audit number is out of range")
    return parsed


def measurements(values, allowed):
    for row in rows(values):
        fields(row, "metric unit period value basis ref")
        require_text(row["metric"], 128)
        for key in ("unit", "period"):
            if row[key] is not None:
                require_text(row[key], 128)
        number(row["value"])
        if row["basis"] != "reported" or not refs([row["ref"]]) <= allowed:
            raise ValueError("Audit number must cite evidence from its edition")


def validate_comparison(comparison, previous, current):
    fields(comparison, "schema_version origin request_id input_sha256 base_version as_of status observations baseline_missing conditions measurements sources coverage")
    thesis = current["thesis"]
    prior = previous["thesis"] if previous else {"version": 0, "condition_ids": []}
    if (type(comparison["schema_version"]) is not int or comparison["schema_version"] != 1
            or comparison["origin"] not in ("analyst_local", "chat_comparison")
            or not isinstance(comparison["request_id"], str) or not _IDENTIFIER.fullmatch(comparison["request_id"])
            or not isinstance(comparison["input_sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", comparison["input_sha256"])
            or type(comparison["base_version"]) is not int or comparison["base_version"] != prior["version"]
            or comparison["as_of"] != thesis["as_of"]
            or comparison["status"] not in ("first_research", "compared", "partial")
            or comparison["status"] == ("first_research" if previous else "compared")):
        raise ValueError("Comparison does not match the edition")
    evidence = current["evidence"]
    previous_evidence = previous["evidence"] if previous else {"missing_evidence": [], "resolved_evidence": []}
    prior_pins = refs(previous_evidence["resolved_evidence"])
    resolved = refs(evidence["resolved_evidence"])
    missing = refs(evidence["missing_evidence"])
    if refs(comparison["baseline_missing"]) != refs(previous_evidence["missing_evidence"]):
        raise ValueError("Comparison must preserve baseline evidence gaps")
    if (missing or comparison["baseline_missing"]) and comparison["status"] != "partial":
        raise ValueError("Missing evidence requires a partial comparison")
    seen = set()
    usable = set()
    for row in rows(comparison["observations"]):
        fields(row, "source_id source_version disposition")
        key, disposition = pin(row), row["disposition"]
        if (not isinstance(disposition, str) or disposition not in _DISPOSITIONS or key in seen
                or key not in (missing if disposition == "missing" else resolved)
                or (disposition == "retained" and key not in prior_pins)
                or (disposition == "new" and key in prior_pins)):
            raise ValueError("Comparison observation does not match the pinned evidence")
        seen.add(key)
        if disposition in {"retained", "new", "correction"}:
            usable.add(key)
    if seen != resolved | missing:
        raise ValueError("Comparison must describe every pinned version")

    for row in rows(comparison["coverage"]):
        fields(row, "source_id source_version role status")
        if (pin(row) not in usable or not isinstance(row["status"], str) or row["status"] not in _COVERAGE
                or (row["status"] != "completed" and comparison["status"] != "partial")):
            raise ValueError("Coverage must be traced to an eligible source and marked partial")
        if row["role"] is not None:
            require_text(row["role"], 128)

    conditions = set(prior["condition_ids"]) | set(thesis["condition_ids"])
    seen_conditions = set()
    for row in rows(comparison["conditions"]):
        fields(row, "condition_id status refs counterevidence_refs next_check")
        condition = row["condition_id"]
        if (not isinstance(condition, str) or condition not in conditions or condition in seen_conditions
                or not isinstance(row["status"], str) or row["status"] not in _CONDITIONS
                or not refs(row["counterevidence_refs"]) <= refs(row["refs"]) <= usable):
            raise ValueError("Comparison condition does not match its sources")
        require_text(row["next_check"], 1000)
        seen_conditions.add(condition)
    if seen_conditions != conditions:
        raise ValueError("Comparison must cover every condition ID")

    audit = comparison["measurements"]
    fields(audit, "previous current changes")
    measurements(audit["previous"], prior_pins)
    measurements(audit["current"], usable)
    if previous and "comparison" in previous and audit["previous"] != previous["comparison"]["measurements"]["current"]:
        raise ValueError("The original measurement audit is immutable")
    for delta in rows(audit["changes"]):
        fields(delta, "metric unit period value basis previous current")
        if delta["previous"] not in audit["previous"] or delta["current"] not in audit["current"]:
            raise ValueError("Arithmetic inputs must be traced to both editions")
        if (delta["basis"] != "current_minus_previous" or delta["previous"]["ref"] == delta["current"]["ref"]
                or any(delta[field] is None or delta[field] != delta["previous"][field]
                       or delta[field] != delta["current"][field] for field in ("metric", "unit", "period"))):
            raise ValueError("Only comparable measurements can be subtracted")
        with localcontext() as context:
            context.prec = 100
            if number(delta["value"]) != number(delta["current"]["value"]) - number(delta["previous"]["value"]):
                raise ValueError("Incorrect audit arithmetic")

    clocks = {pin(row): datetime.fromisoformat(row["available_at"]) for row in evidence["sources"]}
    source_pins = set()
    for row in rows(comparison["sources"]):
        fields(row, "source_id source_version published_at")
        require_text(row["published_at"], 40)
        published = datetime.fromisoformat(row["published_at"])
        key = pin(row)
        if key in source_pins or key not in usable or published.utcoffset() is None or published > clocks[key]:
            raise ValueError("Publication clock does not precede evidence availability")
        source_pins.add(key)
