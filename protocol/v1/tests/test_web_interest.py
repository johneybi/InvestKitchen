from datetime import datetime, timezone
import json
import sqlite3
from types import SimpleNamespace

import pytest

from protocol.v1.runtime.research_thesis_store import ThesisError
from protocol.v1.runtime.web_interest import InterestHandler, edition_catalog
from protocol.v1.runtime.web_reviews import WebReviews


def grant(subject="alice", scope="scope-a", permissions=("market_edition.read", "watchlist.read", "watchlist.update")):
    return SimpleNamespace(subject=subject, market_edition_scope_id=scope, permissions=permissions)


def item(market="KR", symbol="KRX:000001", name="같은 이름", theme="반도체"):
    return {"market": market, "symbol": symbol, "name": name, "theme": theme}


def approval(subject="alice", request_id="request-1"):
    # These stand in for the common coordinator's already verified receipt.
    return {"subject": subject, "request_id": request_id, "content_hash": "verified-hash", "session_key": "session"}


@pytest.fixture
def setup(tmp_path):
    database = tmp_path / "web-data.sqlite"
    db = sqlite3.connect(database)
    handler = InterestHandler(lambda _: [], clock=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
    handler.initialize(db)
    db.commit()
    yield database, db, handler
    db.close()


def apply(handler, db, actor, request_id, action="add", version=0, row=None):
    candidate, display = handler.preview(db, actor, "", {"action": action, "base_version": version, "item": row or item()})
    return handler.apply(db, actor, "", candidate, approval(actor.subject, request_id)), display, candidate


def test_relogin_isolation_deduplication_and_removal(setup):
    database, db, handler = setup
    result, display, candidate = apply(handler, db, grant(), "one")
    assert display == {"before": None, "after": item()}
    assert result == {"status": "applied", "changed": True, "version": 1}
    db.commit()
    with sqlite3.connect(database) as new_session:
        assert handler.list(new_session, grant())["items"][0]["name"] == "같은 이름"
        assert handler.list(new_session, grant("bob")) == {"version": 0, "items": []}
        assert handler.apply(new_session, grant(), "", candidate, approval(request_id="one")) == result
        duplicate, _, _ = apply(handler, new_session, grant(), "two", version=1, row=item(name="다른 표시명"))
        assert duplicate == {"status": "applied", "changed": False, "version": 1}
        assert handler.list(new_session, grant())["items"][0]["name"] == "같은 이름"
        added, _, _ = apply(handler, new_session, grant(), "three", version=1, row=item(theme="AI"))
        assert added["version"] == 2
        removed, display, _ = apply(handler, new_session, grant(), "four", "remove", 2)
        assert display["before"]["theme"] == "반도체" and display["after"] is None
        assert removed["version"] == 3
        assert [row["theme"] for row in handler.list(new_session, grant())["items"]] == ["AI"]
        assert handler.list(new_session, grant("bob"))["items"] == []


def test_grant_receipt_conflict_and_transaction_rollback(setup):
    _, db, handler = setup
    actor = grant()
    candidate, _ = handler.preview(db, actor, "", {"action": "add", "base_version": 0, "item": item()})
    for bad in (grant(permissions=()), grant(permissions=("market_edition.read",))):
        with pytest.raises(ThesisError):
            handler.list(db, bad)
        with pytest.raises(ThesisError):
            handler.preview(db, bad, "", candidate)
    readonly = grant(permissions=("watchlist.read",))
    assert handler.list(db, readonly)["items"] == []
    with pytest.raises(ThesisError):
        handler.preview(db, readonly, "", candidate)
    with pytest.raises(ThesisError):
        handler.apply(db, readonly, "", candidate, approval())
    with pytest.raises(ThesisError):
        handler.apply(db, actor, "", candidate, approval("bob"))
    with pytest.raises(ThesisError):
        handler.apply(db, actor, "", candidate, {})
    with pytest.raises(ThesisError):
        handler.authorize(actor, "another-user")
    assert handler.list(db, actor)["items"] == []
    handler.apply(db, actor, "", candidate, approval())
    db.rollback()
    assert handler.list(db, actor)["items"] == []
    handler.apply(db, actor, "", candidate, approval())
    db.commit()
    with pytest.raises(ThesisError) as stale:
        handler.preview(db, actor, "", candidate)
    assert stale.value.status == 409
    with pytest.raises(ThesisError) as reuse:
        handler.apply(db, actor, "", {**candidate, "item": item(theme="AI")}, approval())
    assert reuse.value.body["error"] == "request_id_reused"


def test_theme_only_and_search_before_removal(setup):
    _, db, handler = setup
    actor = grant()
    theme = item(symbol="", name="", theme="합성 테마")
    result, display, _ = apply(handler, db, actor, "theme-add", row=theme)
    assert display["after"] == {**theme, "name": "합성 테마"}
    assert result["version"] == 1
    handler.clock = lambda: datetime(2026, 12, 3, tzinfo=timezone.utc)
    apply(handler, db, actor, "theme-remove", "remove", 1, row=theme)
    assert handler.list(db, actor)["items"] == []
    before = handler.search(db, actor, query="합성", as_of="2026-12-02T00:00:00Z")
    assert [(row["type"], row["name"]) for row in before["items"]] == [("theme", "합성 테마")]
    assert not handler.search(db, actor, query="합성", as_of="2026-12-03T00:00:00Z")["items"]
    assert not handler.search(db, grant("bob"), query="합성", as_of="2026-12-02T00:00:00Z")["items"]


def test_search_authorized_projection_market_time_paging_and_errors(setup):
    _, db, handler = setup
    actor = grant()
    apply(handler, db, actor, "own", row=item())
    apply(handler, db, grant("bob"), "other", row=item(name="비공개", theme="숨김"))
    db.commit()
    def record(market, symbol, stamp, edition, name="같은 이름"):
        return {"type": "stock", "market": market, "id": symbol, "name": name,
                "as_of": stamp, "detail_ref": {"edition_id": edition}}
    handler.catalog = lambda _: [record("KR", "KRX:000001", "2026-11-01T00:00:00Z", "ed-1"),
                                 record("US", "ABC", "2026-11-02T00:00:00Z", "ed-2"),
                                 record("US", "FUTURE", "2027-01-01T00:00:00Z", "ed-3")]
    result = handler.search(db, actor, query="같은", as_of="2026-12-10T00:00:00Z", limit=1)
    assert result["total"] == 2 and result["next_offset"] == 1
    second = handler.search(db, actor, query="같은", as_of="2026-12-10T00:00:00Z", offset=1)
    assert {result["items"][0]["market"], second["items"][0]["market"]} == {"KR", "US"}
    kr = handler.search(db, actor, query="같은", market="KR")["items"]
    assert len(kr) == 1 and kr[0]["detail_ref"] == {"edition_id": "ed-1"}
    assert handler.search(db, actor, query="반도체", kind="theme")["total"] == 1
    assert handler.search(db, actor, query="비공개")["total"] == 0
    assert handler.search(db, actor, query="숨김")["total"] == 0
    assert handler.search(db, grant(permissions=("watchlist.read",)), query="같은")["total"] == 1
    with pytest.raises(ValueError):
        handler.search(db, actor, query="x", as_of="2026-12-01")
    handler.catalog = lambda _: (_ for _ in ()).throw(sqlite3.OperationalError("offline"))
    with pytest.raises(sqlite3.OperationalError):
        handler.search(db, actor, query="같은")


def test_market_catalog_uses_scope_and_preserves_published_time(tmp_path):
    db_path = tmp_path / "editions.sqlite"
    with sqlite3.connect(db_path) as db:
        db.execute("CREATE TABLE editions(scope_id TEXT, edition_id TEXT, market TEXT, accepted_at TEXT, payload TEXT)")
        def add(scope, edition, name):
            payload = {"edition_id": edition, "market": "KR", "published_at": "2026-12-01T01:00:00Z",
                       "source_cutoff_at": "2026-12-01T00:00:00Z", "report": {"themes": ["합성테마"],
                       "candidates": [{"candidate_id": "KRX:1", "name": name, "reason": "secret"}]}}
            db.execute("INSERT INTO editions VALUES (?, ?, ?, ?, ?)",
                       (scope, edition, "KR", "2026-12-01T02:00:00Z", json.dumps(payload)))
        add("scope-a", "a", "공개 후보")
        add("scope-b", "b", "다른 범위")
    records = edition_catalog(db_path, grant())
    assert len(records) == 2
    assert {row["name"] for row in records} == {"공개 후보", "합성테마"}
    assert all(row["as_of"] == "2026-12-01T02:00:00.000000+00:00" for row in records)
    assert all(row["detail_ref"] == {"edition_id": "a"} for row in records)
    assert "secret" not in json.dumps(records)


def test_common_review_trusted_approval_cancel_and_recovery(tmp_path):
    path = tmp_path / "web-data.sqlite"
    handler = InterestHandler(lambda _: [], clock=lambda: datetime(2026, 12, 1, tzinfo=timezone.utc))
    reviews = WebReviews(path, {"watchlist": handler}, clock=lambda: 1000)
    reviews.initialize()
    with reviews.connect(write=True) as db:
        handler.initialize(db)
    identity = lambda: ({"session_key": "alice-session", "expires_at": 2000}, grant())
    other = lambda: ({"session_key": "bob-session", "expires_at": 2000}, grant("bob"))
    values = {"action": "add", "base_version": 0, "item": item()}
    review = reviews.preview(identity, "watchlist", "", values)
    with reviews.connect() as db:
        assert handler.list(db, grant())["items"] == []
    with pytest.raises(ThesisError):
        reviews.result(other, review["request_id"])
    with pytest.raises(ThesisError):
        reviews.decide(identity, review["request_id"], "approve", "forged")
    assert reviews.decide(identity, review["request_id"], "cancel", review["content_hash"])["status"] == "cancelled"
    with reviews.connect() as db:
        assert handler.list(db, grant())["items"] == []
    review = reviews.preview(identity, "watchlist", "", values)
    accepted = reviews.decide(identity, review["request_id"], "approve", review["content_hash"])
    assert accepted["result"] == {"status": "applied", "changed": True, "version": 1}
    reopened = WebReviews(path, {"watchlist": handler}, clock=lambda: 1001)
    assert reopened.result(identity, review["request_id"]) == accepted
    assert reopened.decide(identity, review["request_id"], "approve", review["content_hash"]) == accepted
    with reopened.connect() as db:
        assert len(handler.list(db, grant())["items"]) == 1
