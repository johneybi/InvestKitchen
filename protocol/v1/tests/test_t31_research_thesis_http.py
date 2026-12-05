"""Execute the T31 store and HTTPS-shaped browser contract with synthetic identities."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sqlite3
import time

import pytest
from starlette.testclient import TestClient

from protocol.v1.security.oauth_resource import READ_SCOPE
from protocol.v1.tools.serve_research_thesis_fixture import (
    HOLDER, REQUESTER, approval_request, auth, create_fixture, load_fixture, open_session,
    orders_proposals, preview_request, replay_proposals, save,
)
from protocol.v1.transport.research_thesis_http import API, COOKIE
from protocol.v1.tests.test_mcp_http import signing_key


ORIGIN = "http://127.0.0.1:8091"
FORGED = {"X-Forwarded-User": "writer", "X-Remote-User": "writer", "X-Account-Id": HOLDER}


@pytest.fixture
def fixture(tmp_path):
    clock = [time.time()]
    store, app, bearer = create_fixture(tmp_path / "research.sqlite", ORIGIN, clock=lambda: clock[0])
    with TestClient(app, base_url=ORIGIN) as client:
        yield client, app, bearer, store, clock


def initial():
    return next(orders_proposals())


def preview(client, thesis_id, payload, csrf):
    response = preview_request(client, thesis_id, payload, csrf=csrf, origin=ORIGIN)
    assert response.status_code == 201, response.text
    return response.json()


def check_sources(detail):
    evidence = detail["evidence"]
    pin = lambda ref: f'{ref["source_id"]}@{ref["source_version"]}'
    assert [pin(ref) for ref in evidence["resolved_evidence"]] == [pin(source) for source in evidence["sources"]]
    return [pin(ref) for ref in evidence["resolved_evidence"]], [pin(ref) for ref in evidence["missing_evidence"]]


def test_replay_executes_all_sixteen_storage_cases(fixture):
    client, app, bearer, _, _ = fixture
    csrf = open_session(client, bearer("writer"))
    holder = auth(bearer("holder"))
    suite = load_fixture("replay")
    assert [case["number"] for case in suite["cases"]] == list(range(1, 17))
    for case in suite["cases"]:
        thesis_id = "synthetic:replay:" + case["id"]
        for _, payload in replay_proposals(case):
            save(client, thesis_id, payload, csrf, ORIGIN)

        # Open a new, cookieless session after every case has been saved.
        with TestClient(app, base_url=ORIGIN) as fresh:
            data = case["input"]
            path = f"{API}/{thesis_id}"
            listed = fresh.get(API, params={"subject_id": data["subject_id"], "horizon": data["horizon"]}, headers=holder)
            assert listed.status_code == 200
            expected = case["expected"]["storage"]
            if not expected:
                assert listed.json() == {"items": [], "next_after": None}
                assert fresh.get(path, headers=holder).status_code == 404
                continue
            assert [(item["thesis_id"], item["version"]) for item in listed.json()["items"]] == [(thesis_id, expected[-1]["version"])]
            for fixed, edition in zip(expected, data["editions"], strict=True):
                assert fixed["label"] == edition["label"]
                exact = fresh.get(path, params={"version": fixed["version"]}, headers=holder)
                assert exact.status_code == 200, (case["id"], exact.text)
                actual = exact.json()
                assert check_sources(actual) == (fixed["resolved"], fixed["missing"]), case["id"]
                for source in actual["evidence"]["sources"]:
                    observation = next(row for row in data["observations"]
                                       if row["source_id"] == source["source_id"] and row["source_version"] == source["source_version"])
                    assert source["text"] == observation["text"]
                assert fresh.get(path, params={"as_of": edition["as_of"]}, headers=holder).json() == actual
                assert actual["thesis"]["thesis"] == edition["thesis"]
                if "holder_strategy_version" in fixed:
                    private = fresh.get(path, params={"account_id": HOLDER}, headers=holder).json()["account_context"]
                    assert private == {"thesis_version": fixed["version"], **edition["account_context"]}
                    assert private["strategy_ref"]["version"] == fixed["holder_strategy_version"]
                    wrong = fresh.get(path, params={"account_id": HOLDER}, headers={**auth(bearer("requester")), **FORGED})
                    assert wrong.status_code == fixed["foreign_account_status"]
                    assert wrong.json() == {"error": "not_found"}
                    requester = fresh.get(path, params={"account_id": REQUESTER}, headers=auth(bearer("requester")))
                    assert requester.json()["account_context"] is None
                    assert "account_context" not in actual
            assert fresh.get(path, headers=holder).json()["thesis"]["version"] == expected[-1]["version"]


def test_preview_approves_only_selected_and_restores_strategy_and_judgments(fixture):
    client, app, bearer, _, _ = fixture
    csrf = open_session(client, bearer("writer"))
    (thesis_id, first), (_, second) = orders_proposals()
    first_context = {
        "account_id": HOLDER,
        "strategy_ref": {"strategy_id": "synthetic:strategy-a", "version": 7},
        "condition_ids": ["synthetic:check-initial-shipments"],
        "judgments": [{"judgment_id": "synthetic:j1", "as_of": "2026-01-05T00:00:00Z", "text": "Initial judgment"}],
    }
    first["changes"]["account_context"] = first_context
    first["selected_groups"].append("account_context")
    v1 = preview(client, thesis_id, first, csrf)
    assert v1["changes"]["thesis"]["before"] is None
    assert client.get(f"{API}/{thesis_id}").status_code == 404
    html = client.get(v1["review_path"])
    assert html.headers["cache-control"] == "no-store"
    assert html.headers["referrer-policy"] == "same-origin"
    assert "변경 전" in html.text and "변경 후" in html.text
    assert "선택한 변경 승인 및 저장" in html.text
    assert approval_request(client, v1, csrf=csrf, origin=ORIGIN).json()["status"] == "applied"
    assert approval_request(client, v1, csrf=csrf, origin=ORIGIN).json()["status"] == "already_applied"

    second_context = {
        **first_context, "strategy_ref": {"strategy_id": "synthetic:strategy-a", "version": 8},
        "condition_ids": ["synthetic:check-corrected-shipments"],
        "judgments": first_context["judgments"] + [
            {"judgment_id": "synthetic:j2", "as_of": "2026-01-06T00:00:00Z", "text": "Weakening after correction"}
        ],
    }
    second["changes"]["account_context"] = second_context
    v2 = preview(client, thesis_id, second, csrf)
    html = client.get(v2["review_path"]).text
    assert "보류" in html and "Weakening after correction" in html
    assert v2["changes"]["thesis"]["before"]["thesis"]["version"] == 1
    assert v2["changes"]["thesis"]["after"]["thesis"]["version"] == 2
    assert approval_request(client, v2, csrf=csrf, origin=ORIGIN).json()["deferred_groups"] == ["account_context"]

    path = f"{API}/{thesis_id}"
    assert client.get(path, params={"account_id": HOLDER}).json()["account_context"]["strategy_ref"]["version"] == 7
    account_payload = {"base_version": 2, "selected_groups": ["account_context"],
                       "changes": {"account_context": second_context}}
    _, result = save(client, thesis_id, account_payload, csrf, ORIGIN)
    assert result["version"] == 2
    with TestClient(app, base_url=ORIGIN) as reader:
        headers = auth(bearer("holder"))
        assert reader.get(path).status_code == 401
        v1 = reader.get(path, params={"version": "1", "account_id": HOLDER}, headers=headers).json()
        assert v1["account_context"] == {"thesis_version": 1, **first_context}
        assert check_sources(v1)[0] == ["synthetic:backlog@original"]
        v2 = reader.get(path, params={"account_id": HOLDER}, headers=headers).json()
        assert v2["account_context"] == {"thesis_version": 2, **second_context}
        assert check_sources(v2)[0] == ["synthetic:backlog@correction-1"]
        historical = reader.get(path, params={"as_of": "2026-01-05T00:00:00Z"}, headers=headers)
        assert historical.json()["thesis"]["version"] == 1
        searched = reader.get(API, params={"subject_id": "synthetic:company-a", "from": "2026-01-05T09:00:00+09:00",
                                           "to": "2026-01-05T00:00:00Z"}, headers=headers)
        assert [item["version"] for item in searched.json()["items"]] == [1]


def test_authentication_session_csrf_scope_target_expiry_and_receipt(fixture):
    client, app, bearer, store, clock = fixture
    thesis_id, payload = initial()
    write = bearer("writer")
    assert client.get(API, headers=FORGED).status_code == 401
    assert client.get(API, headers=auth(bearer("writer", aud="https://else.example.test/mcp"))).status_code == 401
    assert client.get(API, headers=auth(bearer("unentitled"))).status_code == 403
    assert client.post(API + "/session", headers=auth(bearer("holder"))).status_code == 403
    assert client.post(API + "/session", headers=auth(bearer("writer", scope=READ_SCOPE))).status_code == 403
    csrf = open_session(client, write)
    assert preview_request(client, thesis_id, payload, csrf="wrong", origin=ORIGIN).json()["error"] == "invalid_csrf"
    assert preview_request(client, thesis_id, payload, csrf=csrf, origin="http://foreign.test").json()["error"] == "invalid_origin"
    assert preview_request(client, "synthetic:wrong-target", payload, csrf=csrf, origin=ORIGIN).status_code == 400
    assert preview_request(client, thesis_id, {**payload, "changes": {**payload["changes"],
                           "account_context": {"account_id": REQUESTER}}}, csrf=csrf, origin=ORIGIN).status_code == 404
    view = preview(client, thesis_id, payload, csrf)
    with TestClient(app, base_url=ORIGIN) as other:
        other_csrf = open_session(other, write)
        hidden = approval_request(other, view, csrf=other_csrf, origin=ORIGIN)
        assert hidden.status_code == 404
        account_csrf = open_session(other, bearer("account-writer"))
        assert preview_request(other, thesis_id, payload, csrf=account_csrf, origin=ORIGIN).status_code == 403
    assert approval_request(client, view, csrf=csrf, origin=ORIGIN, action="preview").status_code == 400
    assert approval_request(client, view, csrf="wrong", origin=ORIGIN).json()["error"] == "invalid_csrf"
    assert approval_request(client, view, csrf=csrf, origin="http://outside.test").json()["error"] == "invalid_origin"
    assert approval_request(client, view, csrf=csrf, origin=ORIGIN, content_hash="0" * 64).json()["error"] == "review_changed"
    with sqlite3.connect(store.database) as db:
        db.execute("UPDATE thesis_reviews SET receipt_hash = 'unknown' WHERE review_id = ?", (view["review_id"],))
    assert approval_request(client, view, csrf=csrf, origin=ORIGIN).json()["error"] == "invalid_approval"
    assert client.get(f"{API}/{thesis_id}").status_code == 404
    clock[0] += 301
    assert approval_request(client, view, csrf=csrf, origin=ORIGIN).status_code == 410
    clock[0] += 601
    assert preview_request(client, thesis_id, payload, csrf=csrf, origin=ORIGIN).status_code == 401


def test_concurrent_retry_and_conflict_preserve_proposed_draft(fixture):
    client, app, bearer, _, _ = fixture
    csrf = open_session(client, bearer("writer"))
    thesis_id, payload = initial()
    view = preview(client, thesis_id, payload, csrf)
    alternate = deepcopy(payload)
    alternate["changes"]["thesis"]["record"]["thesis"] = "<script>synthetic competing input</script>"
    losing_view = preview(client, thesis_id, alternate, csrf)
    assert "<script>" not in client.get(losing_view["review_path"]).text
    cookie = client.cookies.get(COOKIE)

    def replay():
        with TestClient(app, base_url=ORIGIN, cookies={COOKIE: cookie}) as retry:
            return approval_request(retry, view, csrf=csrf, origin=ORIGIN).json()["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: replay(), range(2))) == ["already_applied", "applied"]
    losing = approval_request(client, losing_view, csrf=csrf, origin=ORIGIN)
    assert losing.status_code == 409
    assert losing.json()["proposed"] == alternate
    assert losing.json()["current"]["thesis"]["thesis"] == payload["changes"]["thesis"]["record"]
    assert preview_request(client, thesis_id, alternate, csrf=csrf, origin=ORIGIN).status_code == 409
    assert client.get(losing_view["review_path"]).status_code == 200
    assert client.get(f"{API}/{thesis_id}", headers=auth(bearer("other"))).status_code == 404
    assert client.get(API, headers=auth(bearer("other"))).json() == {"items": [], "next_after": None}


def test_failed_approval_transaction_rolls_back_and_restart_recovers_commit(fixture):
    client, _, bearer, store, clock = fixture
    csrf = open_session(client, bearer("writer"))
    thesis_id, payload = initial()
    view = preview(client, thesis_id, payload, csrf)
    path = f"{API}/{thesis_id}"
    with sqlite3.connect(store.database) as db:
        db.execute("""CREATE TRIGGER test_approval_failure BEFORE INSERT ON thesis_approvals
                      BEGIN SELECT RAISE(ABORT, 'synthetic write failure'); END""")
    assert approval_request(client, view, csrf=csrf, origin=ORIGIN).status_code == 503
    assert client.get(path).status_code == 404
    with sqlite3.connect(store.database) as db:
        assert db.execute("SELECT COUNT(*) FROM thesis_evidence").fetchone() == (0,)
        assert db.execute("SELECT receipt_hash FROM thesis_reviews").fetchone() == (None,)
        db.execute("DROP TRIGGER test_approval_failure")
    assert approval_request(client, view, csrf=csrf, origin=ORIGIN).json()["status"] == "applied"
    clock[0] += 901
    _, restarted, new_bearer = create_fixture(store.database, ORIGIN, clock=lambda: clock[0])
    with TestClient(restarted, base_url=ORIGIN) as fresh:
        open_session(fresh, new_bearer("writer"))
        detail = fresh.get(path, headers=auth(new_bearer("holder"))).json()
        assert detail["thesis"] == payload["changes"]["thesis"]["record"]
    with sqlite3.connect(store.database) as db:
        assert db.execute("SELECT COUNT(*) FROM thesis_reviews").fetchone() == (0,)
        assert db.execute("SELECT version, content_hash FROM thesis_approvals").fetchall() == [(1, view["content_hash"])]


def test_missing_evidence_is_historical_and_original_cannot_be_replaced(fixture):
    client, _, bearer, _, _ = fixture
    csrf = open_session(client, bearer("writer"))
    (thesis_id, first), (_, second) = orders_proposals()
    path = f"{API}/{thesis_id}"
    save(client, thesis_id, first, csrf, ORIGIN)
    with_evidence = deepcopy(second)
    source = with_evidence["changes"]["thesis"]["sources"][0]
    second["changes"]["thesis"]["sources"] = []
    save(client, thesis_id, second, csrf, ORIGIN)
    assert check_sources(client.get(path).json()) == ([], ["synthetic:backlog@correction-1"])
    with_evidence["base_version"] = 2
    with_evidence["changes"]["thesis"]["record"]["version"] = 3
    source["available_at"] = "2026-01-06T00:00:01Z"
    assert preview_request(client, thesis_id, with_evidence, csrf=csrf, origin=ORIGIN).status_code == 400
    source["available_at"] = "2026-01-06T00:00:00Z"
    save(client, thesis_id, with_evidence, csrf, ORIGIN)
    assert check_sources(client.get(path).json()) == (["synthetic:backlog@correction-1"], [])
    assert check_sources(client.get(path, params={"version": 2}).json()) == ([], ["synthetic:backlog@correction-1"])
    with_evidence["base_version"] = 3
    with_evidence["changes"]["thesis"]["record"]["version"] = 4
    source["text"] = "Replacement for immutable correction"
    rejected = preview_request(client, thesis_id, with_evidence, csrf=csrf, origin=ORIGIN)
    assert rejected.status_code == 409
    assert rejected.json()["error"] == "immutable_evidence"


def test_product_http_requires_explicit_research_write_scope(tmp_path, signing_key):
    from protocol.v1.runtime.research_thesis_store import ResearchThesisStore
    from protocol.v1.security.oauth_resource import (
        JWTTokenVerifier, OAuthResourceConfig, THESIS_ACCOUNT_WRITE_PERMISSION,
        THESIS_READ_PERMISSION, THESIS_WRITE_PERMISSION, THESIS_WRITE_SCOPE,
    )
    from protocol.v1.tests.test_mcp_http import ISSUER, RESOURCE, _gateway, _jwks, _jwt
    from protocol.v1.transport.mcp_http import create_http_app

    config = OAuthResourceConfig(issuer_url=ISSUER, resource_url=RESOURCE, grants=[{
        "subject": "fixture-reader", "client_id": "gemini-fixture",
        "permissions": [THESIS_READ_PERMISSION, THESIS_WRITE_PERMISSION, THESIS_ACCOUNT_WRITE_PERMISSION],
        "research_thesis_scope_id": "synthetic:research", "research_thesis_account_ids": [HOLDER],
    }])
    verifier = JWTTokenVerifier(config, _jwks(signing_key))
    store = ResearchThesisStore(tmp_path / "private-research.sqlite")
    store.initialize()
    origin = "https://mcp.example.test"
    readonly = _jwt(signing_key)
    writer = _jwt(signing_key, scope=f"{READ_SCOPE} {THESIS_WRITE_SCOPE}")
    with TestClient(create_http_app(_gateway(), verifier), base_url=origin) as client:
        assert client.get(API, headers=auth(readonly)).status_code == 404
    with TestClient(create_http_app(_gateway(), verifier, research_theses=store), base_url=origin) as client:
        assert client.get(API).status_code == 401
        assert client.get(API, headers=auth(readonly)).json()["items"] == []
        assert client.post(API + "/session", headers=auth(readonly)).status_code == 403
        csrf = open_session(client, writer)
        thesis_id, payload = initial()
        save(client, thesis_id, payload, csrf, origin)
        assert client.get(f"{API}/{thesis_id}", headers=auth(readonly)).status_code == 200


def test_comparison_approval_restores_both_audits_and_rejects_unbound_claims(fixture):
    client, app, bearer, _, _ = fixture
    csrf = open_session(client, bearer("writer"))
    (thesis_id, first), (_, second) = orders_proposals()
    path = f"{API}/{thesis_id}"

    def attach(payload, request_id, count, *, origin, previous=None):
        draft = payload["changes"]["thesis"]
        thesis = draft["record"]
        pin = thesis["evidence_refs"][0]
        audit = {"metric": "backlog", "unit": "units", "period": "2026-Q1",
                 "value": count, "basis": "reported", "ref": pin}
        comparison = {
            "schema_version": 1, "origin": origin, "request_id": request_id,
            "input_sha256": "b" * 64, "coverage": [],
            "base_version": payload["base_version"], "as_of": thesis["as_of"],
            "status": "compared" if previous else "first_research",
            "observations": [{**pin, "disposition": "correction" if previous else "new"}],
            "baseline_missing": [], "sources": [{**pin, "published_at": draft["sources"][0]["available_at"]}],
            "conditions": [{"condition_id": thesis["condition_ids"][0], "status": "weakened" if previous else "new",
                            "refs": [pin], "counterevidence_refs": [], "next_check": "Check the next official release."}],
            "measurements": {"previous": [previous] if previous else [], "current": [audit],
                             "changes": [{**{key: audit[key] for key in ("metric", "unit", "period")},
                                          "value": "-18", "basis": "current_minus_previous",
                                          "previous": previous, "current": audit}] if previous else []},
        }
        draft["comparison"] = comparison
        return comparison

    initial = attach(first, "synthetic:analyst-run", "120", origin="analyst_local")
    save(client, thesis_id, first, csrf, ORIGIN)
    updated = attach(second, "synthetic:chat-source", "102", origin="chat_comparison",
                     previous=initial["measurements"]["current"][0])
    for field, value in (("unapproved_account_id", HOLDER), ("base_version", 0), ("origin", "unknown")):
        invalid = deepcopy(second)
        invalid["changes"]["thesis"]["comparison"][field] = value
        assert preview_request(client, thesis_id, invalid, csrf=csrf, origin=ORIGIN).status_code == 400
    for path_to_mutate, key, value in (
        (("measurements", "changes", 0), "value", "-19"),
        (("measurements", "previous", 0), "value", "130"),
        (("sources", 0), "published_at", "2099-01-01T00:00:00Z"),
        (("conditions", 0, "refs", 0), "source_version", "unbound"),
    ):
        invalid = deepcopy(second)
        row = invalid["changes"]["thesis"]["comparison"]
        for part in path_to_mutate:
            row = row[part]
        row[key] = value
        assert preview_request(client, thesis_id, invalid, csrf=csrf, origin=ORIGIN).status_code == 400

    reviewed = preview(client, thesis_id, second, csrf)
    assert reviewed["changes"]["thesis"]["before"]["comparison"] == initial
    assert reviewed["changes"]["thesis"]["after"]["comparison"] == updated
    assert client.get(path).json()["comparison"] == initial
    assert approval_request(client, reviewed, csrf=csrf, origin=ORIGIN, content_hash="0" * 64).status_code == 409
    assert approval_request(client, reviewed, csrf=csrf, origin=ORIGIN).json()["status"] == "applied"
    with TestClient(app, base_url=ORIGIN) as fresh:
        headers = auth(bearer("requester"))
        assert fresh.get(path, params={"version": 1}, headers=headers).json()["comparison"] == initial
        assert fresh.get(path, headers=headers).json()["comparison"] == updated
        assert "account_context" not in fresh.get(path, headers=headers).json()
