"""Verify a published edition can be opened on one client and resumed on another."""
from copy import deepcopy
from hashlib import sha256
import json
import subprocess
import sys

from starlette.testclient import TestClient

from protocol.v1.security.oauth_resource import JWTTokenVerifier, OAuthResourceConfig
from protocol.v1.tests.test_market_edition_ingest import edition, encode, grant, store  # noqa: F401
from protocol.v1.tests.test_mcp_http import (
    HEADERS, ROOT, _config, _gateway, _jwks, _jwt, _post, signing_key,  # noqa: F401
)
from protocol.v1.tests.test_mcp_stdio import _request
from protocol.v1.transport.mcp_http import create_http_app


EDITION_READS = {"get_market_edition", "get_market_candidate_evidence"}


def _publish(store, payload):
    raw = encode(payload)
    status, receipt = store.accept(payload["edition_id"], sha256(raw).hexdigest(), raw, grant)
    assert status == 201
    return receipt


def _stdio_calls(entrypoint, args, calls):
    requests = [_request("tools/list", request_id=0)]
    requests.extend(_request("tools/call", {"name": name, "arguments": arguments}, request_id=i)
                    for i, (name, arguments) in enumerate(calls, 1))
    process = subprocess.run(
        [sys.executable, str(entrypoint), *args], cwd=ROOT, capture_output=True,
        input="".join(json.dumps(req) + "\n" for req in requests),
        encoding="utf-8", check=True, timeout=30,
    )
    responses = [json.loads(line) for line in process.stdout.splitlines()]
    assert [r["id"] for r in responses] == [r["id"] for r in requests]
    listing, *answers = responses
    assert EDITION_READS <= {tool["name"] for tool in listing["result"]["tools"]}
    assert all(r["result"]["isError"] is False for r in answers)
    return [r["result"]["structuredContent"] for r in answers]


def test_same_edition_across_tunnel_ssh_child_and_authenticated_http(tmp_path, store, edition, signing_key):
    second = deepcopy(edition["report"]["candidates"][0])
    second.update(candidate_id="KRX:000002", name="Second", reason="Original second candidate")
    edition["report"]["candidates"].append(second)
    edition["snapshot"]["screened_count"] = 2
    original = _publish(store, edition)
    manifest = ROOT / "protocol/v1/fixtures/full-reference.instance.json"
    common = ["--runtime-root", str(ROOT), "--manifest", str(manifest),
              "--market-edition-database", str(store.database)]
    tunnel = ROOT / "protocol/v1/transport/mcp_stdio.py"
    ssh_child = ROOT / "protocol/v1/deployment/tunnel_stdio_launcher.py"
    stdio_clients = []
    for client, entrypoint in (("chatgpt", tunnel), ("codex", ssh_child)):
        policy = tmp_path / f"{client}-grant.json"
        policy.write_text(json.dumps({
            "instance_id": json.loads(manifest.read_text())["instance_id"],
            "scope_id": grant()["scope_id"], "permissions": ["market_edition.read"],
        }))
        stdio_clients.append((entrypoint, [*common, "--market-edition-read-grant", str(policy)]))

    config_data = _config().model_dump(mode="json")
    http_grant = config_data["grants"][0]
    http_grant["permissions"].append("market_edition.read")
    http_grant["market_edition_scope_id"] = grant()["scope_id"]
    verifier = JWTTokenVerifier(OAuthResourceConfig.model_validate(config_data), _jwks(signing_key))
    app = create_http_app(_gateway(), verifier, market_edition_database=store.database)
    headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key)}
    stream = {key: edition[key] for key in ("market", "trade_date", "kind")}

    with TestClient(app, base_url="https://mcp.example.test") as http:
        listing = _post(http, "tools/list", headers=headers)
        listing.raise_for_status()
        assert EDITION_READS <= {tool["name"] for tool in listing.json()["result"]["tools"]}

        def all_clients(calls):
            results = [_stdio_calls(entry, args, calls) for entry, args in stdio_clients]
            http_results = []
            for name, arguments in calls:
                response = _post(http, "tools/call", {"name": name, "arguments": arguments}, headers=headers)
                response.raise_for_status()
                result = response.json()["result"]
                assert result["isError"] is False
                http_results.append(result["structuredContent"])
            assert results[0] == results[1] == http_results
            return http_results

        summary, = all_clients([("get_market_edition", stream)])
        assert summary["edition_id"] == original["edition_id"]
        assert summary["candidates"][1]["candidate_id"] == second["candidate_id"]
        selected = {"edition_id": summary["edition_id"], "candidate_id": summary["candidates"][1]["candidate_id"]}

        revision = deepcopy(edition)
        revision.update(edition_id="10000000-0000-4000-8000-000000000002", parent_edition_id=summary["edition_id"])
        revision["snapshot"]["snapshot_id"] = "20000000-0000-4000-8000-000000000002"
        revision["snapshot"]["sources"][0]["excerpt"] = "Revised source text"
        revision["report"]["candidates"].reverse()
        correction = _publish(store, revision)

        latest, evidence, missing = all_clients([
            ("get_market_edition", stream),
            ("get_market_candidate_evidence", selected),
            ("get_market_edition", {**stream, "trade_date": "2026-11-23"}),
        ])
        assert latest["edition_id"] == correction["edition_id"] and latest["revision"] == 2
        assert latest["candidates"][0]["candidate_id"] == second["candidate_id"]
        assert evidence["edition_id"] == original["edition_id"] and evidence["reason"] == second["reason"]
        assert evidence["evidence"][0]["sources"] == edition["snapshot"]["sources"]
        assert missing == {"status": "not_published", **stream, "trade_date": "2026-11-23"}

        reopened, = all_clients([("get_market_edition", {"edition_id": original["edition_id"]})])
        assert reopened == summary
