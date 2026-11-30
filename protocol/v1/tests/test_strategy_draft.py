from __future__ import annotations

import copy
import hashlib
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from pydantic import ValidationError
from starlette.testclient import TestClient

from protocol.v1.adapters.common import digest, timepoint
from protocol.v1.runtime.strategy_draft import ACTION, READ_PERMISSION, StrategyDraftRejected, StrategyDraftService, StrategyDraftStore
from protocol.v1.security.oauth_resource import OAuthResourceConfig
from protocol.v1.security.trusted_approval import TrustedApprovalStore
from protocol.v1.tests.test_advisory_plan_update import ROOT, apply_review, coordinator, plan_request
from protocol.v1.tests.test_mcp_confirmed_writes import _browser_form, _call
from protocol.v1.tests.test_mcp_http import HEADERS, _config, _jwks, _jwt, _post, signing_key
from protocol.v1.tests.test_personal_data_migration import _synthetic_bundle, _write_json
from protocol.v1.tests.test_portfolio_update_service import _portfolio
from protocol.v1.transport import mcp_http
from protocol.v1.transport.mcp_confirmed_writes import WRITE_SCOPE, AutheliaBrowserIdentity, ConfirmedWriteConfig
from protocol.v1.transport.strategy_draft_tools import APPLY_DRAFT, PREVIEW_DRAFT, READ_DRAFT


ALPHA = {"portfolio_id": "portfolio-alpha", "account_id": "account-alpha"}
BETA = {**ALPHA, "account_id": "account-beta"}


def update(scope=ALPHA, *, topic="power", request="save-1", base=0, title="전력 설비 전략"):
    return {
        **scope, "topic_id": topic, "request_id": request, "base_version": base,
        "draft": {
            "title": title,
            "discussed": ["거래 없이 가설을 점검하기로 했다."],
            "open_hypotheses": ["장 초반 강도가 다른 종목으로 확산되는가?"],
            "evidence_refs": [{"kind": "market_edition", "ref": "edition:synthetic-preopen"},
                              {"kind": "knowledge", "ref": "claim-alpha"}],
            "invalidation_conditions": ["상승이 한 종목에 집중된다."],
            "waiting_conditions": ["장 마감까지 거래량의 확산을 기다린다."],
            "next_questions": ["마감판에서 반대 사례가 확인됐는가?"],
        },
    }


def _approve_draft(client, preview, username="fixture-owner", decision="approve"):
    path, form = _browser_form(client, preview, username)
    page = client.get(path)
    assert preview["update"]["topic_id"] in page.text and preview["candidate_digest"] in page.text
    form["decision"] = decision
    # Reject a form replayed from a different origin before the authorized submit.
    assert client.post(path, data=form, headers={"Origin": "https://other.example.test"}).status_code == 403
    assert client.post(path, data=form, headers={"Origin": "https://mcp.example.test"}).status_code == 200


@pytest.fixture
def launcher(tmp_path, signing_key, monkeypatch):
    personal = _synthetic_bundle(tmp_path / "personal")
    portfolio = _portfolio()
    portfolio["accounts"].append({**portfolio["accounts"][0], "account_id": BETA["account_id"], "display_name": "Synthetic Beta"})
    data = _write_json(personal / "portfolios/portfolio-alpha.json", portfolio)
    manifest_path = personal / "personal-data-manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][0].update(sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data))
    _write_json(manifest_path, manifest)
    plan = coordinator(tmp_path)
    apply_review(plan, plan.preview({"update": plan_request()}))

    raw = _config().model_dump()
    for grant, scope in zip(raw["grants"], (ALPHA, BETA), strict=True):
        grant.update(permissions=[*grant["permissions"], "plan.read", READ_PERMISSION],
                     portfolio_scope=[scope["portfolio_id"]], strategy_draft_account_scope=[scope])
    config = ConfirmedWriteConfig.model_validate({
        "authelia_authz_url": "http://127.0.0.1:19091/api/authz/forward-auth",
        "grants": [{"subject": grant["subject"], "client_id": grant["client_id"],
                    "portfolio_scope": grant["portfolio_scope"], "strategy_draft_account_scope": grant["strategy_draft_account_scope"],
                    "browser_username": browser_user, "permissions": [ACTION], "expires_at": "2099-01-01T00:00:00Z"}
                   for grant, browser_user in zip(raw["grants"], ("fixture-owner", "fixture-other"), strict=True)],
    })
    oauth_path, jwks_path, write_path = (tmp_path / name for name in ("oauth.json", "jwks.json", "write.json"))
    _write_json(oauth_path, raw)
    _write_json(jwks_path, _jwks(signing_key))
    write_path.write_text(config.model_dump_json())
    drafts = tmp_path / "drafts"
    argv = ["mcp_http", "--manifest", str(ROOT / "protocol/v1/fixtures/full-reference.instance.json"),
            "--oauth-config", str(oauth_path), "--public-jwks", str(jwks_path), "--write-config", str(write_path),
            "--approval-store-root", str(tmp_path / "draft-approvals"), "--personal-data-root", str(personal),
            "--advisory-plan-root", str(plan.store.root), "--strategy-draft-root", str(drafts)]
    apps = []
    monkeypatch.setattr(mcp_http.uvicorn, "run", lambda app, **_: apps.append(app))
    monkeypatch.setattr(AutheliaBrowserIdentity, "__call__", lambda self, request: request.cookies.get("fixture-session"))

    def launch(*, preflight=False, root=drafts):
        args = [*argv[:-1], str(root)]
        monkeypatch.setattr(sys, "argv", [*args, "--check-config"] if preflight else args)
        status = mcp_http.main()
        if preflight or status:
            return status
        return TestClient(apps.pop(), base_url="https://mcp.example.test")

    def auth(subject="fixture-reader", write=True):
        scope = "investkitchen.read" + (" " + WRITE_SCOPE if write else "")
        return {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, sub=subject, scope=scope)}

    return launch, auth, plan, personal, drafts


def _preview(client, headers, request):
    result = _call(client, headers, PREVIEW_DRAFT, {"update": request})
    assert not result.get("isError"), result
    return result["structuredContent"]


def _apply(client, headers, preview):
    return _call(client, headers, APPLY_DRAFT, {key: preview[key] for key in ("preview_id", "confirmation")})


def _save(client, headers, request, username="fixture-owner"):
    preview = _preview(client, headers, request)
    _approve_draft(client, preview, username)
    applied = _apply(client, headers, preview)
    assert applied["structuredContent"]["read_back"] == {"matches": True}
    return applied["structuredContent"]["saved"]


def test_http_browser_approval_and_new_session_resume(launcher):
    launch, auth, plan, personal, drafts = launcher
    assert launch(preflight=True) == 0
    assert launch(preflight=True, root=personal / "drafts") == 2
    plan_before = plan.store.native_path.read_bytes()
    scope = {"portfolio_id": ALPHA["portfolio_id"]}

    with launch() as client:
        alpha, beta = auth(), auth("fixture-other")
        tools = _post(client, "tools/list", headers=alpha).json()["result"]["tools"]
        assert {READ_DRAFT, PREVIEW_DRAFT, APPLY_DRAFT, "get_active_plans", "get_plan_history"} <= {row["name"] for row in tools}
        read_only = _post(client, "tools/list", headers=auth(write=False)).json()["result"]["tools"]
        assert {READ_DRAFT, PREVIEW_DRAFT, APPLY_DRAFT} & {row["name"] for row in read_only} == {READ_DRAFT}
        portfolio = _call(client, alpha, "get_portfolio_state", scope)["structuredContent"]
        assert {row["account_id"] for row in portfolio["data"]["accounts"]} == {ALPHA["account_id"], BETA["account_id"]}
        before = _call(client, alpha, "get_active_plans", scope)["structuredContent"]["data"]["plans"]
        assert len(before) == 1 and before[0]["status"] == "active"
        assert _call(client, alpha, READ_DRAFT, ALPHA)["structuredContent"]["status"] == "not_found"
        first = _preview(client, alpha, update())
        assert _apply(client, alpha, first)["isError"] is True
        assert not drafts.exists()
        _approve_draft(client, first)
        assert not drafts.exists()
        assert _apply(client, beta, first)["isError"] is True
        result = _apply(client, alpha, first)["structuredContent"]
        old = result["saved"]
        assert result["status"] == "applied" and result["read_back"] == {"matches": True}
        assert old["version"] == 1 and old["draft"] == update()["draft"]
        assert _apply(client, alpha, first)["isError"] is True
        assert _call(client, beta, READ_DRAFT, BETA)["structuredContent"]["status"] == "not_found"
        other = _save(client, beta, update(BETA, title="다른 계좌의 전력 전략"), "fixture-other")
        for headers, forbidden in ((alpha, BETA), (beta, ALPHA)):
            assert _call(client, headers, READ_DRAFT, forbidden)["isError"] is True
            assert _call(client, headers, PREVIEW_DRAFT, {"update": update(forbidden)})["isError"] is True

    # Restart the HTTP app and open a fresh client with no pending tickets or session cookie.
    with launch() as client:
        alpha, beta = auth(), auth("fixture-other")
        assert _call(client, alpha, READ_DRAFT, ALPHA)["structuredContent"]["saved"] == old
        assert _call(client, beta, READ_DRAFT, BETA)["structuredContent"]["saved"] == other
        recovery = _preview(client, alpha, update())
        assert recovery == {"status": "already_saved", "read_back": {"matches": True}, "saved": old}
        changed = update(base=1, request="save-2")
        changed["draft"]["evidence_refs"][0]["ref"] = "edition:synthetic-close"
        winning_review = _preview(client, alpha, changed)
        losing_review = _preview(client, alpha, update(base=1, request="another-save"))
        _approve_draft(client, winning_review)
        _approve_draft(client, losing_review)
        latest = _apply(client, alpha, winning_review)["structuredContent"]["saved"]
        assert latest["version"] == 2 and latest["draft"]["evidence_refs"] == changed["draft"]["evidence_refs"]
        assert _apply(client, alpha, losing_review)["structuredContent"]["error_code"] == "strategy_draft_version_conflict"
        for lookup in ({"version": 1}, {"request_id": "save-1"}):
            result = _call(client, alpha, READ_DRAFT, {**ALPHA, "topic_id": old["topic_id"], **lookup})
            assert result["structuredContent"]["saved"] == old
        _save(client, alpha, update(topic="semiconductor", request="save-3", title="반도체 전략"))
        choices = _call(client, alpha, READ_DRAFT, ALPHA)["structuredContent"]
        assert choices["status"] == "choose_topic"
        assert choices["topics"] == [{"topic_id": "power", "title": "전력 설비 전략"},
                                     {"topic_id": "semiconductor", "title": "반도체 전략"}]
        assert _call(client, alpha, "get_active_plans", scope)["structuredContent"]["data"]["plans"] == before
        assert _call(client, alpha, "get_plan_history", scope)["structuredContent"]["total_events"] == 1
    assert plan.store.native_path.read_bytes() == plan_before


def _service(tmp_path, scopes=(ALPHA,)):
    identity = {"subject_user_id": "fixture-owner", "client_id": "fixture-client", "credential_binding_id": "fixture-binding",
                "expires_at": timepoint("2099-01-01T00:00:00Z")}
    return StrategyDraftService(StrategyDraftStore(tmp_path / "drafts"), TrustedApprovalStore(tmp_path / "approvals"),
                                identity, {**identity, "permissions": [ACTION, "operation.approve"], "grant_id": "fixture-grant",
                                           "portfolio_scope": [ALPHA["portfolio_id"]], "strategy_draft_account_scope": list(scopes)})


def test_trusted_receipt_binding_expiry_and_revocation(tmp_path):
    service = _service(tmp_path)
    review = service.preview(update())
    with pytest.raises(StrategyDraftRejected, match="scope_denied"):
        service.preview(update(BETA))
    receipt = service.approve(review, interaction_ref="browser-review:fixture")
    with pytest.raises(StrategyDraftRejected, match="trusted_approval_required"):
        service.apply(review, {**receipt, "approval_id": "fake"})
    altered = copy.deepcopy(review)
    altered["update"]["draft"]["next_questions"] = ["이 문장은 승인되지 않았다."]
    altered["candidate_digest"] = digest({key: altered[key] for key in ("update", "preview_id", "expires_at")})
    altered["confirmation"] = "APPROVE STRATEGY DRAFT " + altered["candidate_digest"][:12]
    with pytest.raises(StrategyDraftRejected, match="trusted_approval_required"):
        service.apply(altered, receipt)
    old = service.approvals.issue(service._envelope(review), principal=service.principal, grant=service.grant,
                                  interaction_ref="browser-review:old", approval_method="authenticated_browser_review",
                                  now=datetime.now(timezone.utc) - timedelta(seconds=30), ttl_seconds=1)
    with pytest.raises(StrategyDraftRejected, match="approval_expired"):
        service.apply(review, old)
    service.approvals.revoke(receipt["approval_id"], principal=service.principal, grant=service.grant, reason="fixture")
    with pytest.raises(StrategyDraftRejected, match="trusted_approval_required"):
        service.apply(review, receipt)
    assert not service.store.root.exists()


def test_retry_after_interrupted_store_initialization(tmp_path):
    service = _service(tmp_path)
    service.store.root.mkdir()
    service.store.path.touch(mode=0o600)
    assert service.store.read(service.principal["subject_user_id"], **ALPHA)["status"] == "not_found"
    review = service.preview(update())
    receipt = service.approve(review, interaction_ref="browser-review:retry")
    assert service.apply(review, receipt)["read_back"] == {"matches": True}
    assert service.store.path.stat().st_mode & 0o777 == 0o600


def test_same_owner_has_independent_versions_and_request_ids_per_account(tmp_path):
    service = _service(tmp_path, scopes=(ALPHA, BETA))
    owner = service.principal["subject_user_id"]
    for account, title in ((ALPHA, "첫 계좌 전략"), (BETA, "두 번째 계좌 전략")):
        assert service.store.read(owner, **account)["status"] == "not_found"
        preview = service.preview(update(account, title=title))
        receipt = service.approve(preview, interaction_ref="browser-review:" + account["account_id"])
        assert service.apply(preview, receipt)["saved"]["version"] == 1
    assert service.store.read(owner, **ALPHA)["saved"]["draft"]["title"] == "첫 계좌 전략"
    assert service.store.read(owner, **BETA)["saved"]["draft"]["title"] == "두 번째 계좌 전략"


@pytest.mark.parametrize("same_request", [True, False])
def test_concurrent_commit_serializes_request_and_version_checks(tmp_path, same_request):
    service = _service(tmp_path)
    requests = [update(), update(request="save-1" if same_request else "save-2")]
    reviews = [service.preview(request) for request in requests]
    receipts = [service.approve(review, interaction_ref="browser-review:" + str(index)) for index, review in enumerate(reviews)]
    barrier = Barrier(2)

    def commit(index):
        barrier.wait(timeout=10)
        try:
            return service.apply(reviews[index], receipts[index])["status"]
        except StrategyDraftRejected as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = set(pool.map(commit, range(2)))
    assert statuses == {"applied", "already_saved" if same_request else "strategy_draft_version_conflict"}
    owner = service.principal["subject_user_id"]
    assert service.store.read(owner, **ALPHA)["saved"]["version"] == 1
    assert service.store.read("different-owner", **ALPHA)["status"] == "not_found"
    request_id = service.store.read(owner, **ALPHA)["saved"]["request_id"]
    with pytest.raises(StrategyDraftRejected, match="request_id_conflict"):
        service.preview(update(request=request_id, title="변경된 요청"))


def test_browser_rejection_and_invalid_input_do_not_save(launcher):
    launch, auth, _, _, drafts = launcher
    with launch() as client:
        alpha = auth()
        review = _preview(client, alpha, update())
        _approve_draft(client, review, decision="reject")
        assert _apply(client, alpha, review)["isError"] is True
        assert _call(client, alpha, PREVIEW_DRAFT, {"update": {**update(), "approval": "forged"}})["isError"] is True
        assert _call(client, alpha, READ_DRAFT, {**ALPHA, "version": 1})["isError"] is True
        assert not drafts.exists()


def test_account_write_scope_must_be_subset_of_the_corresponding_read_scope():
    raw = _config().model_dump()
    raw["grants"][0]["permissions"] = [READ_PERMISSION]
    with pytest.raises(ValidationError, match="explicit portfolio/account pairs"):
        OAuthResourceConfig.model_validate(raw)
    raw["grants"][0]["strategy_draft_account_scope"] = [ALPHA]
    resource = OAuthResourceConfig.model_validate(raw)
    writes = ConfirmedWriteConfig.model_validate({
        "authelia_authz_url": "http://127.0.0.1:19091/api/authz/forward-auth",
        "grants": [{"subject": "fixture-reader", "client_id": "gemini-fixture", "browser_username": "fixture-owner",
                    "permissions": [ACTION], "portfolio_scope": [ALPHA["portfolio_id"]],
                    "strategy_draft_account_scope": [BETA], "expires_at": "2099-01-01T00:00:00Z"}],
    })
    with pytest.raises(ValueError, match="corresponding account read scope"):
        writes.validate_read_grants(resource)
