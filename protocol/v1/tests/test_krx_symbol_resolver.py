from __future__ import annotations

import json
from pathlib import Path

from protocol.v1.runtime.krx_symbol_resolver import REGISTRY_PATH, resolve_krx_securities
from protocol.v1.tools.refresh_krx_security_registry import build_registry


def _registry(tmp_path: Path) -> Path:
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({
        "schema_version": "1.0",
        "source": {
            "provider": "KRX KIND",
            "retrieved_at": "2026-09-22T09:00:00+09:00",
            "source_sha256": "a" * 64,
        },
        "securities": [
            {"canonical_name": "삼성전자", "aliases": ["Samsung Electronics"], "symbol": "005930", "market": "KOSPI", "listed_at": "1975-06-11"},
            {"canonical_name": "SK하이닉스", "aliases": [], "symbol": "000660", "market": "KOSPI", "listed_at": "1996-12-26"},
            {"canonical_name": "테스트스팩", "aliases": [], "symbol": "0161M0", "market": "KOSDAQ", "listed_at": "2026-09-21"},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    return path


def test_exact_name_alias_and_symbol_resolution_are_authoritative(tmp_path: Path) -> None:
    result = resolve_krx_securities(
        ["  삼성전자  ", "Samsung Electronics", "000660", "테스트스팩"],
        registry_path=_registry(tmp_path),
    )
    rows = result["data"]["results"]
    assert [row["status"] for row in rows] == ["resolved"] * 4
    assert [row["symbol"] for row in rows] == ["005930", "005930", "000660", "0161M0"]
    assert rows[0]["match_type"] == "canonical"
    assert rows[1]["match_type"] == "alias"
    assert rows[2]["match_type"] == "symbol"
    assert rows[0]["trading_runtime_compatible"] is True
    assert rows[3]["trading_runtime_compatible"] is False


def test_partial_name_only_returns_non_authoritative_suggestion(tmp_path: Path) -> None:
    result = resolve_krx_securities(["하이닉스"], registry_path=_registry(tmp_path))
    row = result["data"]["results"][0]
    assert row["status"] == "not_found"
    assert row["suggestions"] == [{
        "canonical_name": "SK하이닉스",
        "symbol": "000660",
        "market": "KOSPI",
        "listed_at": "1996-12-26",
        "trading_runtime_compatible": True,
    }]


def test_theme_word_never_resolves_to_a_security(tmp_path: Path) -> None:
    result = resolve_krx_securities(["반도체"], registry_path=_registry(tmp_path))
    row = result["data"]["results"][0]
    assert row["status"] == "not_found"
    assert row["suggestions"] == []


def test_refresh_parser_builds_official_registry_shape() -> None:
    raw = """
    <table>
      <tr><th>회사명</th><th>시장구분</th><th>종목코드</th><th>업종</th><th>주요제품</th><th>상장일</th></tr>
      <tr><td>삼성전자</td><td>유가</td><td>005930</td><td>전자</td><td>반도체</td><td>1975-06-11</td></tr>
      <tr><td>네오사피엔스</td><td>코스닥</td><td>0161M0</td><td>소프트웨어</td><td>AI</td><td>2026-09-21</td></tr>
    </table>
    """.encode("euc-kr")
    # Small HTML fixture intentionally bypasses the production-size guard by
    # repeating valid rows; the parser and market/code normalization are what
    # this test owns.
    body = raw.decode("euc-kr").replace("</table>", "" + "".join(
        f"<tr><td>회사{i}</td><td>코스닥</td><td>{i:06d}</td><td>업종</td><td>제품</td><td>2020-01-01</td></tr>"
        for i in range(1, 2001)
    ) + "</table>").encode("euc-kr")
    registry = build_registry(body, retrieved_at="2026-09-22T09:00:00+09:00")
    by_name = {row["canonical_name"]: row for row in registry["securities"]}
    assert by_name["삼성전자"]["symbol"] == "005930"
    assert by_name["삼성전자"]["market"] == "KOSPI"
    assert by_name["네오사피엔스"]["symbol"] == "0161M0"


def test_bundled_registry_resolves_current_reference_rows() -> None:
    assert REGISTRY_PATH.is_file()
    result = resolve_krx_securities(["삼성전자", "SK하이닉스", "네오사피엔스"])
    rows = result["data"]["results"]
    assert [(row["canonical_name"], row["symbol"]) for row in rows] == [
        ("삼성전자", "005930"),
        ("SK하이닉스", "000660"),
        ("네오사피엔스", "0161M0"),
    ]
    assert result["data"]["registry"]["provider"] == "KRX KIND"
