"""Gemini MCP HTTP reads against an isolated synthetic market edition store."""

from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
import sqlite3
import subprocess
import sys

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from protocol.v1.runtime.market_edition_reader import EDITION_TOOLS
from protocol.v1.security.oauth_resource import JWTTokenVerifier, OAuthResourceConfig, READ_SCOPE, ReadGrant
from protocol.v1.tests.test_gemini_trial import trial
from protocol.v1.tests.test_market_edition_ingest import edition, encode, store
from protocol.v1.tests.test_mcp_http import HEADERS, ROOT, _config, _gateway, _jwks, _jwt, _post, _rpc, signing_key
from protocol.v1.transport.mcp_http import create_http_app


SUMMARY = "get_market_edition"
EVIDENCE = "get_market_candidate_evidence"
PERMISSION = "market_edition.read"
SCOPE = "synthetic:research"
OTHER_SCOPE = "synthetic:other"
STREAM = {"market": "KR", "kind": "preopen", "trade_date": "2026-11-20"}


def _grant(scope):
    return {"permissions": ["portfolio.read", PERMISSION], "market_edition_scope_id": scope}


def _verifier(key):
    config = _config().model_dump(mode="json")
    config["grants"][0].update(_grant(SCOPE))
    config["grants"].append({"subject": "fixture-reader", "client_id": "second-gemini-client",
                             **_grant(OTHER_SCOPE)})
    return JWTTokenVerifier(OAuthResourceConfig.model_validate(config), _jwks(key))


def _headers(key, **claims):
    return {**HEADERS, "Authorization": "Bearer " + _jwt(key, **claims)}


def _result(response):
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["result"]


def _tools(client, headers):
    return {tool["name"]: tool for tool in _result(_post(client, "tools/list", headers=headers))["tools"]}


def _call(client, headers, name, arguments):
    return _result(_post(client, "tools/call", {"name": name, "arguments": arguments}, headers=headers))


def _data(client, headers, name, arguments):
    result = _call(client, headers, name, arguments)
    assert not result.get("isError")
    data = result["structuredContent"]
    assert json.loads(result["content"][0]["text"]) == data
    return data


def _publish(store, edition, scope=SCOPE):
    raw = encode(edition)
    status, receipt = store.accept(edition["edition_id"], sha256(raw).hexdigest(), raw,
                                   lambda: {"scope_id": scope, "publisher_id": "synthetic-publisher"})
    assert status == 201
    return receipt


@pytest.mark.parametrize("scope", [None, "", " ", "*", "one,two", "one\n", "a" * 129, [SCOPE], {"id": SCOPE}])
def test_market_edition_grant_rejects_missing_or_ambiguous_scope(scope):
    with pytest.raises(ValidationError):
        ReadGrant.model_validate({"subject": "fixture", "client_id": "gemini", **_grant(scope)})


def test_scope_without_permission_is_rejected_and_legacy_grant_loads():
    legacy = {"subject": "fixture", "client_id": "gemini", "permissions": ["market.read"]}
    assert ReadGrant.model_validate(legacy).market_edition_scope_id is None
    with pytest.raises(ValidationError):
        ReadGrant.model_validate({**legacy, "market_edition_scope_id": SCOPE})


def test_http_checks_subject_client_and_scope_for_listing_and_calls(signing_key, store, edition):
    pinned = _publish(store, edition)["edition_id"]
    other = {**edition, "edition_id": pinned[:-1] + "3", "trade_date": "2026-11-23"}
    other_id = _publish(store, other, OTHER_SCOPE)["edition_id"]
    other_stream = {**STREAM, "trade_date": other["trade_date"]}
    candidate_id = edition["report"]["candidates"][0]["candidate_id"]
    evidence_args = {"edition_id": pinned, "candidate_id": candidate_id}
    headers = _headers(signing_key)
    second_client = _headers(signing_key, client_id="second-gemini-client")
    legacy = _headers(signing_key, sub="fixture-other", scope=f"{READ_SCOPE} {PERMISSION}",
                      permissions=[PERMISSION], market_edition_scope_id=SCOPE)
    app = create_http_app(_gateway(), _verifier(signing_key), market_edition_database=store.database)
    with TestClient(app, base_url="https://mcp.example.test") as client:
        tools = _tools(client, headers)
        assert EDITION_TOOLS <= tools.keys()
        for name in EDITION_TOOLS:
            tool = tools[name]
            assert tool["annotations"]["readOnlyHint"] is True
            assert tool["inputSchema"]["additionalProperties"] is False
        assert EDITION_TOOLS <= _tools(client, second_client).keys()
        assert _data(client, second_client, SUMMARY, other_stream)["edition_id"] == other_id
        assert _data(client, headers, SUMMARY, other_stream) == {"status": "not_published", **other_stream}
        for identity, foreign_id in [(headers, other_id), (second_client, pinned)]:
            assert _data(client, identity, SUMMARY, {"edition_id": foreign_id}) == {"status": "not_found"}
            assert _data(client, identity, EVIDENCE, {**evidence_args, "edition_id": foreign_id}) == {"status": "not_found"}

        assert EDITION_TOOLS.isdisjoint(_tools(client, legacy))
        assert _data(client, legacy, "list_portfolios", {})["portfolio_ids"] == ["portfolio-beta"]
        for name, args in [(SUMMARY, STREAM), (EVIDENCE, evidence_args)]:
            assert _call(client, legacy, name, args)["isError"]
            for field in ["scope_id", "market_edition_scope_id"]:
                denied = _call(client, headers, name, {**args, field: OTHER_SCOPE})
                assert denied["isError"] and "structuredContent" not in denied
            assert _post(client, "tools/call", {"name": name, "arguments": args}, headers=HEADERS).status_code == 401
        unknown_client = _headers(signing_key, client_id="ungranted-client")
        assert _post(client, "tools/list", headers=unknown_client).status_code == 401
        details = {**evidence_args, "edition_id": other_id}
        forged = _rpc("tools/call", {"name": EVIDENCE, "arguments": details})
        forged["params"]["_meta"].update(client_id="second-gemini-client", market_edition_scope_id=OTHER_SCOPE)
        forged_result = client.post("/mcp", json=forged,
                                    headers={**headers, "Mcp-Method": "tools/call", "Mcp-Name": EVIDENCE})
        assert _result(forged_result)["structuredContent"] == {"status": "not_found"}


def test_http_keeps_v1_second_candidate_evidence_and_pages_after_v2_publish(signing_key, store, edition):
    original = edition["report"]["candidates"][0]
    sources = edition["snapshot"]["sources"]
    sources.append({**sources[0], "source_id": "s2", "excerpt": "v1 두 번째 후보의 출처"})
    second = {**original, "candidate_id": "KRX:000002", "name": "합성 후보 B", "reason": "v1 이유",
              "evidence": [{"type": "fact", "text": "v1 근거", "source_ids": ["s2"]},
                           {"type": "fact", "text": "v1 추가 근거", "source_ids": ["s1"]}]}
    edition["report"]["candidates"].append(second)
    v1 = _publish(store, edition)["edition_id"]
    app = create_http_app(_gateway(), _verifier(signing_key), market_edition_database=store.database)
    with TestClient(app, base_url="https://mcp.example.test") as client:
        headers = _headers(signing_key)
        full = _data(client, headers, SUMMARY, STREAM)
        page1 = _data(client, headers, SUMMARY, {**STREAM, "limit": 1})
        assert full["edition_id"] == page1["edition_id"] == v1
        displayed_id = full["candidates"][1]["candidate_id"]
        selected = {"edition_id": full["edition_id"], "candidate_id": displayed_id, "limit": 1}
        evidence1 = _data(client, headers, EVIDENCE, selected)
        assert evidence1["evidence"][0]["sources"] == [sources[1]]
        assert evidence1["next_offset"] == 1
        missing = {**STREAM, "trade_date": "2026-11-24"}
        assert _data(client, headers, SUMMARY, missing) == {"status": "not_published", **missing}
        assert _call(client, headers, SUMMARY, {**STREAM, "offset": 1})["isError"]

        corrected = deepcopy(edition)
        corrected.update(edition_id=v1[:-1] + "2", parent_edition_id=v1)
        corrected["snapshot"]["snapshot_id"] = edition["snapshot"]["snapshot_id"][:-1] + "2"
        corrected["snapshot"]["sources"][1]["excerpt"] = "v2 수정 출처"
        corrected["report"]["candidates"][1]["reason"] = "v2 수정 이유"
        receipt = _publish(store, corrected)
        assert receipt["revision"] == 2
        before_reads = store.database.read_bytes()

        latest = _data(client, headers, SUMMARY, STREAM)
        assert latest["edition_id"] == receipt["edition_id"] and latest["revision"] == 2
        latest_detail = _data(client, headers, EVIDENCE, {**selected, "edition_id": latest["edition_id"]})
        assert latest_detail["evidence"][0]["sources"][0]["excerpt"] == "v2 수정 출처"
        assert _data(client, headers, EVIDENCE, selected) == evidence1
        evidence2 = _data(client, headers, EVIDENCE, {**selected, "offset": evidence1["next_offset"]})
        assert evidence2["edition_id"] == v1 and evidence2["revision"] == 1
        assert evidence2["evidence"][0]["sources"] == [sources[0]] and evidence2["next_offset"] is None
        page2 = _data(client, headers, SUMMARY, {"edition_id": v1, "offset": page1["next_offset"]})
        assert page2["edition_id"] == v1 and page2["revision"] == 1
        assert page2["candidates"] == full["candidates"][1:] and page2["next_offset"] is None
        assert store.database.read_bytes() == before_reads


def test_http_hides_both_tools_without_db_configuration(signing_key):
    headers = _headers(signing_key)
    app = create_http_app(_gateway(), _verifier(signing_key))
    with TestClient(app, base_url="https://mcp.example.test") as client:
        assert EDITION_TOOLS.isdisjoint(_tools(client, headers))
        assert _call(client, headers, SUMMARY, STREAM)["isError"]
        assert _call(client, headers, EVIDENCE, {"edition_id": "fixture", "candidate_id": "fixture"})["isError"]
        assert _data(client, headers, "list_portfolios", {})["portfolio_ids"] == ["portfolio-alpha"]


@pytest.mark.parametrize("damage", [None, b"damaged synthetic database"])
def test_configured_db_failure_returns_unavailable_without_hiding_tools(signing_key, tmp_path, damage):
    database = tmp_path / "market editions.sqlite"
    if damage is not None:
        database.write_bytes(damage)
    headers = _headers(signing_key)
    app = create_http_app(_gateway(), _verifier(signing_key), market_edition_database=database)
    with TestClient(app, base_url="https://mcp.example.test") as client:
        assert EDITION_TOOLS <= _tools(client, headers).keys()
        for name, args in [(SUMMARY, STREAM), (EVIDENCE, {"edition_id": "fixture", "candidate_id": "fixture"})]:
            result = _call(client, headers, name, args)
            assert result["isError"] and result["structuredContent"] == {"status": "unavailable"}
    if damage is None:
        assert not database.exists()
    else:
        assert database.read_bytes() == damage


def test_temporary_db_lock_keeps_discovery_stable_and_recovers(signing_key, store, edition):
    edition_id = _publish(store, edition)["edition_id"]
    headers = _headers(signing_key)
    app = create_http_app(_gateway(), _verifier(signing_key), market_edition_database=store.database)
    with TestClient(app, base_url="https://mcp.example.test") as client:
        with closing(sqlite3.connect(store.database)) as writer:
            writer.execute("BEGIN EXCLUSIVE")
            assert EDITION_TOOLS <= _tools(client, headers).keys()
            result = _call(client, headers, SUMMARY, STREAM)
            assert result["isError"] and result["structuredContent"] == {"status": "unavailable"}
        assert _data(client, headers, SUMMARY, STREAM)["edition_id"] == edition_id


def test_cli_preflight_opens_only_explicit_existing_market_edition_db(signing_key, store, tmp_path):
    trial.synthetic_bundle(tmp_path)
    oauth = tmp_path / "oauth.json"
    jwks = tmp_path / "jwks.json"
    config = _verifier(signing_key).config.model_dump(mode="json")
    config["grants"] = config["grants"][:1]
    oauth.write_text(json.dumps(config), encoding="utf-8")
    jwks.write_text(json.dumps(_jwks(signing_key)), encoding="utf-8")
    cmd = [sys.executable, "-m", "protocol.v1.transport.mcp_http", "--check-config",
           "--oauth-config", str(oauth), "--public-jwks", str(jwks),
           "--manifest", str(ROOT / "protocol/v1/fixtures/full-reference.instance.json"),
           "--personal-data-root", str(tmp_path / "synthetic/personal")]
    for args in [[], ["--market-edition-database", str(store.database)]]:
        result = subprocess.run([*cmd, *args], cwd=ROOT, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    missing = tmp_path / "missing.sqlite"
    result = subprocess.run([*cmd, "--market-edition-database", str(missing)], cwd=ROOT, capture_output=True, text=True)
    assert result.returncode == 2
    assert result.stderr == "InvestKitchen HTTP MCP configuration error\n"
    assert not missing.exists()


def test_gemini_entrypoint_only_passes_db_path_when_enabled(tmp_path):
    python = tmp_path / "python"
    python.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n', encoding="utf-8")
    python.chmod(0o700)
    command = ["sh", str(ROOT / "deploy/gemini/runtime-entrypoint.sh")]
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin", "INVESTKITCHEN_PREFLIGHT_ONLY": "1"}
    baseline = subprocess.run(command, env=env, capture_output=True, text=True, check=True).stdout.splitlines()
    assert "--market-edition-database" not in baseline
    enabled = subprocess.run(command, env={**env, "INVESTKITCHEN_MARKET_EDITION_READ": "enabled"},
                             capture_output=True, text=True, check=True).stdout.splitlines()
    assert enabled == [*baseline[:-1], "--market-edition-database",
                       "/var/lib/investkitchen/market-edition/editions.sqlite", "--check-config"]
