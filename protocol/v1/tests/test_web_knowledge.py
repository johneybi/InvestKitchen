from datetime import datetime, timezone
from types import SimpleNamespace
import time

import pytest

from protocol.v1.runtime.research_thesis_store import ResearchThesisStore, ThesisError
from protocol.v1.runtime.web_knowledge import KnowledgeSourceHandler, WebThesisHandler
from protocol.v1.runtime.web_reviews import WebReviews


@pytest.fixture
def system(tmp_path):
    clock = [time.time()]
    db = tmp_path / "web.sqlite"
    thesis = ResearchThesisStore(db, clock=lambda: clock[0])
    thesis.initialize()
    sources = KnowledgeSourceHandler(tmp_path / "knowledge", clock=lambda: clock[0])
    handler = WebThesisHandler(thesis, sources)
    reviews = WebReviews(db, {"knowledge-source": sources, "web-thesis": handler}, clock=lambda: clock[0])
    reviews.initialize()
    with reviews.connect(write=True) as connection:
        handler.initialize(connection)
    grant = SimpleNamespace(subject="owner", client_id="local", research_thesis_scope_id="research",
                            permissions=("knowledge.read", "knowledge.write", "research_thesis.read", "research_thesis.write"))
    session = {"session_key": "session-one", "expires_at": int(clock[0]) + 900}
    return clock, sources, handler, reviews, grant, lambda: (session, grant)


def approve(reviews, identity, preview):
    return reviews.decide(identity, preview["request_id"], "approve", preview["content_hash"])


def source_preview(reviews, identity):
    return reviews.preview(identity, "knowledge-source", "", {"source_material": {
        "text": "첫 줄\n합성 근거입니다.\n마지막 줄", "candidates": [{"quote": "합성 근거입니다."}]}})


def proposal(source, version, now, text):
    return {"base_version": version - 1, "selected_groups": ["thesis"], "changes": {"thesis": {"record": {
        "schema_version": 1, "thesis_id": "synthetic:thesis", "version": version,
        "subject_id": "synthetic:subject", "horizon": "medium", "as_of": now,
        "thesis": text, "evidence_refs": [{"source_id": source["source_id"],
                                               "source_version": source["source_version"]}],
        "condition_ids": ["synthetic:condition"]}}}}


def test_approved_source_and_two_thesis_versions_restore_coordinates(system):
    clock, sources, handler, reviews, grant, identity = system
    preview = source_preview(reviews, identity)
    assert sources.list_sources(grant)["items"] == []
    result = approve(reviews, identity, preview)
    assert approve(reviews, identity, preview) == result
    source_id = result["result"]["source_id"]
    item = sources.source(grant, source_id)
    assert item["text"] == "첫 줄\n합성 근거입니다.\n마지막 줄"
    excerpt = item["excerpts"][0]
    assert excerpt["source_locator"] == "lines 2-2, chars [4,13)"
    assert reviews.result(identity, preview["request_id"])["result"]["source_id"] == source_id
    with pytest.raises(ThesisError) as duplicate:
        source_preview(reviews, identity)
    assert duplicate.value.body["review"]["reason"] == "source_already_registered"

    clock[0] += 2
    now = datetime.fromtimestamp(int(clock[0]), timezone.utc).isoformat()
    first = proposal(excerpt, 1, now, "첫 가설")
    first["changes"]["thesis"]["condition_text"] = "매출 증가 확인"
    v1 = reviews.preview(identity, "web-thesis", "synthetic:thesis", first)
    assert v1["review"]["changes"]["thesis"]["after"]["condition_text"] == "매출 증가 확인"
    approve(reviews, identity, v1)
    second = proposal(excerpt, 2, now, "수정 가설")
    v2 = reviews.preview(identity, "web-thesis", "synthetic:thesis", second)
    assert v2["review"]["changes"]["thesis"]["before"]["thesis"]["thesis"] == "첫 가설"
    assert v2["review"]["changes"]["thesis"]["before"]["condition_text"] == "매출 증가 확인"
    assert v2["review"]["changes"]["thesis"]["after"]["condition_text"] == ""
    approve(reviews, identity, v2)
    reopened_sources = KnowledgeSourceHandler(sources.root, clock=lambda: clock[0])
    reopened = WebThesisHandler(ResearchThesisStore(handler.store.database, clock=lambda: clock[0]), reopened_sources)
    assert reopened.detail(grant, "synthetic:thesis", version=1)["thesis"]["thesis"] == "첫 가설"
    assert reopened.detail(grant, "synthetic:thesis", version=1)["condition_text"] == "매출 증가 확인"
    assert reopened.detail(grant, "synthetic:thesis", version=2)["thesis"]["thesis"] == "수정 가설"
    assert reopened_sources.source(grant, source_id)["excerpts"][0] == excerpt
    assert reopened.list_theses(grant)["items"][0]["version"] == 2


def test_scope_cancellation_stale_reviews_and_forged_sources(system):
    clock, sources, handler, reviews, grant, identity = system
    cancelled = source_preview(reviews, identity)
    reviews.decide(identity, cancelled["request_id"], "cancel", cancelled["content_hash"])
    assert sources.list_sources(grant)["items"] == []
    accepted = approve(reviews, identity, source_preview(reviews, identity))
    source = sources.source(grant, accepted["result"]["source_id"])["excerpts"][0]
    clock[0] += 2
    now = datetime.fromtimestamp(int(clock[0]), timezone.utc).isoformat()
    other = SimpleNamespace(subject="other", client_id="local", research_thesis_scope_id="research",
                            permissions=grant.permissions)
    foreign = lambda: ({"session_key": "other", "expires_at": int(clock[0]) + 900}, other)
    with pytest.raises(ThesisError) as error:
        reviews.preview(foreign, "web-thesis", "synthetic:thesis", proposal(source, 1, now, "forged"))
    assert error.value.body["error"] == "source_not_found"
    no_write = SimpleNamespace(**{**grant.__dict__, "permissions": ("knowledge.read",)})
    with pytest.raises(ThesisError):
        reviews.preview(lambda: (identity()[0], no_write), "knowledge-source", "", {"source_material": {"text": "x"}})
    p1 = reviews.preview(identity, "web-thesis", "synthetic:thesis", proposal(source, 1, now, "one"))
    p2 = reviews.preview(identity, "web-thesis", "synthetic:thesis", proposal(source, 1, now, "two"))
    approve(reviews, identity, p1)
    with pytest.raises(ThesisError) as stale:
        approve(reviews, identity, p2)
    assert stale.value.body["error"] == "version_conflict"
    with pytest.raises(ThesisError):
        handler.detail(other, "synthetic:thesis", version=1)
    assert handler.detail(grant, "synthetic:thesis", version=1)["thesis"]["thesis"] == "one"
    foreign_preview = reviews.preview(foreign, "knowledge-source", "", {
        "source_material": {"text": "other synthetic source"}})
    foreign_id = approve(reviews, foreign, foreign_preview)["result"]["source_id"]
    foreign_source = sources.source(other, foreign_id)["excerpts"][0]
    clock[0] += 2
    foreign_now = datetime.fromtimestamp(int(clock[0]), timezone.utc).isoformat()
    with pytest.raises(ThesisError) as hidden:
        reviews.preview(foreign, "web-thesis", "synthetic:thesis", proposal(foreign_source, 2, foreign_now, "two"))
    assert hidden.value.body == {"error": "source_not_found"}
    assert handler.list_theses(other) == {"items": [], "next_after": None}


def test_source_recovery_after_web_review_transaction_rollback(system):
    _, sources, _, reviews, grant, identity = system
    preview = source_preview(reviews, identity)
    with pytest.raises(RuntimeError):
        with reviews.connect(write=True) as db:
            row = db.execute("SELECT * FROM web_reviews WHERE request_id=?", (preview["request_id"],)).fetchone()
            import json
            sources.apply(db, grant, "", json.loads(row["candidate"]), {
                "subject": grant.subject, "session_key": identity()[0]["session_key"],
                "request_id": preview["request_id"], "content_hash": preview["content_hash"]})
            raise RuntimeError("simulate lost response")
    result = reviews.result(identity, preview["request_id"])
    assert result["status"] == "applied"
    assert approve(reviews, identity, preview)["result"] == result["result"]
    assert len(sources._store(grant).read_journal()) == 1


def test_thesis_and_condition_roll_back_with_review(system):
    clock, sources, handler, reviews, grant, identity = system
    source_id = approve(reviews, identity, source_preview(reviews, identity))["result"]["source_id"]
    excerpt = sources.source(grant, source_id)["excerpts"][0]
    clock[0] += 2
    draft = proposal(excerpt, 1, datetime.fromtimestamp(int(clock[0]), timezone.utc).isoformat(), "draft")
    draft["changes"]["thesis"]["condition_text"] = "check later"
    preview = reviews.preview(identity, "web-thesis", "synthetic:thesis", draft)
    with pytest.raises(RuntimeError):
        with reviews.connect(write=True) as db:
            import json
            row = db.execute("SELECT * FROM web_reviews WHERE request_id=?", (preview["request_id"],)).fetchone()
            handler.apply(db, grant, "synthetic:thesis", json.loads(row["candidate"]), {
                "subject": grant.subject, "session_key": identity()[0]["session_key"],
                "request_id": preview["request_id"], "content_hash": preview["content_hash"]})
            raise RuntimeError("simulate interruption")
    assert handler.list_theses(grant)["items"] == []
    assert reviews.result(identity, preview["request_id"])["status"] == "pending"
    approve(reviews, identity, preview)
    assert handler.detail(grant, "synthetic:thesis", version=1)["condition_text"] == "check later"
