from pathlib import Path
from datetime import datetime
from hashlib import sha256
import os

import pytest
from starlette.testclient import TestClient

from protocol.v1.adapters.whisper_excerpt import Edition, ExcerptUnavailable, WhisperExcerptReader
from protocol.v1.runtime.analysis_methods import history_lookup, origin_locator
from protocol.v1.runtime.whisper_reference import TranscriptPin
from protocol.v1.tools.analysis_method_fixture import CUTOFF, METHOD_ID, proposal
from protocol.v1.tools.serve_research_thesis_fixture import auth, approval_request, create_fixture
from protocol.v1.tools.whisper_excerpt_fixture import (
    CORRECTION, CORRECTION_AT, ORIGINAL, ORIGINAL_AT, RUN, SUBJECT, VIEWER, StageThreeMentorExcerpts,
    launch_whisper, seed_t07,
)
from protocol.v1.transport.analysis_method_http import API as METHODS
from protocol.v1.transport.whisper_excerpt_http import API


def test_transcript_ref_and_local_provider_validation():
    original = "https://whisper-studio.invalid/run/host/" + "0" * 64
    correction = original[:-64] + "1" * 64
    pin = TranscriptPin.parse(original)
    assert pin.edition_ref == "whisper:sha256:" + "0" * 64
    assert origin_locator({"transcript_ref": correction}) == origin_locator({"transcript_ref": original})
    assert origin_locator({"transcript_ref": original.replace("/host/", "/viewer/")}) == origin_locator(
        {"transcript_ref": original},
    )
    assert TranscriptPin.parse(original.replace("/run/", "/../run/")) is None
    for endpoint in ("https://127.0.0.1:8080/", "http://localhost:8080/", "http://127.0.0.1:8080/",
                     "http://127.0.0.1:8080/" + "x" * 32 + "/mcp?other=1"):
        with pytest.raises(ValueError):
            WhisperExcerptReader(endpoint)


@pytest.fixture
def bridge(tmp_path):
    from contextlib import nullcontext

    archive = tmp_path / "excerpt-archive"

    class SyntheticReader:
        def read(self, pin):
            path = archive / pin.run_id / pin.utterance_id / (pin.snapshot_sha256 + ".json")
            if not path.is_file():
                return None
            raw = path.read_bytes()
            assert sha256(raw).hexdigest() == pin.snapshot_sha256
            edition = Edition.model_validate_json(raw)
            edition.validate_pin(pin)
            return edition

    source = os.environ.get("INVEST_TEST_WHISPER_MCP_DIR")
    knowledge = StageThreeMentorExcerpts(archive)
    market = tmp_path / "market.sqlite"
    edition_id, cutoff = seed_t07(market, knowledge.original_ref)
    with (launch_whisper(Path(source), tmp_path) if source else nullcontext(SyntheticReader())) as reader:
        origin = "http://127.0.0.1:18092"
        _, app, bearer = create_fixture(
            tmp_path / "research.sqlite", origin, method_lookup=history_lookup(knowledge),
            whisper=(knowledge, reader, market),
        )
        with TestClient(app, base_url=origin) as client:
            yield client, bearer, knowledge, reader, edition_id, cutoff


def transcript(client, bearer, key, *, as_of=CUTOFF, identity="writer", **query):
    return client.get(API, headers=auth(bearer(identity)), params={
        "claim_id": "claim:pasted:" + key, "as_of": as_of, **query,
    })


def test_windows_whisper_provenance_and_exact_t07_citation(bridge):
    client, bearer, knowledge, reader, edition_id, cutoff = bridge
    first = transcript(client, bearer, "whisper-original", as_of=ORIGINAL_AT).json()
    later = transcript(client, bearer, "whisper-correction", as_of=CORRECTION_AT).json()
    replay = transcript(client, bearer, "whisper-original", as_of=cutoff, edition_id=edition_id).json()
    assert first["edition"] == replay["edition"]
    assert first["quote"] == replay["quote"] == ORIGINAL
    assert first["edition"]["revision_id"] == "original"
    assert later["edition"]["revision_id"] == "correction-1" and later["quote"] == CORRECTION
    assert first["origin_id"] == later["origin_id"] == f"whisper:{RUN}:host"
    assert first["snapshot_sha256"] != later["snapshot_sha256"]
    assert first["edition"]["focus"]["start_ms"] == 7000
    assert first["edition"]["start_char"] == 2
    assert first["edition"]["before"]["text"] == VIEWER
    assert first["edition"]["after"]["speaker"]["status"] == "uncertain"
    assert replay["edition"]["last_confirmed"] == {"start_ms": 17000, "end_ms": 19400}
    assert replay["edition"]["status"] == "interrupted" and replay["observation_only"]
    assert replay["t07"]["shared_origin_count"] == 1
    assert replay["t07"]["matching_source_ids"] == ["quote-0910"]
    assert transcript(client, bearer, "whisper-correction", as_of=cutoff, edition_id=edition_id).json()[
        "t07"]["matching_source_ids"] == []
    assert transcript(client, bearer, "whisper-correction", as_of=ORIGINAL_AT).status_code == 404
    assert transcript(client, bearer, "whisper-original", as_of=ORIGINAL_AT, edition_id=edition_id).status_code == 404
    assert transcript(client, bearer, "whisper-original", identity="other").status_code == 404
    assert transcript(client, bearer, "whisper-original", identity="requester").status_code == 403
    assert transcript(client, bearer, "whisper-original", identity="holder").status_code == 200
    assert transcript(client, bearer, "whisper-original", identity="holder", as_of=cutoff,
                      edition_id=edition_id).status_code == 403
    assert client.get(API).status_code == 401
    assert client.post(API, headers=auth(bearer("writer"))).status_code == 405
    pin = TranscriptPin.parse(knowledge.original_ref)
    assert reader.read(TranscriptPin("outside", pin.utterance_id, pin.snapshot_sha256)) is None
    assert reader.read(TranscriptPin(pin.run_id, pin.utterance_id, "0" * 64)) is None


def test_viewer_attribution_and_saved_analysis_method_use_pinned_evidence(bridge):
    client, bearer, _, _, _, _ = bridge
    viewer = transcript(client, bearer, "whisper-viewer").json()["edition"]["focus"]["speaker"]
    assert viewer == {"status": "confirmed", "role": "viewer", "name": "synthetic-viewer"}
    history = client.get("/api/v1/mentor-history", headers=auth(bearer("writer")), params={
        "subject_ref": SUBJECT, "as_of": CUTOFF,
    }).json()
    items = {row["claim_id"]: row for row in history["items"]}
    assert items["claim:pasted:whisper-viewer"]["speaker_status"] == "uncertain"
    assert items["claim:pasted:whisper-correction"]["initial_claim_id"] == "claim:pasted:whisper-original"
    assert items["claim:pasted:whisper-original"]["state"] == "corrected"
    filtered = client.get("/api/v1/mentor-history", headers=auth(bearer("writer")), params={
        "subject_ref": SUBJECT, "as_of": CUTOFF, "mentor": "mentor-a",
    }).json()
    assert filtered["matched_count"] == 0
    method = f"{METHODS}/{METHOD_ID}"
    origin = "http://127.0.0.1:18092"
    csrf = client.post(METHODS + "/session", headers=auth(bearer("writer"))).json()["csrf"]
    for data in (proposal(), {"request_id": "synthetic:scoped-approve", "base_version": 1,
                             "action": "approve_conditional", "reason": "Synthetic scoped replay"}):
        draft = client.post(method + "/previews", json=data,
                            headers={"Origin": origin, "X-CSRF-Token": csrf})
        assert draft.status_code == 201, draft.text
        approval_request(client, draft.json(), csrf=csrf, origin=origin).raise_for_status()
    saved = client.get(method + "?version=2", headers=auth(bearer("writer"))).json()
    evidence = saved["change"]["evidence"][0]
    assert evidence["history"]["origin"]["claim_id"] == "claim:pasted:whisper-original"
    pinned = transcript(client, bearer, "a", relation="origin", as_of=evidence["case"]["as_of"]).json()
    assert saved["version"] == 2 and pinned["quote"] == ORIGINAL
    assert pinned["knowledge_version_id"] == evidence["history"]["origin"]["version_id"]


def test_approved_native_knowledge_pins_both_whisper_editions(tmp_path, bridge):
    pytest.importorskip("fcntl")
    from protocol.v1.adapters.common import timepoint
    from protocol.v1.runtime.knowledge_source_intake import prepare_pasted_knowledge_preview
    from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
    from protocol.v1.runtime.native_write_store import ApplyValidation
    from protocol.v1.transport.whisper_excerpt_http import _read

    _, _, fixture, reader, edition_id, cutoff = bridge
    store = NativeKnowledgeStore(tmp_path / "approved-synthetic-knowledge")
    first_id = None
    for text, reference, at in ((ORIGINAL, fixture.original_ref, ORIGINAL_AT),
                                (CORRECTION, fixture.corrected_ref, CORRECTION_AT)):
        select = {"quote": text, "subject_refs": [SUBJECT], "mentor_history": {"source_role": "original"}}
        if first_id is not None:
            select["supersedes_claim_id"] = first_id
            select["mentor_history"]["reason"] = "new signed orders"
        when = datetime.fromisoformat(at)
        preview, review = prepare_pasted_knowledge_preview({"source_material": {
            "text": text, "source_kind": "mentor_note", "publisher": "Whisper Studio",
            "speaker": "mentor-a", "source_url": reference, "published_at": timepoint(at), "candidates": [select],
        }}, store, allow_corrections=True, now=when)
        identifier = review["candidates"][0]["claim_id"]
        query = {"claim_id": identifier, "as_of": at}
        assert _read(store, reader, [RUN], query) is None
        store.commit(preview=preview, validation=ApplyValidation(True, "approved", "knowledge.write", None, "synthetic"),
                     committed_at=when, allow_corrections=True)
        assert _read(store, reader, [RUN], query)["quote"] == text
        if first_id is None:
            first_id = identifier
    original = _read(store, reader, [RUN], {"claim_id": first_id, "as_of": cutoff, "edition_id": edition_id},
                     tmp_path / "market.sqlite", "fixture-t07")
    assert original["quote"] == ORIGINAL and original["t07"]["shared_origin_count"] == 1
