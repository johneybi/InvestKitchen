from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
import os
import stat

import pytest

from protocol.v1.runtime.research_dispatch import DispatchDenied, Request, ResearchDispatch


@pytest.fixture
def dispatch(tmp_path):
    request = Request("synthetic:req", "synthetic:alice", "synthetic:irp", "synthetic:issuer", "long_term",
                      "2026-02-01T10:00:00+09:00", "9" * 64, "thesis:v1", "test-approval",
                      "2026-02-01T13:00:00+09:00")
    state = {"now": "2026-02-01T10:01:00+09:00", "edition": request.edition, "approval": request.fingerprint,
             "worker": True, "account": request.account_id}

    def authorize(action, actor, candidate, now):
        if action == "read":
            return actor == request.owner_id and candidate.account_id == state["account"]
        actor_allowed = actor == request.owner_id if action == "submit" else actor == "synthetic:windows" and state["worker"]
        return (actor_allowed and candidate.edition == state["edition"]
                and candidate.account_id == state["account"] and candidate.fingerprint == state["approval"])

    def verify_result(request, receipt):
        return receipt.get("run_verified") is True

    return request, state, lambda: ResearchDispatch(tmp_path / "t10.sqlite", authorize, verify_result, lambda: state["now"])


def test_windows_resumes_once_then_reads_after_lost_response(dispatch):
    request, _, store = dispatch
    dispatch_store = store()
    assert dispatch_store.submit(request.owner_id, request) == "queued"
    if os.name == "posix":
        assert stat.S_IMODE(dispatch_store.database.stat().st_mode) == 0o600
    with ThreadPoolExecutor(max_workers=6) as workers:
        results = list(workers.map(lambda _: store().resume("synthetic:windows", request), range(6)))
    claims = [row["reservation"] for row in results if row["state"] == "claimed"]
    assert len(claims) == 1
    assert sum(row["state"] == "running" for row in results) == 5
    assert store().read(request.owner_id, request) == {"state": "running", "result": None}
    receipt = {"run_verified": True, "identity": {key: getattr(request, key) for key in
                             ("request_id", "subject_id", "horizon", "as_of", "input_sha256")}}
    with pytest.raises(DispatchDenied):
        store().complete("synthetic:windows", request, claims[0], {**receipt, "run_verified": False})
    store().complete("synthetic:windows", request, claims[0], receipt)
    store().complete("synthetic:windows", request, claims[0], receipt)
    assert store().resume("synthetic:windows", request) == {"state": "completed"}
    assert store().read(request.owner_id, request)["result"] == receipt
    with pytest.raises(DispatchDenied):
        store().complete("synthetic:windows", request, claims[0], {**receipt, "changed": True})
    with pytest.raises(DispatchDenied):
        store().read("synthetic:bob", request)


@pytest.mark.parametrize("change", [
    {"now": "2026-02-01T13:00:00+09:00"}, {"edition": "thesis:v2"}, {"worker": False},
    {"approval": None}, {"account": "synthetic:other-account"},
])
def test_resume_rechecks_expiry_edition_entitlement_revocation_and_account(dispatch, change):
    request, state, store = dispatch
    assert store().submit(request.owner_id, request) == "queued"
    state.update(change)
    with pytest.raises(DispatchDenied):
        store().resume("synthetic:windows", request)


def test_request_id_binds_exact_scope_and_hash(dispatch):
    request, state, store = dispatch
    store().submit(request.owner_id, request)
    tampered = replace(request, input_sha256="0" * 64)
    state["approval"] = tampered.fingerprint
    with pytest.raises(DispatchDenied):
        store().resume("synthetic:windows", tampered)
    with pytest.raises(DispatchDenied):
        store().submit(request.owner_id, tampered)


def test_submit_requires_explicit_approval(dispatch):
    request, state, store = dispatch
    state["approval"] = None
    with pytest.raises(DispatchDenied):
        store().submit(request.owner_id, request)
    state["approval"] = request.fingerprint
    with pytest.raises(DispatchDenied):
        store().resume("synthetic:windows", request)


def test_local_windows_dispatch_runs_and_restores_real_deep_receipt(tmp_path, monkeypatch):
    scripts = os.environ.get("INVEST_TEST_ANALYST_SCRIPTS")
    if not scripts:
        pytest.skip("Set INVEST_TEST_ANALYST_SCRIPTS to the local Analyst scripts directory")
    monkeypatch.syspath_prepend(scripts)
    from analysis_method_application import digest
    from deep_review import freeze_input, replay, run
    from deep_review_experiment import conflict_packet
    from research_thesis_compare import instant

    packet = conflict_packet()
    sealed, _, _ = freeze_input(packet)
    identity = sealed["request"]
    cutoff = instant(identity["as_of"])
    request = Request(**{field: identity[field] for field in ("request_id", "subject_id", "horizon", "as_of")},
                      owner_id="alice", account_id="synthetic:one", input_sha256=digest(sealed), edition="test:v1",
                      approval_id="local-test", expires_at=(cutoff + timedelta(hours=1)).isoformat())
    actors = {"submit": "alice", "read": "alice", "resume": "windows", "complete": "windows"}

    def reopen():
        return ResearchDispatch(tmp_path / "deep.sqlite",
            lambda action, actor, candidate, now: actor == actors[action] and candidate == request,
            lambda approved, result: replay(result) == result,
            lambda: (cutoff + timedelta(minutes=1)).isoformat())

    reopen().submit("alice", request)
    executions = 0
    for _ in range(2):
        result = reopen().resume("windows", request)
        if result["state"] == "claimed":
            executions += 1
            reopen().complete("windows", request, result["reservation"], run(packet))
    result = reopen().read("alice", request)
    assert result["state"] == "completed"
    assert result["result"]["stages"]["debate"]["rounds"] == 1
    assert executions == 1
    with pytest.raises(DispatchDenied):
        reopen().read("alice", replace(request, account_id="synthetic:two"))
