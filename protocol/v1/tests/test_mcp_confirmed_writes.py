from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from protocol.v1.runtime.reference_composition import build_reference_gateway
from protocol.v1.security.oauth_resource import JWTTokenVerifier
from protocol.v1.tests.test_mcp_http import (
    HEADERS, ROOT, _config, _jwt, _jwks, _post, signing_key,
)
from protocol.v1.tests.test_native_knowledge_store import _request as knowledge_request
from protocol.v1.tests.test_personal_data_migration import _synthetic_bundle
from protocol.v1.tests.test_portfolio_update_service import _stores, _narrow_request
from protocol.v1.transport.mcp_confirmed_writes import (
    COOKIE, WRITE_SCOPE, AutheliaBrowserIdentity, ConfirmedWriteConfig, ConfirmedWriteSurface,
)
from protocol.v1.transport.mcp_http import create_http_app


def _write_config(**overrides):
    return ConfirmedWriteConfig.model_validate({
        "authelia_authz_url": "http://127.0.0.1:19091/api/authz/forward-auth",
        "grants": [{"subject": "fixture-reader", "client_id": "gemini-fixture",
                    "browser_username": "fixture-owner",
                    "permissions": ["knowledge.commit", "portfolio.update"],
                    "portfolio_scope": ["portfolio-alpha"], "expires_at": "2099-01-01T00:00:00Z"},
                   {"subject": "fixture-other", "client_id": "gemini-fixture",
                    "browser_username": "fixture-other",
                    "permissions": ["knowledge.commit", "portfolio.update"],
                    "portfolio_scope": ["portfolio-beta"], "expires_at": "2099-01-01T00:00:00Z"}],
        **overrides,
    })


@pytest.fixture
def setup(tmp_path, signing_key, request):
    native, checkpoints = _stores(tmp_path)
    personal = _synthetic_bundle(tmp_path / "personal")
    resource = _config()
    write_profile = getattr(request, "param", "object")
    config = _write_config()
    if write_profile == "operating":
        owner, other = config.grants
        config = config.model_copy(update={
            "approval_mode": "approve_and_apply",
            "grants": (owner.model_copy(update={"knowledge_registration": "append_only"}), other),
        })
    backends = {}
    def factory(grant):
        expiry = {"value": grant.expires_at.isoformat(), "precision": "source_exact"}
        identity = {"subject_user_id": grant.subject, "client_id": grant.client_id,
                    "credential_binding_id": "credential:" + grant.subject}
        principal = {**identity, "expires_at": expiry}
        authority = {**identity, "grant_id": "grant:" + grant.subject,
                     "permissions": [*grant.permissions, "operation.approve"],
                     "portfolio_scope": list(grant.portfolio_scope), "expires_at": expiry}
        if grant.knowledge_registration == "append_only":
            authority["request_policy"] = {"knowledge_registration": "append_only"}
        gateway = build_reference_gateway(
            runtime_root=ROOT, manifest=ROOT / "protocol/v1/fixtures/full-reference.instance.json",
            personal_data_root=personal,
            native_store_root=native.root, portfolio_checkpoint_root=checkpoints.root,
            approval_store_root=tmp_path / "authority" / grant.subject,
            write_principal=principal, write_grant=authority)
        backends[grant.subject] = gateway
        return gateway
    now = [time.time()]
    writes = ConfirmedWriteSurface(resource, config, factory,
        audit_root=tmp_path / "audit", clock=lambda: now[0],
        browser_identity=lambda request: request.cookies.get("fixture-session"))
    read_gateway = backends["fixture-reader"]
    # Both IDs are configured in the read facade; beta has no checkpoint to mutate.
    read_gateway.portfolio_ids = ["portfolio-alpha", "portfolio-beta"]
    verifier = JWTTokenVerifier(resource, _jwks(signing_key))
    app = create_http_app(read_gateway, verifier, writes=writes,
                          write_input_format="json-string" if write_profile == "operating" else write_profile)
    with TestClient(app, base_url="https://mcp.example.test") as client:
        headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, scope="investkitchen.read " + WRITE_SCOPE)}
        yield client, headers, writes, now, backends


def _call(client, headers, name, args):
    response = _post(client, "tools/call", {"name": name, "arguments": args}, headers=headers)
    assert response.status_code == 200
    return response.json()["result"]


def _preview(client, headers, kind="knowledge"):
    args = {"update": knowledge_request() if kind == "knowledge" else _narrow_request()}
    result = _call(client, headers, "preview_" + kind + "_update", args)
    assert not result.get("isError")
    value = result["structuredContent"]
    assert value["status"] == "review_required"
    return value


def _browser_form(client, preview, username="fixture-owner"):
    client.cookies.set("fixture-session", username)
    path = urlsplit(preview["approval_url"]).path
    page = client.get(path)
    assert page.status_code == 200, page.text
    # Native browser form POSTs use this policy when serializing Origin.
    assert page.headers["Referrer-Policy"] == "same-origin"
    assert page.headers["Cache-Control"] == "no-store"
    csrf = re.search(r'name="csrf" value="([^"]+)"', page.text).group(1)
    return path, {"csrf": csrf, "decision": "approve"}


def _approve(client, preview):
    path, form = _browser_form(client, preview)
    response = client.post(path, data=form, headers={"Origin": "https://mcp.example.test"})
    assert response.status_code == 200
    assert "아직 저장하지 않았습니다" in response.text


def test_legacy_stateless_preview_still_binds_identity_and_browser_approval(setup, signing_key):
    client, headers, _, _, _ = setup
    legacy = {**headers, "MCP-Protocol-Version": "2025-11-25", "Mcp-Session-Id": "closed-fixture-session"}
    def call(name, args, selected=legacy):
        response = client.post("/mcp", headers=selected, json={"jsonrpc": "2.0", "id": 1,
            "method": "tools/call", "params": {"name": name, "arguments": args}})
        assert response.status_code == 200
        return response.json()["result"]
    review = call("preview_knowledge_update", {"update": knowledge_request()})["structuredContent"]
    assert review["status"] == "review_required" and review["approval_url"]
    args = {key: review[key] for key in ["preview_id", "confirmation"]}
    assert call("apply_knowledge_update", args)["isError"]
    other = {**legacy, "Authorization": "Bearer " + _jwt(signing_key, sub="fixture-other",
                                                        scope="investkitchen.read " + WRITE_SCOPE)}
    _approve(client, review)
    assert call("apply_knowledge_update", args, other)["isError"]
    client.delete("/mcp", headers=legacy)
    fresh_transport = {key: value for key, value in legacy.items() if key != "Mcp-Session-Id"}
    result = call("apply_knowledge_update", args, fresh_transport)["structuredContent"]
    assert result["status"] == "applied" and result["read_back"]["matches"] is True


@pytest.mark.parametrize("kind,field,expected", [("knowledge", "request_type", "knowledge.commit"),
                                                ("knowledge", "protocol_version", "1.0-draft"),
                                                ("portfolio", "request_version", 1)])
def test_http_declared_literals_build_valid_preview_but_cannot_bypass_approval(setup, kind, field, expected):
    client, headers, writes, _, _ = setup
    name = "preview_" + kind + "_update"
    tools = _post(client, "tools/list", headers=headers).json()["result"]["tools"]
    schema = next(tool["inputSchema"] for tool in tools if tool["name"] == name)
    declared = schema["properties"]["update"]["properties"][field]
    assert declared["enum"] == [expected] and declared["type"] in {"string", "number", "integer"}
    request = knowledge_request() if kind == "knowledge" else _narrow_request()
    request[field] = declared["enum"][0]
    preview = _call(client, headers, name, {"update": request})["structuredContent"]
    assert preview["status"] == "review_required"
    assert preview["approval_url"].startswith("https://mcp.example.test/approve/")
    assert preview["approval_state"] == "awaiting_authenticated_browser_approval"
    args = {key: preview[key] for key in ["preview_id", "confirmation"]}
    assert _call(client, headers, "apply_" + kind + "_update", args)["isError"]
    pending_count = len(writes.pending)
    request[field] = "invalid-fixed-value"
    assert _call(client, headers, name, {"update": request})["isError"]
    assert len(writes.pending) == pending_count


@pytest.mark.parametrize("kind", ["knowledge", "portfolio"])
def test_signed_http_native_write_requires_human_review_and_reads_back(setup, kind):
    client, headers, writes, _, backends = setup
    gateway = backends["fixture-reader"]
    before = (gateway.get_current_knowledge() if kind == "knowledge" else gateway.get_portfolio_state("portfolio-alpha"))
    preview = _preview(client, headers, kind)
    args = {k: preview[k] for k in ["preview_id", "confirmation"]}
    blocked = _call(client, headers, "apply_" + kind + "_update", args)
    assert blocked["isError"] and "browser approval required" in blocked["content"][0]["text"]
    unchanged = gateway.get_current_knowledge() if kind == "knowledge" else gateway.get_portfolio_state("portfolio-alpha")
    def stable_data(result):
        return {k: v for k, v in result["data"].items() if k != "generated_at"}
    assert stable_data(unchanged) == stable_data(before)
    _approve(client, preview)
    wrong = _call(client, headers, "apply_" + kind + "_update", {**args, "confirmation": "forged"})
    assert wrong["isError"]
    applied = _call(client, headers, "apply_" + kind + "_update", args)["structuredContent"]
    assert applied["status"] == "applied" and applied["read_back"]["matches"]
    after = gateway.get_current_knowledge() if kind == "knowledge" else gateway.get_portfolio_state("portfolio-alpha")
    assert stable_data(after) != stable_data(before)
    assert _call(client, headers, "apply_" + kind + "_update", args)["isError"]
    journal = writes.audit_root / "browser-confirmations.jsonl"
    assert journal.stat().st_mode & 0o777 == 0o600
    evidence = json.loads(journal.read_text())
    assert evidence["browser_username"] == "fixture-owner" and evidence["event"].endswith("approve")
    assert "review" not in evidence and "Cookie" not in journal.read_text()


def test_listed_holding_addition_is_reviewable_and_requires_browser_approval(setup):
    client, headers, _, _, backends = setup
    request = _narrow_request()
    request["changes"] = {"position_additions": [{
        "account_id": "account-alpha",
        "asset": {"asset_type": "etf", "symbol": "0123X0", "venue": "KRX",
                  "currency": "KRW", "display_name": "Synthetic mixed ETF"},
        "valuation": {"currency": "KRW", "value_basis": "observed", "market_value": 280},
    }]}
    preview = _call(client, headers, "preview_portfolio_update", {"update": request})["structuredContent"]
    assert preview["status"] == "review_required"
    args = {key: preview[key] for key in ("preview_id", "confirmation")}
    assert _call(client, headers, "apply_portfolio_update", args)["isError"]
    path, _ = _browser_form(client, preview)
    page = client.get(path)
    assert page.status_code == 200
    assert all(value in page.text for value in ("0123X0", "quantity_status", "unknown", "market_value", "280"))
    _approve(client, preview)
    applied = _call(client, headers, "apply_portfolio_update", args)["structuredContent"]
    assert applied["status"] == "applied" and applied["read_back"]["matches"]
    portfolio = backends["fixture-reader"].get_portfolio_state("portfolio-alpha")["data"]
    row = next(row for row in portfolio["positions"] if row["asset"]["symbol"] == "0123X0")
    assert row["quantity"] is None and row["valuation"]["market_value"] == 280


@pytest.mark.parametrize("statement", [False, True], ids=["reported-quantity", "one-statement"])
def test_manual_update_uses_existing_trusted_approval_and_read_back(setup, statement):
    client, headers, writes, _, _ = setup
    scope = {"portfolio_id": "portfolio-alpha"}
    before = _call(client, headers, "get_portfolio_state", scope)["structuredContent"]["data"]
    position = next(row for row in before["positions"] if row["asset"]["symbol"] == "005930")
    update = _narrow_request()
    update.pop("created_at")
    update["changes"] = {"position_observations": [
        {"account_id": position["account_id"], "position_id": position["position_id"], "quantity": 12},
    ]}
    if statement:
        update.update(reconcile_account_id=position["account_id"], source_ref="user-observation:statement:synthetic")
        update["changes"]["cash_amounts"] = [{"cash_id": before["cash"][0]["cash_id"], "amount": 800}]
    preview = _call(client, headers, "preview_portfolio_update", {"update": update})["structuredContent"]
    assert preview["status"] == "review_required" and preview["snapshot_effective_at"] == update["snapshot_effective_at"]
    if statement:
        assert preview["reconciliation"]["unconfirmed"] == [
            {"position_id": "position:000660", "reason": "not_observed"},
        ]
    approval = {key: preview[key] for key in ("preview_id", "confirmation")}
    assert _call(client, headers, "apply_portfolio_update", approval)["isError"]
    unchanged = _call(client, headers, "get_portfolio_state", scope)["structuredContent"]["data"]
    assert unchanged["positions"] == before["positions"]
    _approve(client, preview)
    applied = _call(client, headers, "apply_portfolio_update", approval)["structuredContent"]
    assert applied["status"] == "applied" and applied["read_back"]["matches"]

    after = _call(client, headers, "get_portfolio_state", scope)["structuredContent"]["data"]
    by_id = {row["position_id"]: row for row in after["positions"]}
    assert by_id[position["position_id"]]["quantity"] == 12
    assert all(by_id[row["position_id"]] == row for row in before["positions"] if row != position)
    if statement:
        assert after["cash"][0]["value"]["amount"] == 800
        pending_count = len(writes.pending)
        replay = _call(client, headers, "preview_portfolio_update", {"update": update})["structuredContent"]
        assert replay["status"] == "no_changes" and "approval_url" not in replay
        assert len(writes.pending) == pending_count


def test_each_followup_on_held_rows_requires_its_own_browser_approval(setup):
    client, headers, writes, _, _ = setup
    scope = {"portfolio_id": "portfolio-alpha"}
    before = _call(client, headers, "get_portfolio_state", scope)["structuredContent"]["data"]
    update = _narrow_request()
    update.pop("created_at")
    update["reconcile_account_id"] = "account-alpha"
    cash_id = before["cash"][0]["cash_id"]
    saved_amount = before["cash"][0]["value"]["amount"]

    def preview(changes):
        result = _call(client, headers, "preview_portfolio_update", {"update": {**update, "changes": changes}})
        return result["structuredContent"]

    def approve_and_read_back(review, *, prior_confirmation=None):
        args = {key: review[key] for key in ("preview_id", "confirmation")}
        assert _call(client, headers, "apply_portfolio_update", args)["isError"]
        _approve(client, review)
        if prior_confirmation is not None:
            assert _call(client, headers, "apply_portfolio_update", {**args, "confirmation": prior_confirmation})["isError"]
        outcome = _call(client, headers, "apply_portfolio_update", args)["structuredContent"]
        assert outcome["status"] == "applied" and outcome["read_back"]["matches"]
        assert _call(client, headers, "apply_portfolio_update", args)["isError"]
        return outcome["checkpoint_id"]

    position = {"account_id": "account-alpha", "symbol": "000660"}
    statement = preview({"position_observations": [
        {"account_id": "account-alpha", "symbol": "005930", "quantity": 12},
        {**position, "quantity": 4}, {**position, "quantity": 14}],
        "cash_amounts": [{"cash_id": cash_id, "amount": amount} for amount in (saved_amount, saved_amount + 1)]})
    assert len(statement["reconciliation"]["unconfirmed"]) == 2
    initial_id = approve_and_read_back(statement)
    # Resolving a disputed cash row to the saved value consumes it as well.
    cash = {"cash_amounts": [{"cash_id": cash_id, "amount": saved_amount}]}
    cash_review = preview(cash)
    assert cash_review["reconciliation"]["resolved"] == [{"cash_id": cash_id, "fields": ["amount"]}]
    assert cash_review["reconciliation"]["unconfirmed"] == [
        {"position_id": "position:000660", "reason": "conflicting_values", "fields": ["quantity"]},
    ]
    cash_id_after = approve_and_read_back(cash_review, prior_confirmation=statement["confirmation"])
    assert preview(cash)["status"] == "no_changes"
    quantity_review = preview({"position_observations": [{**position, "quantity": 14}]})
    position_id_after = approve_and_read_back(quantity_review, prior_confirmation=cash_review["confirmation"])
    assert len({initial_id, cash_id_after, position_id_after}) == 3
    after = _call(client, headers, "get_portfolio_state", scope)["structuredContent"]["data"]
    assert {row["asset"]["symbol"]: row["quantity"] for row in after["positions"]} == {"005930": 12, "000660": 14}
    assert after["cash"][0]["value"]["amount"] == saved_amount
    assert after["cash"][0]["observed_at"] == update["snapshot_effective_at"]
    approvals = [json.loads(line) for line in (writes.audit_root / "browser-confirmations.jsonl").read_text().splitlines()]
    assert {row["preview_id"] for row in approvals if row["event"] == "authenticated_browser_approve"} == {
        statement["preview_id"], cash_review["preview_id"], quantity_review["preview_id"],
    }


def test_write_discovery_requires_server_grant_and_write_scope(setup, signing_key):
    client, headers, _, _, _ = setup
    tools = _post(client, "tools/list", headers=headers).json()["result"]["tools"]
    by_name = {t["name"]: t for t in tools}
    assert by_name["preview_knowledge_update"]["annotations"]["readOnlyHint"]
    assert not by_name["apply_knowledge_update"]["annotations"]["readOnlyHint"]
    assert by_name["apply_portfolio_update"]["annotations"]["destructiveHint"]
    readonly = {**headers, "Authorization": "Bearer " + _jwt(signing_key)}
    assert not any(t["name"].startswith(("apply_", "preview_")) for t in
                   _post(client, "tools/list", headers=readonly).json()["result"]["tools"])
    assert _call(client, readonly, "preview_knowledge_update", {"update": knowledge_request()})["isError"]
    metadata = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert WRITE_SCOPE in metadata["scopes_supported"]
    caps = _call(client, headers, "get_capabilities", {})["structuredContent"]
    assert "apply_knowledge_update" in caps["remote_write_tools"]


@pytest.mark.parametrize("authorization", [None, "Bearer invalid"])
def test_write_profile_oauth_challenge_requests_write_consent(setup, authorization):
    client, _, _, _, _ = setup
    headers = {**HEADERS, **({"Authorization": authorization} if authorization else {})}
    denied = _post(client, "tools/list", headers=headers)
    assert denied.status_code == 401
    challenge = denied.headers["WWW-Authenticate"]
    assert 'scope="investkitchen.read investkitchen.write"' in challenge
    assert 'resource_metadata="https://mcp.example.test/.well-known/oauth-protected-resource/mcp"' in challenge
    assert len(re.findall(r'\bscope="', challenge)) == 1
    assert denied.headers["Cache-Control"] == "no-store"
    assert "error=" in challenge


def test_identity_scope_and_apply_tool_are_bound_to_preview(setup, signing_key):
    client, headers, _, _, _ = setup
    bad = _narrow_request(); bad["portfolio_id"] = "portfolio-beta"
    assert _call(client, headers, "preview_portfolio_update", {"update": bad})["isError"]
    preview = _preview(client, headers)
    _approve(client, preview)
    args = {k: preview[k] for k in ["preview_id", "confirmation"]}
    other = {**headers, "Authorization": "Bearer " + _jwt(signing_key, sub="fixture-other", scope="investkitchen.read " + WRITE_SCOPE)}
    assert _call(client, other, "apply_knowledge_update", args)["isError"]
    assert _call(client, headers, "apply_portfolio_update", args)["isError"]
    assert _call(client, headers, "apply_knowledge_update", args)["structuredContent"]["status"] == "applied"


def test_browser_authentication_csrf_origin_and_rejection_are_fail_closed(setup):
    client, headers, writes, _, _ = setup
    preview = _preview(client, headers)
    path = urlsplit(preview["approval_url"]).path
    unauth = client.get(path, headers={"Remote-User": "fixture-owner"}, follow_redirects=False)
    assert unauth.status_code == 303 and unauth.headers["location"].startswith(writes.origin + "/?rd=")
    client.cookies.set("fixture-session", "different-user")
    assert client.get(path).status_code == 404
    path, form = _browser_form(client, preview)
    for form_value, origin in [(form, "https://evil.example.test"),
                               (form, "null"), (form, ""),
                               ({**form, "csrf": "forged"}, writes.origin),
                               ({"decision": "approve"}, writes.origin)]:
        assert client.post(path, data=form_value, headers={"Origin": origin}).status_code == 403
    assert not (writes.audit_root / "browser-confirmations.jsonl").exists()
    no_session = client.cookies.get(COOKIE)
    client.cookies.delete(COOKIE)
    assert client.post(path, data=form, headers={"Origin": writes.origin}).status_code == 403
    client.cookies.set(COOKIE, no_session)
    assert client.post(path, data={**form, "decision": "reject"}, headers={"Origin": writes.origin}).status_code == 200
    assert _call(client, headers, "apply_knowledge_update", {k: preview[k] for k in ["preview_id", "confirmation"]})["isError"]


def test_expiry_and_bounded_pending_drop_authority(setup):
    client, headers, writes, now, backends = setup
    writes.max_pending = 1
    preview = _preview(client, headers)
    assert _call(client, headers, "preview_knowledge_update", {"update": knowledge_request(generation_id="next")})["isError"]
    now[0] += 301
    client.cookies.set("fixture-session", "fixture-owner")
    assert client.get(urlsplit(preview["approval_url"]).path).status_code == 404
    # Expired entries are removed from both the broker and native coordinator.
    coordinator = backends["fixture-reader"].connector_review.__self__
    assert not writes.pending and not coordinator.pending


def test_native_write_is_single_use_under_concurrent_http_apply(setup):
    client, headers, _, _, _ = setup
    preview = _preview(client, headers)
    _approve(client, preview)
    args = {k: preview[k] for k in ["preview_id", "confirmation"]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _call(client, headers, "apply_knowledge_update", args), range(2)))
    assert sum(r.get("structuredContent", {}).get("status") == "applied" for r in results) == 1
    assert sum(bool(r.get("isError")) for r in results) == 1


def test_expired_grant_and_expired_token_cannot_use_approved_preview(setup, signing_key):
    client, headers, writes, now, _ = setup
    preview = _preview(client, headers); _approve(client, preview)
    expired = {**headers, "Authorization": "Bearer " + _jwt(signing_key, exp=1, scope="investkitchen.read " + WRITE_SCOPE)}
    response = _post(client, "tools/call", {"name": "apply_knowledge_update", "arguments": {
        k: preview[k] for k in ["preview_id", "confirmation"]}}, headers=expired)
    assert response.status_code == 401
    original = writes.config.grants[0]
    writes.config = writes.config.model_copy(update={"grants": (
        original.model_copy(update={"expires_at": original.expires_at.replace(year=2020)}),
        writes.config.grants[1])})
    assert _call(client, headers, "apply_knowledge_update", {k: preview[k] for k in ["preview_id", "confirmation"]})["isError"]


def test_process_restart_requires_new_preview_and_browser_approval(setup):
    client, headers, writes, _, backends = setup
    preview = _preview(client, headers); _approve(client, preview)
    restarted = ConfirmedWriteSurface(writes.resource, writes.config,
        lambda grant: backends[grant.subject], audit_root=writes.audit_root,
        browser_identity=writes.browser_identity)
    # A valid token does not recover approval state from a model-owned preview ID.
    from mcp.server.auth.provider import AccessToken
    access = AccessToken(token="synthetic", subject="fixture-reader", client_id="gemini-fixture",
                         scopes=["investkitchen.read", WRITE_SCOPE], expires_at=int(time.time()) + 300,
                         resource=writes.resource.resource_url)
    from protocol.v1.transport.mcp_read_surface import ReadSurfaceError
    with pytest.raises(ReadSurfaceError, match="Preview not found"):
        restarted.call_tool(access, "apply_knowledge_update", {k: preview[k] for k in ["preview_id", "confirmation"]})


def test_browser_review_escapes_exact_payload_and_auth_failure_cannot_approve(setup, monkeypatch):
    client, headers, writes, _, _ = setup
    request = knowledge_request(); request["current_state"]["summary"] = '</pre><script>alert("x")</script>'
    preview = _call(client, headers, "preview_knowledge_update", {"update": request})["structuredContent"]
    path, form = _browser_form(client, preview)
    page = client.get(path)
    assert "<script>" not in page.text and "&lt;script&gt;" in page.text
    assert page.headers["cache-control"] == "no-store" and "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert "HttpOnly" in page.headers["set-cookie"] and "Secure" in page.headers["set-cookie"]
    def unavailable(*args): raise OSError("private service path and secret")
    monkeypatch.setattr(writes, "browser_identity", unavailable)
    response = client.post(path, data=form, headers={"Origin": writes.origin})
    assert response.status_code == 503 and "private service" not in response.text
    assert next(iter(writes.pending.values()))["state"] == "awaiting_approval"


def test_approval_audit_failure_does_not_authorize(setup, monkeypatch):
    client, headers, writes, _, _ = setup
    preview = _preview(client, headers); path, form = _browser_form(client, preview)
    def fail(*args): raise OSError("unavailable")
    monkeypatch.setattr(writes, "_audit", fail)
    assert client.post(path, data=form, headers={"Origin": writes.origin}).status_code == 503
    assert next(iter(writes.pending.values()))["state"] == "awaiting_approval"


def test_stale_native_preview_after_other_approved_write_is_rejected(setup):
    client, headers, _, _, _ = setup
    first = _preview(client, headers)
    second = _call(client, headers, "preview_knowledge_update", {
        "update": knowledge_request(generation_id="knowledge-generation:second")})["structuredContent"]
    _approve(client, first); _approve(client, second)
    for preview, expected in [(first, "applied"), (second, "blocked")]:
        result = _call(client, headers, "apply_knowledge_update", {k: preview[k] for k in ["preview_id", "confirmation"]})
        assert result["structuredContent"]["status"] == expected


def test_forward_auth_sends_only_session_cookie_and_pinned_metadata(monkeypatch):
    from starlette.requests import Request
    captured = {}
    class Conn:
        def __init__(self, *args, **kwargs): captured["target"] = args
        def request(self, method, path, headers): captured.update(method=method, path=path, headers=headers)
        def getresponse(self):
            class Reply:
                status = 200
                def getheader(self, name, default): return "fixture-owner" if name == "Remote-User" else default
            return Reply()
        def close(self): pass
    monkeypatch.setattr("http.client.HTTPConnection", Conn)
    request = Request({"type": "http", "method": "POST", "path": "/approve/ticket", "scheme": "https",
                       "headers": [(b"cookie", b"authelia_session=private-session; unwanted=do-not-forward"),
                                   (b"authorization", b"Bearer attacker"), (b"remote-user", b"attacker"),
                                   (b"x-forwarded-host", b"attacker.example.test")]})
    auth = AutheliaBrowserIdentity(_write_config(), "https://mcp.example.test")
    assert auth(request) == "fixture-owner"
    assert captured["headers"]["Cookie"] == "authelia_session=private-session"
    assert captured["headers"]["X-Forwarded-Host"] == "mcp.example.test"
    assert "Authorization" not in captured["headers"] and "Remote-User" not in captured["headers"]


def test_config_requires_loopback_auth_expiring_identity_and_read_scope():
    for endpoint in ["http://evil.example.test/api/authz/forward-auth", "http://127.0.0.1:1/other",
                     "http://user:secret@127.0.0.1:1/api/authz/forward-auth"]:
        with pytest.raises(ValidationError): _write_config(authelia_authz_url=endpoint)
    base = _write_config().model_dump(mode="json")
    for change in [{"expires_at": "2099-01-01"}, {"permissions": ["transaction.record"]},
                   {"portfolio_scope": []}]:
        with pytest.raises(ValidationError):
            _write_config(grants=[{**base["grants"][0], **change}])
    config = _write_config(grants=[{**base["grants"][0], "portfolio_scope": ["portfolio-beta"]}])
    with pytest.raises(ValueError): config.validate_read_grants(_config())


def test_cli_composition_uses_exact_native_stores_and_separate_approval_evidence(tmp_path, signing_key, monkeypatch):
    from protocol.v1.transport.mcp_http import main
    from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
    native, checkpoints = _stores(tmp_path)
    NativeKnowledgeStore(native.root).read_journal()
    personal = _synthetic_bundle(tmp_path / "personal")
    resource = _config().model_dump(mode="json")
    resource["grants"] = resource["grants"][:1]
    writes = _write_config().model_dump(mode="json")
    writes["grants"] = writes["grants"][:1]
    for name, value in [("resource", resource), ("jwks", _jwks(signing_key)), ("writes", writes)]:
        (tmp_path / (name + ".json")).write_text(json.dumps(value))
    argv = ["mcp_http", "--oauth-config", str(tmp_path / "resource.json"),
            "--public-jwks", str(tmp_path / "jwks.json"),
            "--manifest", str(ROOT / "protocol/v1/fixtures/full-reference.instance.json"),
            "--personal-data-root", str(personal), "--native-store-root", str(native.root),
            "--portfolio-checkpoint-root", str(checkpoints.root),
            "--write-config", str(tmp_path / "writes.json"),
            "--approval-store-root", str(tmp_path / "approvals")]
    captured = {}
    monkeypatch.setattr("sys.argv", argv)
    monkeypatch.setattr("uvicorn.run", lambda app, **kwargs: captured.update(app=app, options=kwargs))
    assert main() == 0
    assert captured["options"]["host"] == "127.0.0.1" and not captured["options"]["access_log"]
    headers = {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, scope="investkitchen.read " + WRITE_SCOPE)}
    with TestClient(captured["app"], base_url="https://mcp.example.test") as client:
        preview = _preview(client, headers)
        # The CLI uses the real cookie authenticator, never a model header.
        page = client.get(urlsplit(preview["approval_url"]).path,
                          headers={"Remote-User": "fixture-owner"}, follow_redirects=False)
        assert page.status_code == 303
        assert _call(client, headers, "apply_knowledge_update", {
            k: preview[k] for k in ["preview_id", "confirmation"]})["isError"]
    monkeypatch.setattr("sys.argv", argv[:-1] + [str(native.root / "approvals")])
    assert main() == 2
