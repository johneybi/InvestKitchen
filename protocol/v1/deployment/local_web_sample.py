"""Seed a new web profile from the documented synthetic market edition."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[1] / "fixtures" / "local-web-edition.example.json"


def seed_sample_editions(store, *, scope):
    original = json.loads(SAMPLE.read_text(encoding="utf-8"))

    def variant(number, title):
        edition = deepcopy(original)
        edition["edition_id"] = f"10000000-0000-4000-8000-{number:012d}"
        edition["snapshot"]["snapshot_id"] = f"20000000-0000-4000-8000-{number:012d}"
        edition["report"]["title"] = title
        return edition

    revised = variant(2, "장전 시장판 · 정정")
    revised["parent_edition_id"] = original["edition_id"]
    revised["report"]["summary"] = "공급계약 기간과 정정 공시의 근거를 확인한다."
    revised["report"]["candidates"].append({
        "candidate_id": "KRX:000002", "name": "합성종목 B", "status": "watch",
        "reason": "정정 공시의 납품 일정 확인이 필요하다.", "recheck": "다음 공시 시각",
        "evidence": [{"type": "fact", "text": "공급계약의 기간이 정정됐다.", "source_ids": ["s1"]}],
    })

    intraday = variant(3, "장중 시장판")
    intraday.update(
        kind="intraday", baseline_edition_id=revised["edition_id"],
        source_cutoff_at="2026-11-20T11:30:00+09:00", published_at="2026-11-20T11:34:00+09:00",
    )
    intraday["report"]["summary"] = "장중에는 정정 공시 이후 추가 자료를 기다린다."

    earlier = variant(4, "11월 19일 장전 시장판")
    earlier["trade_date"] = "2026-11-19"
    for record, field in ((earlier, "source_cutoff_at"), (earlier, "published_at"),
                          (earlier["snapshot"]["sources"][0], "known_at")):
        record[field] = record[field].replace(original["trade_date"], earlier["trade_date"])

    def authorize(kind):
        return {"scope_id": scope, "publisher_id": "windows-web-synthetic", "kind": kind}

    for edition in (original, revised, intraday, earlier):
        raw = json.dumps(edition, ensure_ascii=False).encode("utf-8")
        store.accept_scoped(edition["edition_id"], sha256(raw).hexdigest(), raw, authorize)
