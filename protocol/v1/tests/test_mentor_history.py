from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from starlette.testclient import TestClient

from protocol.v1.adapters.common import timepoint
from protocol.v1.runtime.knowledge_source_intake import prepare_pasted_knowledge_preview
from protocol.v1.runtime.mentor_history import read_mentor_history
from protocol.v1.runtime.native_knowledge_store import KnowledgeRejected, NativeKnowledgeStore
from protocol.v1.runtime.native_write_store import ApplyValidation
from protocol.v1.security.oauth_resource import JWTTokenVerifier, MENTOR_HISTORY_READ_PERMISSION
from protocol.v1.tests.test_knowledge_source_intake import _apply, _preview
from protocol.v1.tests.test_mcp_confirmed_writes import _approve, _call, setup  # noqa: F401
from protocol.v1.tests.test_mcp_http import _config, _gateway, _jwks, _jwt, signing_key  # noqa: F401
from protocol.v1.tests.test_native_knowledge_store import PROTOCOL, _validate
from protocol.v1.transport.mcp_http import create_http_app


API = "/api/v1/mentor-history"
BASE = "2026-02-02T09:00:00+09:00"
LATE = "2026-02-04T09:00:00+09:00"
VALIDATION = ApplyValidation(True, "approved", "knowledge.write", None, "synthetic:approval")
WITHDRAWN = "synthetic:withdrawal-co"
CASES = {case["number"]: case for case in json.loads(
    (PROTOCOL / "fixtures/research-thesis.replay.json").read_text(encoding="utf-8"),
)["cases"]}


def _write(store, subject, statement, at=BASE, *, speaker=None, source=None, meta=None, **candidate):
    select = {"quote": statement, "subject_refs": [subject], **candidate}
    if meta:
        select["mentor_history"] = meta
    material = {"text": f"Synthetic material\n{statement}\nUnselected synthetic full body",
                "source_kind": "mentor_note" if speaker else "article", "publisher": "Synthetic desk",
                "source_url": f"https://synthetic.example.test/{source or subject}",
                "published_at": timepoint(at), "candidates": [select]}
    if speaker:
        material["speaker"] = speaker
    now = datetime.fromisoformat(at)
    preview, review = prepare_pasted_knowledge_preview({"source_material": material}, store, now=now, allow_corrections=True)
    assert preview, review
    store.commit(preview=preview, validation=VALIDATION, committed_at=now, allow_corrections=True)
    return review["candidates"][0]["claim_id"]


def seed_cases(store, numbers):
    refs = {}
    timeline = sorted((observation["available_at"], number, index, observation)
                      for number in numbers for index, observation in enumerate(CASES[number]["input"]["observations"]))
    for at, number, index, observation in timeline:
        data = CASES[number]["input"]
        subject, facts = data["subject_id"], observation["facts"]
        text = observation["text"]
        meta, fields = {}, {"horizon": data["horizon"]}
        speaker = facts.get("speaker_id", facts.get("speaker"))
        if number in {3, 5, 11, 12, 14} and index == 0:
            meta = {"source_role": "original"}
        if number in {3, 12} and index == 1:
            fields["supersedes_claim_id"] = refs[number, 0]
            meta = {"source_role": "original", "reason": text}
        if number in {5, 11} and index > 0:
            meta = {"source_role": "citation", "origin_claim_id": refs[number, 1 if number == 5 and index == 2 else 0]}
        if number == 7 and index == 0:
            fields["conditions"] = ["expected a recovery"]
        if number == 7 and index == 1:
            meta = {"kind": "withdrawal", "previous_claim_id": refs[number, 0], "reason": "withdrew the recovery view"}
        if number == 8:
            viewer, host = text.split(". ")
            refs[8, 0] = _write(store, subject, viewer + ".", at, source="synthetic:viewer-segment",
                                speaker="mentor-a", meta={"speaker_status": "uncertain"}, **fields)
            text, speaker = host, facts["utterances"][1]["speaker_id"]
            index = 1
        if number == 9:
            fields["valid_until"] = timepoint(facts["expires_at"])
        refs[number, index] = _write(store, subject, text, at, speaker=speaker,
                                     source=observation["source_id"], meta=meta, **fields)
    return refs


@pytest.fixture
def history(tmp_path):
    return NativeKnowledgeStore(tmp_path / "synthetic-knowledge")


def _read(store, subject=None, *, as_of=LATE, limit=20, **params):
    query = {"as_of": as_of, **params}
    if subject:
        query["subject_ref"] = subject
    return read_mentor_history(store, query, limit=limit)


@pytest.mark.parametrize("number", [3, 12])
def test_correction_preserves_original_edition_at_cutoff(history, number):
    old, new = seed_cases(history, [number]).values()
    case = CASES[number]["input"]
    before, at = (run["as_of"] for run in case["analysis_runs"])
    first, = _read(history, case["subject_id"], as_of=before)["items"]
    page = _read(history, case["subject_id"], as_of=at)
    correction, original = page["items"]
    assert page["independent_source_count"] == 1
    assert original["claim_id"] == first["claim_id"] == old and original["state"] == "corrected"
    assert first["state"] == "active" and first["event_id"] == original["event_id"]
    assert correction["claim_id"] == new and correction["kind"] == "source_correction"
    assert correction["previous_claim_id"] == correction["initial_claim_id"] == old
    assert first["source"]["source_id"] == correction["source"]["source_id"]
    assert first["source"]["version_id"] != correction["source"]["version_id"]
    assert original["source"]["locator"].startswith("lines 2-2, chars [")
    assert original["statement"] == case["observations"][0]["text"]
    assert correction["statement"] == case["observations"][1]["text"]


@pytest.mark.parametrize("number", [5, 11])
def test_independent_origin_is_counted_once_with_all_citation_contexts(history, number):
    refs = seed_cases(history, [number])
    subject = CASES[number]["input"]["subject_id"]
    first = _read(history, subject, limit=1)
    expected = CASES[number]["expected"]["analysis"]["compare"]
    assert first["matched_count"] == len(refs) and first["independent_source_count"] == expected["independent_source_count"]
    second = _read(history, subject, after=first["next_after"], limit=2)
    items = first["items"] + second["items"]
    assert len({row["source"]["version_id"] for row in items}) == len(refs)
    assert {row["origin"]["claim_id"] for row in items} == {refs[number, 0]}
    if number == 11:
        assert {row["speaker"] for row in items if row["speaker"]} == {"mentor-a", "mentor-b"}
        one, = _read(history, subject, mentor="mentor-a")["items"]
        assert one["claim_id"] == refs[number, 1] and one["source"]["excerpt"] == "Mentor A quoted the report."


def test_withdrawal_change_and_outcome_keep_different_effects(history):
    refs = seed_cases(history, [7])
    before, after = (run["as_of"] for run in CASES[7]["input"]["analysis_runs"])
    first, = _read(history, WITHDRAWN, as_of=before)["items"]
    withdrawal, original = _read(history, WITHDRAWN, as_of=after)["items"]
    assert first["conditions"] == ["expected a recovery"] and first["state"] == "active"
    assert (withdrawal["kind"], original["state"], withdrawal["state"]) == ("withdrawal", "withdrawn", "withdrawn")
    assert withdrawal["previous_claim_id"] == refs[7, 0] and withdrawal["reason"] == "withdrew the recovery view"
    new_subject = "synthetic:view-change"
    prior = _write(history, new_subject, "Recovery expected if deliveries improve.", after, speaker="mentor-a")
    updated = _write(history, new_subject, "Now expecting stagnation because deliveries slipped.",
                     "2026-02-03T09:02:00+09:00", speaker="mentor-a", meta={
                         "kind": "view_change", "previous_claim_id": prior, "reason": "deliveries slipped",
                     })
    _write(history, new_subject, "Evaluation found revenue flat.", LATE, speaker="mentor-a", meta={
        "kind": "outcome_evaluation", "previous_claim_id": updated, "reason": "revenue flat",
    })
    outcome, change, initial = _read(history, new_subject)["items"]
    assert (outcome["kind"], outcome["state"], change["kind"], change["state"], initial["state"]) == (
        "outcome_evaluation", "recorded", "view_change", "active", "changed",
    )
    assert outcome["previous_claim_id"] == updated and outcome["initial_claim_id"] == prior


def test_uncertain_speaker_and_source_do_not_join(history):
    refs = seed_cases(history, [8])
    subject = CASES[8]["input"]["subject_id"]
    page = _read(history, subject)
    assert page["independent_source_count"] == 0 and page["unresolved_source_count"] == 2
    assert {event["speaker_status"] for event in page["items"]} == {"attributed", "uncertain"}
    host, = _read(history, subject, mentor="mentor-a")["items"]
    assert host["claim_id"] == refs[8, 1] and "insufficient evidence" in host["statement"]
    assert host["initial_claim_id"] != refs[8, 0]


def test_issued_forecast_expires_without_replacing_its_claim(history):
    seed_cases(history, [9])
    case = CASES[9]["input"]
    before, = _read(history, case["subject_id"], as_of=BASE)["items"]
    after, = _read(history, case["subject_id"], as_of=case["analysis_runs"][0]["as_of"])["items"]
    assert before["state"] == "active" and after["state"] == "expired"
    assert before["event_id"] == after["event_id"] and before["claim_id"] == after["claim_id"]


def test_scope_before_limit_and_exact_claim_lookup(history):
    subject = "합성냉각"
    old = _write(history, subject, "조건 충족 시 관찰", speaker="합성 멘토", horizon="합성 한 분기")
    for index in range(52):
        _write(history, "합성다른대상", f"다른 자료 {index}", "2026-02-03T09:00:00+09:00", speaker="합성 멘토")
    latest = _write(history, subject, "조건 확인", "2026-02-03T09:00:00+09:00", speaker="다른 멘토")
    result = _read(history, subject, mentor="합성 멘토", horizon="합성 한 분기", limit=1,
                   **{"from": "2026-02-02T00:00:00+09:00", "to": "2026-02-02T23:59:59+09:00"})
    assert result["matched_count"] == 1 and result["items"][0]["claim_id"] == old and result["next_after"] is None
    assert _read(history, claim_id=latest)["items"][0]["claim_id"] == latest


def test_history_http_token_scope_and_account_parameters(history, signing_key):
    seed_cases(history, [14])
    gateway = _gateway()
    gateway.native_knowledge = history
    app = create_http_app(gateway, JWTTokenVerifier(_config(["knowledge.read", MENTOR_HISTORY_READ_PERMISSION]), _jwks(signing_key)))
    good = {"Authorization": "Bearer " + _jwt(signing_key)}
    other = {"Authorization": "Bearer " + _jwt(signing_key, sub="fixture-other")}
    params = {"subject_ref": CASES[14]["input"]["subject_id"], "as_of": LATE}
    with TestClient(app, base_url="https://mcp.example.test") as client:
        assert client.get(API, params=params, headers={"X-User": "fixture-reader"}).status_code == 401
        assert client.get(API, params=params, headers={**other, "X-User": "fixture-reader"}).status_code == 403
        for bad in ({"account_id": "synthetic:holder"}, {"portfolio_id": "portfolio-beta"}, {"as_of": "2026-02-04"}):
            assert client.get(API, params={**params, **bad}, headers=good).status_code == 400
        assert client.post(API, headers=good, json=params).status_code == 405
        response = client.get(API, params=params, headers=good)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        assert response.json()["items"][0]["statement"] == CASES[14]["input"]["observations"][0]["text"]
        assert all(value not in response.text for value in (
            "Synthetic position exists", "synthetic:holder", "Unselected synthetic full body", "synthetic:approval",
        ))


def test_existing_excerpt_annotation_requires_fresh_trusted_approval(setup, tmp_path):
    client, headers, _, _, backends = setup
    subject, statement = "synthetic:note", "Assumptions still apply while orders improve."
    material = {"text": statement, "publisher": "Synthetic desk", "published_at": timepoint(BASE),
                "source_kind": "mentor_note", "speaker": "mentor-a"}
    candidate = {"quote": statement, "subject_refs": [subject], "conditions": ["while orders improve"]}
    original = _preview(client, headers, **material, candidates=[candidate])
    _approve(client, original)
    _apply(client, headers, original)
    store = NativeKnowledgeStore(tmp_path / "native-write")
    old_time = store.read_journal()[-1]["committed_at"]["value"]
    original_id = original["candidates"][0]["claim_id"]
    candidate["mentor_history"] = {"speaker_status": "uncertain"}
    annotation = _preview(client, headers, **material, candidates=[candidate])
    selected, = annotation["candidates"]
    assert selected["annotation_only"] and selected["claim_id"] == original_id
    payload = backends["fixture-reader"].connector_review(annotation["preview_id"])["canonical_payload"]
    _validate(payload, "knowledge-write-request.schema.json")
    attempt = _call(client, headers, "apply_knowledge_update", {key: annotation[key] for key in ("preview_id", "confirmation")})
    assert attempt["isError"] and len(store.read_journal()) == 1
    _approve(client, annotation)
    _apply(client, headers, annotation)
    new_time = store.read_journal()[-1]["committed_at"]["value"]
    before, = _read(store, subject, as_of=old_time)["items"]
    after, = _read(store, subject, as_of=new_time)["items"]
    assert before["speaker_status"] == "attributed" and after["speaker_status"] == "uncertain"
    for key in ("event_id", "claim_id", "conditions", "source", "statement"):
        assert before[key] == after[key]
    assert _preview(client, headers, **material, candidates=[candidate])["status"] == "no_changes"


def test_rejects_dangling_links_ungrounded_reason_and_foreign_speaker(history):
    prior = _write(history, WITHDRAWN, "Recover if orders improve.", speaker="mentor-a")
    with pytest.raises(KnowledgeRejected, match="requires_approved_excerpt"):
        _write(history, WITHDRAWN, "Quoted report", BASE, meta={"source_role": "citation", "origin_claim_id": "missing"})
    with pytest.raises(KnowledgeRejected, match="reason_must_quote_excerpt"):
        _write(history, WITHDRAWN, "New view", LATE, speaker="mentor-a", meta={
            "kind": "withdrawal", "previous_claim_id": prior, "reason": "invented reason",
        })
    with pytest.raises(KnowledgeRejected, match="view_scope_mismatch"):
        _write(history, WITHDRAWN, "Withdrawn because delayed", LATE, speaker="mentor-b", meta={
            "kind": "withdrawal", "previous_claim_id": prior, "reason": "delayed",
        })


if __name__ == "__main__":
    import uvicorn
    from cryptography.hazmat.primitives.asymmetric import rsa

    parser = argparse.ArgumentParser(description="Serve synthetic T32 replay on loopback")
    parser.add_argument("--port", type=int, default=18092)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="investkitchen-t32-") as folder:
        root = Path(folder)
        fixture_store = NativeKnowledgeStore(root / "synthetic-knowledge")
        references = seed_cases(fixture_store, [3, 5, 7, 8, 9, 11, 12, 14])
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        fixture_gateway = _gateway()
        fixture_gateway.native_knowledge = NativeKnowledgeStore(fixture_store.root, read_only=True)
        config = _config(["knowledge.read", MENTOR_HISTORY_READ_PERMISSION])
        (root / "bearers.json").write_text(json.dumps({
            "reader": _jwt(key), "other": _jwt(key, sub="fixture-other"),
            "withdrawal_claim_id": references[7, 1],
        }), encoding="utf-8")
        print(root, flush=True)
        uvicorn.run(create_http_app(fixture_gateway, JWTTokenVerifier(config, _jwks(key))),
                    host="127.0.0.1", port=args.port, access_log=False)


def test_standing_registration_cannot_add_mentor_annotation(history):
    text = "Synthetic mentor statement."
    material = {"text": text, "source_kind": "mentor_note", "publisher": "Synthetic desk",
                "speaker": "mentor-a", "published_at": timepoint(BASE),
                "candidates": [{"quote": text}]}
    now = datetime.fromisoformat(BASE)
    preview, _ = prepare_pasted_knowledge_preview({"source_material": material}, history, now=now)
    history.commit(preview=preview, validation=VALIDATION, committed_at=now)
    material["candidates"][0]["mentor_history"] = {"source_role": "original"}
    blocked, result = prepare_pasted_knowledge_preview({"source_material": material}, history, now=now)
    assert blocked is None
    assert result["reason"] == "knowledge_lifecycle_change_requires_review"
    assert result["next_tool"] == "preview_knowledge_update"
