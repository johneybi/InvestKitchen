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
    market_summary = (
        "공급계약 정정은 합성 공시 표본에서 확인됐다. "
        "전망은 변경된 납품 일정이 이행될 경우에 한해 긍정적으로 볼 수 있다. "
        "확인 조건: 후속 공시에서 변경 계약기간에 따른 납품 일정의 이행을 확인한다."
    )
    revised["report"]["summary"] = market_summary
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
    intraday["report"]["summary"] = "납품 일정이 확인되면서 장중에는 공급계약의 이행 조건을 먼저 본다."
    intraday["snapshot"]["gaps"] = ["합성종목 A 거래대금 수신 지연"]
    intraday["snapshot"]["sources"].extend([
        {"source_id": "s2", "publisher": "합성 공시처", "title": "장중 납품 일정 공시",
         "known_at": "2026-11-20T10:45:00+09:00", "excerpt": "정정된 납품 일정이 공개됐다.",
         "url": "https://example.org/disclosures/fixture-2"},
        {"source_id": "s3", "publisher": "합성 수신 상태", "title": "거래대금 지연 공지",
         "known_at": "2026-11-20T11:15:00+09:00", "excerpt": "합성종목 A의 거래대금 자료가 지연되고 있다.",
         "url": "https://example.org/disclosures/fixture-3"},
    ])
    first, second = deepcopy(revised["report"]["candidates"])
    second.update(
        reason="납품 일정 공시를 확인해 우선 관찰로 올렸다.", status="priority",
        recheck="실제 이행 조건 확인",
        evidence=[{"type": "fact", "text": "10:45에 장중 납품 일정 공시를 확인했다.", "source_ids": ["s2"]}],
    )
    first.update(
        recheck="거래대금 자료 수신 여부",
        evidence_gap="장중 거래대금 수신 지연 · 수치 미확인",
        evidence=[{"type": "fact", "text": "거래대금 지연 공지를 확인했다.", "source_ids": ["s3"]}],
    )
    intraday["report"]["candidates"] = [second, first]

    late_correction = deepcopy(revised)
    late_correction.update(
        edition_id="10000000-0000-4000-8000-000000000005", parent_edition_id=revised["edition_id"],
        published_at="2026-11-20T11:40:00+09:00",
    )
    late_correction["report"]["title"] = "장전 시장판 · 후속 정정"
    late_correction["report"]["summary"] = "장중판 발행 이후 장전 후보 순서를 바로잡았다."
    late_correction["report"]["candidates"].reverse()

    earlier = variant(4, "11월 19일 장전 시장판")
    earlier["trade_date"] = "2026-11-19"
    earlier["report"]["candidates"] = []
    earlier["report"]["summary"] = market_summary
    earlier["report"]["themes"] = deepcopy(revised["report"]["themes"])
    for record, field in ((earlier, "source_cutoff_at"), (earlier, "published_at"),
                          (earlier["snapshot"]["sources"][0], "known_at")):
        record[field] = record[field].replace(original["trade_date"], earlier["trade_date"])

    revised["report"]["candidates"][0].update(
        reason="단기 확인: 다음 공시에서 변경 계약기간에 따른 납품 일정 이행을 살핀다.",
        recheck="단기 확인: 다음 공시에서 납품 일정 이행 확인",
    )
    revised["report"]["candidates"][1].update(
        reason="중장기 확인: 변경 계약의 이행이 분기 매출과 수익성에 기여하는지 살핀다.",
        recheck="중장기 확인: 분기 실적에서 계약 이행과 매출·수익성 기여 확인",
    )

    def authorize(kind):
        return {"scope_id": scope, "publisher_id": "windows-web-synthetic", "kind": kind}

    for edition in (original, revised, intraday, late_correction, earlier):
        raw = json.dumps(edition, ensure_ascii=False).encode("utf-8")
        store.accept_scoped(edition["edition_id"], sha256(raw).hexdigest(), raw, authorize)
