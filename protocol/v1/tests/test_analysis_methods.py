"""Exercise the real consent route with isolated OAuth credentials and research data."""
import time

import pytest

from starlette.testclient import TestClient

from protocol.v1.security.oauth_resource import READ_SCOPE, THESIS_WRITE_SCOPE
from protocol.v1.tools.analysis_method_fixture import METHOD_ID, method_lookup, proposal
from protocol.v1.tools.serve_research_thesis_fixture import approval_request, auth, create_fixture
from protocol.v1.transport.analysis_method_http import API

ORIGIN = "http://127.0.0.1:8091"
PATH = f"{API}/{METHOD_ID}"


def start(client, token):
    response = client.post(API + "/session", headers=auth(token))
    response.raise_for_status()
    return response.json()["csrf"]


def preview(client, csrf, update):
    return client.post(PATH + "/previews", json=update, headers={"Origin": ORIGIN, "X-CSRF-Token": csrf})


def approve(client, csrf, review):
    return approval_request(client, review, csrf=csrf, origin=ORIGIN)


def change(action, base, **fields):
    return {"request_id": f"synthetic:{action}-{base}", "base_version": base,
            "action": action, "reason": "Synthetic review decision.", **fields}


def test_candidate_approval_version_history_and_conflicts(tmp_path):
    clock = [time.time()]
    _, app, bearer = create_fixture(tmp_path / "research.sqlite", ORIGIN, clock=lambda: clock[0], method_lookup=method_lookup())
    with TestClient(app, base_url=ORIGIN) as client:
        writer, reader = bearer("writer"), auth(bearer("holder"))
        csrf = start(client, writer)
        duplicate_source = proposal()
        duplicate_source["definition"]["cases"][1]["claim_id"] = "claim:pasted:citation"
        response = preview(client, csrf, duplicate_source)
        assert response.status_code == 400 and response.json()["error"] == "independent_sessions_required"
        duplicate_event = proposal()
        duplicate_event["definition"]["cases"][1]["case_event_id"] = duplicate_event["definition"]["cases"][0]["case_event_id"]
        assert preview(client, csrf, duplicate_event).status_code == 400
        duplicate_session = proposal()
        duplicate_session["definition"]["cases"][1]["session_id"] = duplicate_session["definition"]["cases"][0]["session_id"]
        assert preview(client, csrf, duplicate_session).status_code == 400
        no_counterexample = proposal()
        no_counterexample["definition"]["cases"][2]["kind"] = "support"
        no_counterexample["definition"]["mentor_roles"]["mentor-c"] = ["industry"]
        assert preview(client, csrf, no_counterexample).json()["error"] == "separate_counterexample_required"

        request = proposal()
        pending = preview(client, csrf, request).json()
        assert client.get(PATH, headers=reader).status_code == 404
        no_consent = approval_request(client, pending, csrf=csrf, origin=ORIGIN, action="save")
        assert no_consent.status_code == 400
        assert approve(client, csrf, pending).json()["status"] == "applied"
        assert approve(client, csrf, pending).json()["status"] == "already_applied"
        candidate = client.get(PATH, headers=reader).json()
        assert candidate["version"] == 1 and candidate["change"]["status"] == "candidate"
        assert candidate["change"]["independent_pair"] == ["claim:pasted:a", "claim:pasted:b"]
        assert candidate["change"]["evidence"][0]["history"]["source"]["version_id"] == "source:pasted:a"
        request["reason"] = "Different decision with the same idempotency key"
        assert preview(client, csrf, request).status_code == 409

        amended = proposal()["definition"]
        amended["title"] = "Edited coverage method"
        stale = preview(client, csrf, change("hold", 1)).json()
        edit = preview(client, csrf, change("edit", 1, definition=amended)).json()
        clock[0] += 1
        assert approve(client, csrf, edit).json()["version"] == 2
        assert approve(client, csrf, stale).status_code == 409
        clock[0] += 1
        assert approve(client, csrf, preview(client, csrf, change("hold", 2)).json()).json()["version"] == 3

        narrowed = {**amended["scope"], "sectors": ["power"]}
        for decision in (change("limit", 3, scope=narrowed), change("approve_conditional", 4)):
            clock[0] += 1
            saved = approve(client, csrf, preview(client, csrf, decision).json()).json()
            assert saved["version"] == decision["base_version"] + 1
        conditional = client.get(PATH, headers=reader).json()
        assert conditional["version"] == 5 and conditional["change"]["status"] == "conditional"
        assert conditional["change"]["definition"]["scope"]["sectors"] == ["power"]
        assert client.get(PATH, headers=reader, params={"version": 1}).json() == candidate
        assert client.get(PATH, headers=reader, params={"as_of": candidate["saved_at"]}).json()["version"] == 1

        reports = [{"application_id": f"synthetic:{i}", "reason": "Official registry confirmed the case."} for i in range(2)]
        assert preview(client, csrf, change("review", 5, false_positives=reports[:1])).status_code == 400
        review = preview(client, csrf, change("review", 5, false_positives=reports)).json()
        assert approve(client, csrf, review).json()["version"] == 6
        restored = client.get(PATH, headers=reader).json()
        assert restored["change"]["status"] == "review" and restored["change"]["false_positives"] == reports

        client.cookies.clear()
        assert client.get(PATH).status_code == 401
        assert client.get(PATH, headers=auth(bearer("unentitled"))).status_code == 403
        assert client.get(PATH, headers=auth(bearer("other"))).status_code == 404
        assert client.get(API, headers=auth(bearer("other"))).json()["items"] == []
        assert client.post(API + "/session", headers=reader).status_code == 403
        assert client.post(API + "/session", headers=auth(bearer("writer", scope=f"{READ_SCOPE} {THESIS_WRITE_SCOPE}"))).status_code == 403


def test_expiry_and_session_binding(tmp_path):
    clock = [time.time()]
    _, app, bearer = create_fixture(tmp_path / "research.sqlite", ORIGIN, clock=lambda: clock[0], method_lookup=method_lookup())
    with TestClient(app, base_url=ORIGIN) as client, TestClient(app, base_url=ORIGIN) as stranger:
        csrf = start(client, bearer("writer"))
        pending = preview(client, csrf, proposal()).json()
        other_csrf = start(stranger, bearer("writer"))
        assert approve(stranger, other_csrf, pending).status_code == 404
        assert approval_request(client, pending, csrf=csrf, origin=ORIGIN, content_hash="0" * 64).status_code == 409
        assert approval_request(client, pending, csrf=csrf, origin="http://other.test").status_code == 403
        assert approve(client, "untrusted", pending).status_code == 403
        clock[0] += 301
        assert approve(client, csrf, pending).status_code == 410
        assert client.get(PATH, headers=auth(bearer("writer"))).status_code == 404



def test_same_subject_requires_proven_separate_cycles(tmp_path):
    from protocol.v1.runtime.analysis_methods import history_lookup
    from protocol.v1.tools.analysis_method_fixture import SyntheticMentorExcerpts

    excerpts = SyntheticMentorExcerpts()
    excerpts.add("new-b", "a", "mentor-b", "Later separate project.", at="2026-02-03T00:00:00+00:00")
    _, app, bearer = create_fixture(tmp_path / "research.sqlite", ORIGIN, method_lookup=history_lookup(excerpts))
    with TestClient(app, base_url=ORIGIN) as client:
        csrf = start(client, bearer("writer"))
        update = proposal()
        first, second, _ = update["definition"]["cases"]
        second.update(claim_id="claim:pasted:new-b", subject_ref=first["subject_ref"])
        assert preview(client, csrf, update).json()["error"] == "independent_sessions_required"
        first["cycle"] = {"start": "2026-02-01T00:00:00Z", "end": "2026-02-02T23:59:59Z"}
        second["cycle"] = {"start": "2026-02-03T00:00:00Z", "end": "2026-02-03T23:59:59Z"}
        assert preview(client, csrf, update).status_code == 201
        second["cycle"]["end"] = "2026-02-02T23:59:59Z"
        assert preview(client, csrf, update).json()["error"] == "unverified_cycle"


def test_remote_routes_reuse_approved_t25_journal(tmp_path):
    pytest.importorskip("fcntl")
    from cryptography.hazmat.primitives.asymmetric import rsa
    from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
    from protocol.v1.runtime.research_thesis_store import ResearchThesisStore
    from protocol.v1.security.oauth_resource import METHOD_WRITE_SCOPE, JWTTokenVerifier, OAuthResourceConfig
    from protocol.v1.tests.test_mentor_history import _write
    from protocol.v1.tests.test_mcp_http import ISSUER, RESOURCE, _gateway, _jwks, _jwt
    from protocol.v1.transport.mcp_http import create_http_app

    database = ResearchThesisStore(tmp_path / "research.sqlite")
    database.initialize()
    knowledge = NativeKnowledgeStore(tmp_path / "knowledge")
    update = proposal()
    for index, case in enumerate(update["definition"]["cases"]):
        case["claim_id"] = _write(knowledge, case["subject_ref"], f"Synthetic disclosure {index}",
                                  speaker=f"mentor-{'abc'[index]}", meta={"source_role": "original"})
    gateway = _gateway()
    gateway.native_knowledge = NativeKnowledgeStore(knowledge.root, read_only=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    config = OAuthResourceConfig(issuer_url=ISSUER, resource_url=RESOURCE, grants=[{
        "subject": "fixture-reader", "client_id": "gemini-fixture", "research_thesis_scope_id": "synthetic:scope",
        "permissions": ["analysis_method.read", "analysis_method.write", "research_thesis.read",
                        "knowledge.read", "mentor_history.read"],
    }])
    app = create_http_app(gateway, JWTTokenVerifier(config, _jwks(key)), research_theses=database)
    origin = "https://mcp.example.test"
    with TestClient(app, base_url=origin) as client:
        token = _jwt(key, scope=f"{READ_SCOPE} {METHOD_WRITE_SCOPE}")
        csrf = start(client, token)
        response = client.post(PATH + "/previews", json=update, headers={"Origin": origin, "X-CSRF-Token": csrf})
        assert response.status_code == 201, response.text
        pending = response.json()
        assert approval_request(client, pending, csrf=csrf, origin=origin).status_code == 200
        restored = client.get(PATH, headers=auth(token)).json()
        assert restored["change"]["evidence"][0]["history"]["origin"]["locator"].startswith("lines 2-2")
        assert restored["change"]["independent_pair"] == [case["claim_id"] for case in update["definition"]["cases"][:2]]
