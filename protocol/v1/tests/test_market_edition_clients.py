"""Verify a published edition can be opened on one client and resumed on another."""
from copy import deepcopy
from hashlib import sha256
import json
import subprocess
import sys

import pytest
from starlette.testclient import TestClient

from protocol.v1.security.oauth_resource import JWTTokenVerifier, OAuthResourceConfig, load_market_edition_intraday_grants
from protocol.v1.tests.test_market_edition_ingest import edition, encode, grant, store  # noqa: F401
from protocol.v1.tests.test_market_edition_reader import database, examples, stage  # noqa: F401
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


def test_intraday_is_separately_granted_and_all_clients_keep_baseline_and_revision(tmp_path, database, examples, signing_key):
    db, _ = database
    db_path = tmp_path / "market editions.sqlite"
    preopen, receipt, _, _ = examples
    second = {**deepcopy(preopen["report"]["candidates"][0]), "candidate_id": "KRX:000002", "name": "Synthetic B"}
    preopen["report"]["candidates"].append(second)
    stage(db, preopen, receipt)
    first = deepcopy(preopen)
    first.update(kind="intraday", edition_id="10000000-0000-4000-8000-000000000011", baseline_edition_id=preopen["edition_id"])
    first["snapshot"]["sources"][0]["excerpt"] = "Original intraday source"
    stage(db, first, receipt)
    earlier_date = "2026-11-19"
    earlier = {**first, "trade_date": earlier_date, "edition_id": "earlier-intraday"}
    stage(db, earlier, {**receipt, "accepted_at": "2026-11-19T04:00:00Z"})
    stage(db, {**earlier, "edition_id": "late-correction"},
          {**receipt, "accepted_at": "2026-11-21T00:00:00Z"}, revision=2)
    stage(db, {**earlier, "edition_id": "outside-scope"},
          {**receipt, "accepted_at": "2026-11-19T05:00:00Z"}, revision=3, scope="other")
    db.commit()

    manifest = ROOT / "protocol/v1/fixtures/full-reference.instance.json"
    instance = json.loads(manifest.read_text(encoding="utf-8"))["instance_id"]
    common = ["--runtime-root", str(ROOT), "--manifest", str(manifest), "--market-edition-database", str(db_path)]
    stdio_clients = []
    for label, entry in (("core", "transport/mcp_stdio.py"), ("codex", "deployment/tunnel_stdio_launcher.py")):
        path = tmp_path / f"{label}-grant.json"
        path.write_text(json.dumps({"instance_id": instance, "scope_id": "research", "permissions": ["market_edition.read"]}))
        stdio_clients.append((ROOT / "protocol/v1" / entry, [*common, "--market-edition-read-grant", str(path)], path))

    http_config = _config().model_dump(mode="json")
    authorized = http_config["grants"][0]
    authorized["permissions"].append("market_edition.read")
    authorized["market_edition_scope_id"] = "research"
    http_config["grants"].append({**authorized, "client_id": "preopen-only"})
    verifier = JWTTokenVerifier(OAuthResourceConfig.model_validate(http_config), _jwks(signing_key))
    binding = {"subject": authorized["subject"], "client_id": authorized["client_id"], "scope_id": "research"}
    http_policy = tmp_path / "intraday-http.json"
    with pytest.raises(ValueError):
        http_policy.write_text(json.dumps({"resource_url": http_config["resource_url"], "grants": [{**binding, "scope_id": "other"}]}))
        load_market_edition_intraday_grants(http_policy, verifier.config)
    http_policy.write_text(json.dumps({"resource_url": http_config["resource_url"], "grants": [binding]}))
    grants = load_market_edition_intraday_grants(http_policy, verifier.config)

    def http_read(http, headers, name, arguments):
        body = _post(http, "tools/call", {"name": name, "arguments": arguments}, headers=headers).json()["result"]
        assert body["isError"] is False
        return body["structuredContent"]

    pinned = {"edition_id": first["edition_id"], "candidate_id": second["candidate_id"]}
    evidence_call = ("get_market_candidate_evidence", pinned)
    for entry, args, path in stdio_clients:
        assert _stdio_calls(entry, args, [evidence_call]) == [{"status": "not_found"}]
        path.with_suffix(".intraday.json").write_text(json.dumps({"instance_id": instance, "scope_id": "research",
                                                               "permissions": ["market_edition.intraday.read"]}))

    app = create_http_app(_gateway(), verifier, market_edition_database=db_path, market_edition_intraday_grants=grants)
    with TestClient(app, base_url="https://mcp.example.test") as http:
        preopen_only = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, client_id="preopen-only")}
        assert http_read(http, preopen_only, *evidence_call) == {"status": "not_found"}
        headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key)}
        detail_path = "/api/v1/market-editions/" + first["edition_id"]
        assert http.get(detail_path, headers=preopen_only).status_code == 404
        detail = http.get(detail_path, headers=headers)
        assert detail.status_code == 200
        assert detail.json()["baseline_edition_id"] == preopen["edition_id"]
        assert detail.json()["edition_id"] == first["edition_id"]

        def all_read(*calls):
            http_results = [http_read(http, headers, *call) for call in calls]
            assert all(_stdio_calls(entry, args, calls) == http_results for entry, args, _ in stdio_clients)
            return http_results

        stream = {key: first[key] for key in ("market", "trade_date", "kind")}
        stream["comparison_trade_date"] = earlier_date
        opened, evidence = all_read(("get_market_edition", stream), evidence_call)
        assert opened["edition_id"] == first["edition_id"] and opened["candidates"][1]["candidate_id"] == second["candidate_id"]
        assert opened["baseline_edition_id"] == preopen["edition_id"]
        assert opened["previous_edition_id"] == earlier["edition_id"]
        assert evidence["evidence"][0]["sources"][0]["excerpt"] == "Original intraday source"

        correction = deepcopy(first)
        correction.update(edition_id="10000000-0000-4000-8000-000000000012", parent_edition_id=first["edition_id"])
        correction["report"]["candidates"].reverse()
        correction["snapshot"]["sources"][0]["excerpt"] = "Corrected intraday source"
        stage(db, correction, receipt, revision=2)
        db.commit()
        before_reads = db_path.read_bytes()
        latest, original, baseline = all_read(("get_market_edition", stream), evidence_call,
            ("get_market_edition", {"edition_id": opened["baseline_edition_id"]}))
        assert latest["edition_id"] == correction["edition_id"] and latest["parent_edition_id"] == opened["edition_id"]
        assert latest["baseline_edition_id"] == baseline["edition_id"] == preopen["edition_id"]
        assert original == evidence and original["parent_edition_id"] is None
        assert db_path.read_bytes() == before_reads

    for entry, args, path in stdio_clients:
        path.with_suffix(".intraday.json").unlink()
        denied, preopen_read = _stdio_calls(entry, args, [evidence_call,
            ("get_market_edition", {"edition_id": preopen["edition_id"]})])
        assert denied == {"status": "not_found"} and preopen_read["status"] == "ok"
