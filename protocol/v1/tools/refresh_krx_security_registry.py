#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo


SOURCE_URL = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13"
SYMBOL = re.compile(r"^[0-9A-Z]{6}$")
MARKETS = {"유가": "KOSPI", "유가증권": "KOSPI", "코스닥": "KOSDAQ", "코넥스": "KONEX"}


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "tr":
            self._row = []
        elif tag in {"th", "td"} and self._row is not None:
            self._cell = []

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"th", "td"} and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


def build_registry(raw: bytes, *, retrieved_at: str) -> dict:
    parser = _TableParser()
    parser.feed(raw.decode("euc-kr"))
    if not parser.rows:
        raise ValueError("krx_registry_source_empty")
    header = parser.rows[0]
    required = ["회사명", "시장구분", "종목코드", "상장일"]
    if any(value not in header for value in required):
        raise ValueError("krx_registry_source_schema_changed")
    positions = {value: header.index(value) for value in required}
    securities = []
    for values in parser.rows[1:]:
        if len(values) <= max(positions.values()):
            continue
        name = values[positions["회사명"]].strip()
        symbol = values[positions["종목코드"]].strip().upper()
        market = MARKETS.get(values[positions["시장구분"]].strip())
        listed_at = values[positions["상장일"]].strip() or None
        if not name or not market or not SYMBOL.fullmatch(symbol):
            continue
        securities.append({
            "canonical_name": name,
            "aliases": [],
            "symbol": symbol,
            "market": market,
            "listed_at": listed_at,
        })
    securities.sort(key=lambda row: (row["symbol"], row["canonical_name"]))
    if len(securities) < 2000:
        raise ValueError("krx_registry_source_too_small")
    return {
        "schema_version": "1.0",
        "source": {
            "provider": "KRX KIND",
            "source_url": SOURCE_URL,
            "retrieved_at": retrieved_at,
            "source_sha256": hashlib.sha256(raw).hexdigest(),
        },
        "securities": securities,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "krx-security-registry.json",
    )
    args = parser.parse_args()
    request = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "InvestKitchen/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        raw = response.read()
    retrieved_at = datetime.now(ZoneInfo("Asia/Seoul")).isoformat(timespec="seconds")
    registry = build_registry(raw, retrieved_at=retrieved_at)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(registry, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "output": str(args.output),
        "security_count": len(registry["securities"]),
        "retrieved_at": retrieved_at,
        "source_sha256": registry["source"]["source_sha256"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
