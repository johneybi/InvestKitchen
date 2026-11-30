from __future__ import annotations

from typing import Any


SOURCE_EXCERPT = "pasted_source_excerpt"


def source_excerpt(evidence: dict[str, Any]) -> dict[str, Any]:
    """Return the source citeable by clients, without the rest of the pasted body."""
    return {
        "evidence_id": evidence["evidence_id"],
        "source": evidence["source"],
        "source_locator": evidence.get("source_locator"),
        "excerpt": evidence.get("content_ref_or_value"),
        "published_at": evidence.get("published_at"),
        "verification": evidence["verification"],
        "freshness": evidence["freshness"],
    }
