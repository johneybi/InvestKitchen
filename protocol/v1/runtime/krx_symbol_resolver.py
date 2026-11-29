from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable, Mapping


REGISTRY_PATH = Path(__file__).resolve().parents[1] / "data" / "krx-security-registry.json"
_TRADING_SYMBOL = re.compile(r"^[0-9]{6}$")
_LISTED_SYMBOL = re.compile(r"^[0-9A-Z]{6}$")


class KRXSymbolResolverError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _key(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise KRXSymbolResolverError("krx_security_name_invalid")
    return " ".join(unicodedata.normalize("NFC", value).strip().split()).casefold()


def _load_registry(path: Path | None = None) -> dict[str, Any]:
    target = (path or REGISTRY_PATH).expanduser().resolve()
    try:
        value = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KRXSymbolResolverError("krx_security_registry_unavailable") from exc
    if (
        not isinstance(value, dict)
        or value.get("schema_version") != "1.0"
        or not isinstance(value.get("source"), dict)
        or not isinstance(value.get("securities"), list)
    ):
        raise KRXSymbolResolverError("krx_security_registry_invalid")
    return value


def _names(row: Mapping[str, Any]) -> list[str]:
    values: list[str] = []
    canonical = row.get("canonical_name")
    if isinstance(canonical, str) and canonical.strip():
        values.append(canonical)
    aliases = row.get("aliases") or []
    if isinstance(aliases, list):
        values.extend(value for value in aliases if isinstance(value, str) and value.strip())
    return values


def _public_row(row: Mapping[str, Any], *, matched_name: str | None = None, match_type: str | None = None) -> dict[str, Any]:
    symbol = str(row.get("symbol") or "")
    result = {
        "canonical_name": str(row.get("canonical_name") or ""),
        "symbol": symbol,
        "market": str(row.get("market") or ""),
        "listed_at": row.get("listed_at"),
        "trading_runtime_compatible": bool(_TRADING_SYMBOL.fullmatch(symbol)),
    }
    if matched_name is not None:
        result["matched_name"] = matched_name
    if match_type is not None:
        result["match_type"] = match_type
    return result


def resolve_krx_securities(
    names: Iterable[str],
    *,
    registry_path: Path | None = None,
    max_suggestions: int = 5,
) -> dict[str, Any]:
    """Resolve explicit security names against the bundled official KRX catalog.

    Resolution is deliberately exact.  Substring matches are returned only as
    non-authoritative suggestions so a caller can disambiguate before creating
    any Session Authority candidate.
    """

    if isinstance(names, (str, bytes)):
        raise KRXSymbolResolverError("krx_security_names_invalid")
    raw_names = list(names)
    if not raw_names or len(raw_names) > 30:
        raise KRXSymbolResolverError("krx_security_names_invalid")
    if not isinstance(max_suggestions, int) or isinstance(max_suggestions, bool) or not 0 <= max_suggestions <= 10:
        raise KRXSymbolResolverError("krx_security_suggestion_limit_invalid")

    registry = _load_registry(registry_path)
    rows = [row for row in registry["securities"] if isinstance(row, Mapping)]
    by_key: dict[str, list[tuple[Mapping[str, Any], str, str]]] = {}
    by_symbol: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        symbol = str(row.get("symbol") or "")
        if _LISTED_SYMBOL.fullmatch(symbol):
            by_symbol.setdefault(symbol, []).append(row)
        for index, name in enumerate(_names(row)):
            try:
                key = _key(name)
            except KRXSymbolResolverError:
                continue
            by_key.setdefault(key, []).append((row, name, "canonical" if index == 0 else "alias"))

    results: list[dict[str, Any]] = []
    for raw in raw_names:
        query = str(raw or "")
        key = _key(query)
        direct_symbol = query.strip().upper()
        matches = []
        if _LISTED_SYMBOL.fullmatch(direct_symbol):
            matches = [(row, str(row.get("canonical_name") or ""), "symbol") for row in by_symbol.get(direct_symbol, [])]
        if not matches:
            matches = list(by_key.get(key, []))
        unique = {
            (str(row.get("symbol") or ""), str(row.get("canonical_name") or ""), str(row.get("market") or ""))
            for row, _, _ in matches
        }
        if len(matches) == 1 and len(unique) == 1:
            row, matched_name, match_type = matches[0]
            results.append({
                "input_name": query,
                "status": "resolved",
                **_public_row(row, matched_name=matched_name, match_type=match_type),
            })
            continue
        if matches:
            results.append({
                "input_name": query,
                "status": "ambiguous",
                "matches": [_public_row(row, matched_name=name, match_type=kind) for row, name, kind in matches[:10]],
            })
            continue

        suggestions: list[dict[str, Any]] = []
        if max_suggestions and len(key) >= 2:
            ranked: list[tuple[int, int, str, Mapping[str, Any]]] = []
            for row in rows:
                canonical = str(row.get("canonical_name") or "")
                try:
                    candidate_key = _key(canonical)
                except KRXSymbolResolverError:
                    continue
                if key not in candidate_key:
                    continue
                ranked.append((0 if candidate_key.startswith(key) else 1, len(candidate_key), candidate_key, row))
            ranked.sort(key=lambda item: (item[0], item[1], item[2], str(item[3].get("symbol") or "")))
            suggestions = [_public_row(item[3]) for item in ranked[:max_suggestions]]
        results.append({
            "input_name": query,
            "status": "not_found",
            "suggestions": suggestions,
        })

    resolved_count = sum(row["status"] == "resolved" for row in results)
    source = registry["source"]
    return {
        "capability": "security.identity.resolve",
        "contract_version": "1.0-draft",
        "producer": {"id": "investkitchen.krx-security-registry", "version": "1.0"},
        "status": "ok" if resolved_count == len(results) else "partial",
        "data": {
            "results": results,
            "resolved_count": resolved_count,
            "requested_count": len(results),
            "registry": {
                "provider": source.get("provider"),
                "retrieved_at": source.get("retrieved_at"),
                "source_sha256": source.get("source_sha256"),
            },
            "resolution_policy": "exact_name_or_alias_only; suggestions_are_non_authoritative",
        },
        "authority": "reference_identity",
        "freshness": "registry_snapshot",
        "source_mode": "bundled_official_registry",
        "permissions_used": [],
        "warnings": [],
        "gaps": [],
        "conflicts": [],
    }


__all__ = [
    "KRXSymbolResolverError",
    "REGISTRY_PATH",
    "resolve_krx_securities",
]
