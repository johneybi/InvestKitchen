"""Classify release changes against the explicit Core automation allowlist."""

import argparse
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
import subprocess

from release_common import SHA

TIER_ONE_PREFIXES = (
    "protocol/v1/adapters/",
    "protocol/v1/providers/",
    "protocol/v1/workflows/",
    "protocol/v1/data/",
    "protocol/v1/tests/",
    "protocol/v1/fixtures/",
    "docs/",
    "skills/",
)
LOCAL_ONLY_FIXTURES = "protocol/v1/fixtures/generated"
TIER_ONE_FILES = {"README.md"} | {
    f"protocol/v1/runtime/{name}.py"
    for name in (
        "asset_identity",
        "krx_symbol_resolver",
        "market_edition_reader",
        "opinion_weighting",
        "reference_composition",
        "knowledge_session_dates",
        "knowledge_source_evidence",
        "portfolio_materializer",
        "account_state",
        "holding_observations",
        "portfolio_replay_verify",
        "portfolio_shadow",
    )
}


@dataclass(frozen=True)
class TierResult:
    tier: int
    reasons: tuple[str, ...]


def valid_path(path: str) -> bool:
    return (
        isinstance(path, str)
        and path.isprintable()
        and "\\" not in path
        and all(part not in ("", ".", "..") for part in path.split("/"))
    )


def classify_paths(paths: Iterable[str]) -> TierResult:
    """An empty, ambiguous, or unlisted change set requires human review."""
    if isinstance(paths, (str, bytes)):
        return TierResult(2, ("Expected a collection of repository-relative paths.",))
    seen = False
    reasons = []
    for path in paths:
        seen = True
        if not valid_path(path):
            reasons.append("Malformed repository-relative path.")
        elif path == LOCAL_ONLY_FIXTURES or path.startswith(LOCAL_ONLY_FIXTURES + "/"):
            reasons.append(f"{path} is reserved for local projections.")
        elif path not in TIER_ONE_FILES and not path.startswith(TIER_ONE_PREFIXES):
            reasons.append(f"{path} is outside the Tier 1 allowlist.")
    if not seen:
        reasons.append("No changed paths were available.")
    if reasons:
        return TierResult(2, tuple(dict.fromkeys(reasons)))
    return TierResult(1, ("All changed paths are on the Tier 1 allowlist.",))


def git_paths(base: str, head: str) -> list[str]:
    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        raise ValueError("Expected full Git commit IDs.")
    # Represent a rename as deletion plus addition so both names are classified.
    diff = subprocess.run(
        ["git", "diff", "--no-ext-diff", "--no-renames", "--name-only", "-z",
         f"{base}...{head}", "--"],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
    ).stdout
    if not diff:
        return []
    if not diff.endswith(b"\0"):
        raise ValueError("Incomplete changed-path output.")
    return diff[:-1].decode("utf-8").split("\0")


def markdown(result: TierResult) -> str:
    summary = [f"### Core release Tier {result.tier}", ""]
    summary.extend(f"    {reason[:500]}" for reason in result.reasons[:30])
    if len(result.reasons) > 30:
        summary.append(f"    {len(result.reasons) - 30} additional reasons.")
    return "\n".join(summary) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--git", nargs=2, required=True, metavar=("BASE", "HEAD"))
    parser.add_argument("--summary", type=Path)
    args = parser.parse_args()
    try:
        result = classify_paths(git_paths(*args.git))
    except (OSError, subprocess.SubprocessError, ValueError):
        result = TierResult(2, ("The pull request diff could not be read completely.",))
    rendered = markdown(result)
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as file:
            file.write(rendered)
    else:
        print(rendered, end="")


if __name__ == "__main__":
    main()
