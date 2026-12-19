import json
import os
from copy import deepcopy
from datetime import timedelta
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from protocol.v1.adapters import reflection_adapter
from protocol.v1.adapters.common import timepoint
from protocol.v1.runtime.private_research import (
    READ_BRIEF, READ_OBSERVATION, SCOPE_FIELD, WRITE_ACTIONS, PrivateResearchRejected, PrivateResearchService,
    PrivateResearchStore, instant,
)
from protocol.v1.security.oauth_resource import JWTTokenVerifier, OAuthResourceConfig
from protocol.v1.security.trusted_approval import TrustedApprovalStore
from protocol.v1.tests.test_mcp_confirmed_writes import _browser_form, _call
from protocol.v1.tests.test_mcp_http import HEADERS, ISSUER, RESOURCE, _gateway, _jwks, _jwt, _post, signing_key
from protocol.v1.tests.test_private_research_store import ACCOUNT, CUTOFF, DAY, NEXT, OTHER, PIN, SAVED, briefing, condition
from protocol.v1.tools.serve_research_thesis_fixture import SCOPE, create_fixture, open_session, orders_proposals, save
from protocol.v1.transport.mcp_confirmed_writes import WRITE_SCOPE, ConfirmedWriteConfig, ConfirmedWriteSurface
from protocol.v1.transport.mcp_http import check_private_research_references, create_http_app
from protocol.v1.transport.private_research_tools import APPLY_PRIVATE, CHECK_OBSERVATION, GET_BRIEFS, GET_OBSERVATIONS, PREVIEW_PRIVATE


ORIGIN = RESOURCE.removesuffix("/mcp")


@pytest.fixture(params=["approve_then_apply", "approve_and_apply"])
def history(tmp_path, signing_key, monkeypatch, request):
    cutoff = [instant(f"{DAY}T06:20:00+09:00")]
    research, thesis_app, bearer = create_fixture(tmp_path / "research.sqlite", "http://127.0.0.1:8091",
                                               clock=lambda: cutoff[0].timestamp())
    versions = list(orders_proposals())

    def save_thesis(index):
        with TestClient(thesis_app, base_url="http://127.0.0.1:8091") as web:
            csrf = open_session(web, bearer("writer"))
            save(web, *versions[index], csrf, "http://127.0.0.1:8091")

    save_thesis(0)
    cutoff[0] = SAVED
    store = PrivateResearchStore(tmp_path / "private")
    uses = []
    quote_time = [SAVED]
    accounts = [deepcopy(briefing()["record"]["context"]["observation"])]
    plans = [deepcopy(briefing()["record"]["context"]["plans"][0])]
    gateway = _gateway()

    def read_market(symbols):
        uses.extend(symbols)
        return {"capability": "market.quote", "authority": "market_observation", "status": "ok", "freshness": "current",
                "data": {"quotes": {symbol: {"symbol": symbol, "currency": "KRW", "price": 21000, "venue": "KRX",
                                            "timestamp": quote_time[0].isoformat()} for symbol in symbols}}}

    monkeypatch.setattr(gateway, "get_market_quote", read_market)
    monkeypatch.setattr(reflection_adapter, "timepoint", lambda: timepoint(cutoff[0].isoformat()))
    raw = [
        ("fixture-reader", ACCOUNT, [READ_BRIEF, READ_OBSERVATION, "knowledge.read", "market.read", "research_thesis.read"]),
        ("fixture-other", OTHER, [READ_BRIEF, READ_OBSERVATION]),
        ("fixture-observer", ACCOUNT, [READ_OBSERVATION]),
        ("fixture-public", None, ["system.capabilities.read"]),
    ]
    grants = [{"subject": subject, "client_id": "gemini-fixture", "permissions": permissions,
               "portfolio_scope": [scope["portfolio_id"]] if scope else [], SCOPE_FIELD: [scope] if scope else [],
               "research_thesis_scope_id": SCOPE if subject == "fixture-reader" else None}
              for subject, scope, permissions in raw]
    config = OAuthResourceConfig(issuer_url=ISSUER, resource_url=RESOURCE, grants=grants)
    verifier = JWTTokenVerifier(config, _jwks(signing_key))
    write_grants = [{**{key: grant[key] for key in ("subject", "client_id", "portfolio_scope", SCOPE_FIELD)},
                     "browser_username": browser, "permissions": [WRITE_ACTIONS["observation"]] if browser == "other" else list(WRITE_ACTIONS.values()),
                     "expires_at": "2099-01-01T00:00:00Z"}
                    for grant, browser in zip(grants[:2], ("owner", "other"), strict=True)]
    review_config = ConfirmedWriteConfig(authelia_authz_url="http://127.0.0.1:19091/api/authz/forward-auth", grants=write_grants, approval_mode=request.param)

    def headers(subject="fixture-reader", write=True):
        scope = "investkitchen.read" + (" " + WRITE_SCOPE if write else "")
        return {**HEADERS, "Authorization": "Bearer " + _jwt(signing_key, sub=subject, scope=scope)}

    def writer(grant):
        expiry = timepoint(grant.expires_at.isoformat())
        principal = {"subject_user_id": grant.subject, "client_id": grant.client_id, "credential_binding_id": "fixture:binding",
                     "expires_at": expiry}
        native_grant = {**principal, "grant_id": "fixture:grant", "permissions": [*grant.permissions, "operation.approve"],
                        "portfolio_scope": grant.portfolio_scope,
                        SCOPE_FIELD: [item.model_dump() for item in grant.private_research_account_scope]}
        thesis_scope = config.grant_for(*grant.identity).research_thesis_scope_id
        return PrivateResearchService(store, TrustedApprovalStore(tmp_path / grant.subject), principal, native_grant,
            check_references=lambda update: check_private_research_references(update, owner=grant.subject,
                thesis_scope=thesis_scope, research_theses=research, strategy_drafts=None), clock=lambda: cutoff[0])

    def launch():
        writes = ConfirmedWriteSurface(config, review_config, lambda _: gateway, audit_root=tmp_path / "audit",
            private_research_factory=writer, browser_identity=lambda request: request.cookies.get("fixture-session"),
            clock=lambda: cutoff[0].timestamp())
        app = create_http_app(gateway, verifier, writes=writes, private_research=store, research_theses=research)
        return TestClient(app, base_url=ORIGIN)

    return {"launch": launch, "headers": headers, "cutoff": cutoff, "store": store, "save_thesis": save_thesis,
            "uses": uses, "quote_time": quote_time, "accounts": accounts, "plans": plans, "gateway": gateway}


def _read(client, headers, name, args):
    result = _call(client, headers, name, args)
    assert not result.get("isError", False), result
    return result["structuredContent"]


def _preview(client, headers, update):
    return _read(client, headers, PREVIEW_PRIVATE, {"update": update})


def _approve(client, preview, *, decision="approve"):
    path, form = _browser_form(client, preview, "owner")
    page = client.get(path)
    assert preview["update"]["request_id"] in page.text
    form["decision"] = decision
    assert client.post(path, data={**form, "csrf": "forged"}, headers={"Origin": ORIGIN}).status_code == 403
    result = client.post(path, data=form, headers={"Origin": ORIGIN})
    assert result.status_code == 200, result.text


def _apply(client, headers, preview):
    return _call(client, headers, APPLY_PRIVATE, {key: preview[key] for key in ("preview_id", "confirmation")})


def _save(client, headers, update):
    preview = _preview(client, headers, update)
    _approve(client, preview)
    result = _apply(client, headers, preview)
    assert result["structuredContent"]["read_back"] == {"matches": True}, result
    return result["structuredContent"]["saved"]


def test_authorized_browser_save_retry_expiry_failure_and_privacy(history, monkeypatch):
    launch, headers = history["launch"], history["headers"]
    owner, other, viewer, public = (headers(subject) for subject in (
        "fixture-reader", "fixture-other", "fixture-observer", "fixture-public"))
    with launch() as client:
        preview = _preview(client, owner, condition())
        assert _apply(client, owner, preview)["isError"]
        assert _apply(client, other, preview)["isError"]
        assert not history["store"].path.exists()
        _approve(client, preview)
        saved = _apply(client, owner, preview)["structuredContent"]["saved"]
        assert saved["authority"] == "personal_observation_only" and saved["execution_authorized"] is False
        assert _apply(client, owner, preview)["isError"]
        assert _preview(client, owner, condition())["status"] == "already_saved"
        assert _call(client, owner, PREVIEW_PRIVATE, {"update": condition(threshold="30000")})["isError"]
        assert _call(client, owner, PREVIEW_PRIVATE, {"update": condition(scope=OTHER)})["isError"]
        assert _call(client, owner, GET_OBSERVATIONS, OTHER)["isError"]
        assert _call(client, other, GET_OBSERVATIONS, ACCOUNT)["isError"]
        assert _call(client, other, PREVIEW_PRIVATE, {"update": {**briefing(), **OTHER}})["isError"]
        assert _call(client, viewer, GET_BRIEFS, ACCOUNT)["isError"]
        assert _call(client, viewer, PREVIEW_PRIVATE, {"update": condition()})["isError"]
        assert _read(client, viewer, GET_OBSERVATIONS, ACCOUNT)["items"] == []
        tools = _post(client, "tools/list", headers=public).json()["result"]["tools"]
        assert {row["name"] for row in tools} == {"get_capabilities", "get_workflow_protocol"}

        rejected = _preview(client, owner, condition("rejected"))
        _approve(client, rejected, decision="reject")
        assert _apply(client, owner, rejected)["isError"]
        failure = _preview(client, owner, condition("disk-error"))
        _approve(client, failure)
        with monkeypatch.context() as fail:
            def unavailable(*args, **kwargs):
                raise OSError("synthetic disk failure")
            fail.setattr(history["store"], "_save", unavailable)
            assert _apply(client, owner, failure)["structuredContent"]["status"] == "unavailable"
        assert _read(client, owner, GET_OBSERVATIONS, {**ACCOUNT, "request_id": "disk-error"}) == {"status": "not_found"}
        assert _save(client, owner, condition("disk-error"))["request_id"] == "disk-error"

        expiring = _preview(client, owner, condition("expired"))
        _approve(client, expiring)
        history["cutoff"][0] += timedelta(minutes=6)
        assert _apply(client, owner, expiring)["isError"]
    with launch() as fresh:
        rows = _read(fresh, headers(write=False), GET_OBSERVATIONS, {**ACCOUNT, "check_on": NEXT})["items"]
        assert sorted(row["request_id"] for row in rows) == ["disk-error", "obs-1"]
        assert any(row == saved for row in rows)


def test_reflection_uses_saved_condition_and_existing_freshness(history):
    auth = history["headers"]()
    with history["launch"]() as client:
        _save(client, auth, condition())
        _save(client, auth, condition("close", kind="close_price"))
        _save(client, auth, condition("nxt", venue="NXT"))
        args = {**ACCOUNT, "request_id": "obs-1", "scenario": "before_action", "verify_current_quote": True}
        first = _read(client, auth, CHECK_OBSERVATION, args)["data"]
        assert first["brief_pre"]["signal_status"] == "confirmed" and len(first["steps"]) == 1
        assert history["uses"] == ["000001"]
        for request_id in ("close", "nxt"):
            row = _read(client, auth, CHECK_OBSERVATION, {**args, "request_id": request_id})["data"]
            assert row["brief_pre"]["signal_status"] == "unverified"
        assert _read(client, auth, CHECK_OBSERVATION, {**args, "skip": True}) == {"status": "skipped"}
        assert history["uses"] == ["000001"]
        history["quote_time"][0] = SAVED - timedelta(seconds=4)
        row = _read(client, auth, CHECK_OBSERVATION, args)["data"]
        assert row["brief_pre"]["signal_status"] == "unverified"
        assert _read(client, auth, CHECK_OBSERVATION, {**args, "verify_current_quote": False})["data"]["brief_pre"]["signal_status"] == "unverified"
        assert history["uses"] == ["000001", "000001"]


def test_pinned_briefings_refuse_late_research_and_restore_old_context(history):
    launch, headers = history["launch"], history["headers"]
    owner = headers()
    with launch() as client:
        old = [_save(client, owner, briefing(phase, phase)) for phase in ("preopen", "strategy_draft", "postclose")]
        missing = briefing(request_id="missing-observation")
        missing["record"]["context"]["observation"] = None
        missing["record"]["priorities"] = []
        assert _save(client, owner, missing)["reproduction"] == "historical_context_unavailable"
        bad = briefing(request_id="future-plan")
        bad["record"]["context"]["plans"][0]["available_at"] = SAVED.isoformat()
        assert _call(client, owner, PREVIEW_PRIVATE, {"update": bad})["isError"]
        local_path = briefing(request_id="local-path")
        local_path["record"]["notes"] = ["참조 C:/fixture/private/account.json"]
        assert _call(client, owner, PREVIEW_PRIVATE, {"update": local_path})["isError"]
        history["save_thesis"](1)
        later = briefing(request_id="v2-too-late")
        later["record"]["research"] = [{**PIN, "version": 2}]
        blocked = _call(client, owner, PREVIEW_PRIVATE, {"update": later})["structuredContent"]
        assert blocked["error_code"] == "private_research_thesis_pin_unavailable"
        history["accounts"][0]["positions"][0]["quantity"] = 99
        history["plans"][0]["version"] = "v2"
        later["record"]["as_of"] = SAVED.isoformat()
        later["record"]["edition"]["available_at"] = SAVED.isoformat()
        later["record"]["context"].update(observation=history["accounts"][0], plans=history["plans"])
        _save(client, owner, later)
    with launch() as fresh:
        for prior in old:
            exact = _read(fresh, headers(write=False), GET_BRIEFS, {**ACCOUNT, "request_id": prior["request_id"]})["saved"]
            assert exact == prior
            assert exact["record"]["context"]["observation"]["positions"][0]["quantity"] == 7
            assert exact["record"]["context"]["plans"][0]["version"] == "v1"
            assert exact["record"]["research"] == [PIN]
        assert _read(fresh, owner, "get_research_thesis", PIN)["thesis"]["version"] == 1
        assert _read(fresh, owner, "get_research_thesis", {"thesis_id": PIN["thesis_id"]})["thesis"]["version"] == 2


def test_briefing_can_pin_an_approved_draft_version_within_its_own_account(tmp_path):
    from protocol.v1.tests.test_strategy_draft import _service, update

    drafts = _service(tmp_path)
    review = drafts.preview(update())
    receipt = drafts.approve(review, interaction_ref="synthetic-t26-review")
    saved = drafts.apply(review, receipt)["saved"]
    linked = briefing("strategy_draft", "linked-draft")
    linked["record"].update(research=[], draft={"topic_id": saved["topic_id"], "version": saved["version"]})
    args = {"owner": "fixture-owner", "thesis_scope": None, "research_theses": None, "strategy_drafts": drafts.store}
    with pytest.raises(PrivateResearchRejected, match="draft_pin_unavailable"):
        check_private_research_references(linked, **args)
    linked["record"]["as_of"] = saved["saved_at"]["value"]
    check_private_research_references(linked, **args)
    with pytest.raises(PrivateResearchRejected, match="draft_pin_unavailable"):
        check_private_research_references({**linked, **OTHER}, **args)


@pytest.mark.skipif(not os.environ.get("T09_ANALYST_ROOT"), reason="set T09_ANALYST_ROOT for cross-repository replay")
def test_analyst_replays_next_session_through_the_http_contract(history, tmp_path, monkeypatch):
    scripts = Path(os.environ["T09_ANALYST_ROOT"]) / "skills/draft-hachangwan-premarket/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    from private_research_workflow import before_action, briefing_preview, discord_market_payload, observation_preview, restore_private_session
    from replay_market_day import ReplayArchive
    from test_replay_market_day import BASE, CLOSE, CORRECTION, LAST, OFF_LIST, first_phases, close_packet, private_packet, wires

    from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
    from protocol.v1.session_authority import SessionAuthorityProducer
    from protocol.v1.tests.test_knowledge_search_history import _append, _claim, _evidence, _gateway as knowledge_gateway
    from protocol.v1.tests.test_session_authority import _brief

    archive_path = tmp_path / "public.sqlite"
    archive = ReplayArchive(archive_path)
    first_phases(archive, wires())
    archive.add(close_packet())
    archive.add(close_packet(corrected=True))
    public_bytes = archive_path.read_bytes()
    seal = _brief()
    seal["applicable_session_date"] = DAY
    seal["source_documents"][0]["applicable_session_date"] = DAY
    publisher = SessionAuthorityProducer(DAY)
    sealed_at = instant(CUTOFF).strftime("%Y-%m-%dT%H:%M:%SZ")
    event = publisher.append_brief(seal, occurred_at=sealed_at)
    exchange = tmp_path / "exchange"
    publisher.publish_exchange(exchange, published_at=sealed_at)
    sealed_files = {path: path.read_bytes() for path in exchange.rglob("*") if path.is_file()}
    as_of = f"{NEXT}T08:00:00+09:00"
    before_discord = discord_market_payload(archive, next_trade_date=NEXT, as_of=as_of)
    native = NativeKnowledgeStore(tmp_path / "knowledge")
    effective = timepoint(f"{DAY}T06:30:00+09:00")
    span = {"effective_at": effective, "valid_until": timepoint(f"{NEXT}T09:30:00+09:00")}
    related = _claim("private-cooling", "냉각 관찰", subject_refs=[OFF_LIST], **span)
    other = _claim("private-unrelated", "냉 냉 냉", subject_refs=["KRX:009998"], **span)
    late = _claim("private-late-correction", "냉 정정", subject_refs=[OFF_LIST], **span)
    _append(native, "same-day", f"{DAY}T06:50:00+09:00", [related, other], [
        _evidence(claim, published_at=effective, retrieved_at=effective, recorded_at=effective) for claim in (related, other)])
    future = timepoint(f"{DAY}T16:10:00+09:00")
    _append(native, "late", f"{DAY}T06:59:00+09:00", [late],
            [_evidence(late, published_at=future, retrieved_at=future, recorded_at=future)])
    search = knowledge_gateway(native)
    history["gateway"].handlers["knowledge.search"] = lambda args: search.search_knowledge(**args)

    packet = private_packet()
    packet.update(ACCOUNT)
    packet["snapshot"]["portfolio_id"] = ACCOUNT["portfolio_id"]
    selected, different = packet["snapshot"]["accounts"]
    selected.update(account_id=ACCOUNT["account_id"], provider_session="SYNTHETIC-CREDENTIAL-CANARY")
    selected["plan"]["version"] = "v1"
    different["account_id"] = OTHER["account_id"]
    owner = history["headers"]()
    with history["launch"]() as client:
        lookup = lambda name, arguments: _read(client, owner, name, arguments)
        for phase, edition_id in (("preopen", BASE), ("strategy_draft", LAST), ("postclose", CLOSE)):
            request = briefing_preview(archive, packet, phase=phase, edition_id=edition_id, request_id=phase,
                                       research=[PIN], notes=["SYNTHETIC-PRIVATE-CANARY"], call=lookup)
            _save(client, owner, request["arguments"]["update"])
        observation = observation_preview(archive, ACCOUNT, "personal-observation", {
            "condition_id": "check:a-turnover", "kind": "traded_value", "symbol": "000002", "market": "KR",
            "venue": "KRX", "currency": "KRW", "threshold": "300000000", "comparator": ">=", "check_on": NEXT,
            "reference_edition_id": CLOSE, "research": PIN,
        })
        _save(client, owner, observation["arguments"]["update"])
    history["cutoff"][0] = instant(f"{NEXT}T08:20:00+09:00")
    history["save_thesis"](1)
    selected["positions"][0]["quantity"] = 99
    selected["plan"]["version"] = "v2"
    fresh_archive = ReplayArchive(archive_path)
    with history["launch"]() as fresh:
        lookup = lambda name, arguments: _read(fresh, history["headers"](write=False), name, arguments)
        restored = restore_private_session(fresh_archive, lookup, **ACCOUNT, next_trade_date=NEXT, as_of=as_of)
        assert restored["market"]["postclose_edition_id"] == CLOSE
        assert restored["market"]["pending"][0]["condition_id"] == "check:a-turnover"
        assert len(restored["briefings"]) == 3 and all(row["edition_status"] == "pinned" for row in restored["briefings"])
        close = next(row["record"] for row in restored["briefings"] if row["record"]["phase"] == "postclose")
        assert close["priorities"][0]["instrument_id"] == OFF_LIST
        assert close["context"]["plans"][0]["version"] == "v1"
        assert close["context"]["observation"]["positions"][0]["quantity"] == 2
        assert [row["claim_id"] for row in close["knowledge"]] == [related["claim_id"]]
        assert restored["research"][0]["edition"]["thesis"]["version"] == 1
        assert restored["conditions"][0]["record"]["reference_edition_id"] == CLOSE
        assert before_action(lookup, ACCOUNT, "personal-observation", verify_current_quote=True)["data"]["brief_pre"]["signal_status"] == "unverified"
        assert before_action(lookup, ACCOUNT, "personal-observation", skip=True) == {"status": "skipped"}
        assert not history["uses"]
        corrected = restore_private_session(fresh_archive, lookup, **ACCOUNT, next_trade_date=NEXT,
                                             as_of=f"{NEXT}T08:20:00+09:00")
        assert corrected["market"]["postclose_edition_id"] == CORRECTION
        assert corrected["conditions"] == restored["conditions"] and corrected["briefings"] == restored["briefings"]
        assert _call(fresh, history["headers"]("fixture-other"), GET_BRIEFS, ACCOUNT)["isError"]
        assert _read(fresh, history["headers"]("fixture-other"), GET_BRIEFS, OTHER)["items"] == []
    assert b"SYNTHETIC-CREDENTIAL-CANARY" not in history["store"].path.read_bytes()
    assert archive_path.read_bytes() == public_bytes
    assert event.manifest["producer_id"] == "investkitchen"
    assert {path: path.read_bytes() for path in exchange.rglob("*") if path.is_file()} == sealed_files
    assert discord_market_payload(fresh_archive, next_trade_date=NEXT, as_of=as_of) == before_discord
    for canary in ("SYNTHETIC-PRIVATE-CANARY", selected["observation_id"], OFF_LIST, ACCOUNT["account_id"]):
        assert canary.encode() not in public_bytes and canary not in json.dumps(before_discord)
