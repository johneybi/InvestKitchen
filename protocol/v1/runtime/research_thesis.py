"""Validate an account-independent thesis and check its pinned evidence."""

from collections.abc import Mapping
from datetime import datetime
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "research-thesis.schema.json"
_FORMATS = FormatChecker()


@_FORMATS.checks("date-time", raises=ValueError)
def _valid_timestamp(value):
    return not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is not None


_VALIDATOR = Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")), format_checker=_FORMATS)


def validate_research_thesis(thesis: dict) -> None:
    """Raise jsonschema.ValidationError for an invalid thesis record."""
    _VALIDATOR.validate(thesis)


def review_research_thesis(
    thesis: dict, evidence_available_at: Mapping[tuple[str, str], datetime],
) -> dict:
    """Check exact source versions in the caller's catalog against the thesis cutoff.

    The catalog maps each accessible (source ID, source version) to the instant
    its evidence became available. Catalog timestamps must include a time zone.
    """
    validate_research_thesis(thesis)
    as_of = datetime.fromisoformat(thesis["as_of"])
    resolved = []
    missing = []
    for ref in thesis["evidence_refs"]:
        available_at = evidence_available_at.get((ref["source_id"], ref["source_version"]))
        if available_at is None or available_at > as_of:
            missing.append(ref)
        else:
            resolved.append(ref)
    return {
        "status": "missing_evidence" if missing else "available",
        "resolved_evidence": resolved,
        "missing_evidence": missing,
    }
