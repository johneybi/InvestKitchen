"""Restore approved editions through authenticated MCP in a fresh client."""

import json
import sys

import pytest
from starlette.testclient import TestClient

from protocol.v1.runtime.research_thesis_store import ResearchThesisStore
from protocol.v1.security.oauth_resource import JWTTokenVerifier, OAuthResourceConfig, THESIS_READ_PERMISSION
from protocol.v1.tests.test_mcp_http import (
    HEADERS, ISSUER, RESOURCE, ROOT, _gateway, _jwks, _jwt, _post, signing_key,
)
from protocol.v1.tools.serve_research_thesis_fixture import (
    HOLDER, OTHER_SCOPE, SCOPE, create_fixture, open_session, orders_proposals, save,
)
from protocol.v1.transport.mcp_http import create_http_app, main


@pytest.fixture
def database(tmp_path):
    origin = "http://127.0.0.1:8091"
    path = tmp_path / "synthetic.sqlite"
    store, app, token = create_fixture(path, origin)
    with TestClient(app, base_url=origin) as client:
        csrf = open_session(client, token("writer"))
        for thesis_id, payload in orders_proposals():
            save(client, thesis_id, payload, csrf, origin)
    return store.database


def config():
    return OAuthResourceConfig(issuer_url=ISSUER, resource_url=RESOURCE, grants=[
        {"subject": subject, "client_id": "gemini-fixture", "permissions": [THESIS_READ_PERMISSION],
         "research_thesis_scope_id": scope, "research_thesis_account_ids": [HOLDER]}
        for subject, scope in (("fixture-reader", SCOPE), ("fixture-other", OTHER_SCOPE))
    ])


def call(client, headers, name, **args):
    return _post(client, "tools/call", {"name": name, "arguments": args}, headers=headers).json()["result"]


@pytest.mark.parametrize("only", [True, False])
def test_restore_across_clients(signing_key, database, only):
    verifier = JWTTokenVerifier(config(), _jwks(signing_key))
    headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key)}
    other = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, sub="fixture-other")}
    app = create_http_app(None if only else _gateway(), verifier, research_theses=ResearchThesisStore(database, read_only=only))
    with TestClient(app, base_url=RESOURCE.removesuffix("/mcp")) as client:
        assert _post(client, "tools/list", headers=HEADERS).status_code == 401
        if only:
            assert client.post("/api/v1/research-theses/session", headers=headers).status_code == 404
        tools = _post(client, "tools/list", headers=headers).json()["result"]["tools"]
        assert {t["name"] for t in tools} == {"list_research_theses", "get_research_thesis"}
        assert all(t["annotations"]["readOnlyHint"] for t in tools)
        rows = call(client, headers, "list_research_theses", subject_id="synthetic:company-a")["structuredContent"]
        thesis_id = rows["items"][0]["thesis_id"]
        assert rows["items"][0]["version"] == 2
        for version, args, source in [(1, {"version": 1}, "original"), (2, {}, "correction-1"),
                                      (1, {"as_of": "2026-01-05T00:00:00Z"}, "original")]:
            result = call(client, headers, "get_research_thesis", thesis_id=thesis_id, **args)["structuredContent"]
            assert result["thesis"]["version"] == version
            assert result["thesis"]["evidence_refs"][0]["source_version"] == source
            assert "account_context" not in result
        for args in [{"version": 0}, {"scope": OTHER_SCOPE}, {"as_of": "invalid"}]:
            assert call(client, headers, "get_research_thesis", thesis_id=thesis_id, **args)["isError"]
        missing = {"status": "not_found"}
        assert call(client, other, "list_research_theses")["structuredContent"]["items"] == []
        assert call(client, other, "get_research_thesis", thesis_id=thesis_id)["structuredContent"] == missing
        assert call(client, headers, "get_research_thesis", thesis_id=thesis_id,
                    account_id="synthetic:requester")["structuredContent"] == missing


def test_missing_permission_hides_tools_and_rejects_direct_calls(database, signing_key):
    resource = config().model_dump()
    resource["grants"] = [{"subject": "fixture-reader", "client_id": "gemini-fixture",
                           "permissions": ["system.capabilities.read"]}]
    verifier = JWTTokenVerifier(OAuthResourceConfig.model_validate(resource), _jwks(signing_key))
    app = create_http_app(_gateway(), verifier, research_theses=ResearchThesisStore(database))
    headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key)}
    with TestClient(app, base_url=RESOURCE.removesuffix("/mcp")) as client:
        tools = _post(client, "tools/list", headers=headers).json()["result"]["tools"]
        assert {tool["name"] for tool in tools} == {"get_capabilities", "get_workflow_protocol"}
        assert call(client, headers, "list_research_theses")["isError"]
        assert call(client, headers, "get_research_thesis", thesis_id="synthetic:orders-thesis")["isError"]


def test_research_only_preflight(tmp_path, database, signing_key, monkeypatch):
    grants = tmp_path / "grants.json"
    keys = tmp_path / "keys.json"
    grants.write_text(config().model_dump_json(), encoding="utf-8")
    keys.write_text(json.dumps(_jwks(signing_key)), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [
        "mcp_http", "--research-only", "--check-config", "--oauth-config", str(grants),
        "--public-jwks", str(keys), "--research-thesis-database", str(database),
        "--manifest", str(ROOT / "protocol/v1/fixtures/full-reference.instance.json"),
        "--personal-data-root", str(tmp_path / "unused"),
    ])
    assert main() == 0
    data = json.loads(grants.read_text(encoding="utf-8"))
    data["grants"][0]["permissions"].append("research_thesis.write")
    grants.write_text(json.dumps(data), encoding="utf-8")
    assert main() == 2
