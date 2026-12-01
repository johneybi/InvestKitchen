from pathlib import Path

from protocol.v1.runtime.native_knowledge_store import NativeKnowledgeStore
from protocol.v1.runtime.native_write_store import NativeWriteStore
from protocol.v1.runtime.reference_composition import build_reference_gateway
from protocol.v1.security.trusted_approval import TrustedApprovalStore
from protocol.v1.session_authority import SessionAuthorityProducer
from protocol.v1.tests.test_mcp_write_surface import PROTOCOL, ROOT, _call, _grant, _principal, _request as rpc
from protocol.v1.tests.test_monitor_registry import _price_monitor
from protocol.v1.tests.test_session_materializer import SESSION, _append_generation, _claim, _evidence, _request
from protocol.v1.transport.mcp_stdio import TradeMindMCPServer


def test_core_host_tools_persist_through_read_only_return(tmp_path: Path, monkeypatch) -> None:
    native = tmp_path / "native"
    advisory = tmp_path / "advisory"
    approvals = tmp_path / "approvals"
    exchange = tmp_path / "neutral"
    exchange.mkdir()
    knowledge = NativeKnowledgeStore(native)
    evidence = _evidence("evidence:synthetic")
    _append_generation(knowledge, _request(
        "knowledge-generation:synthetic",
        claims=[_claim("claim:synthetic", evidence["evidence_id"], subjects=["asset:005930"],
                       statement="Synthetic conditional market context.")],
        evidence=[evidence],
    ))
    knowledge.read_journal()
    NativeWriteStore(native).read_journal()
    grant = _grant()
    grant["permissions"] = ["monitor.update", "session.materialize", "operation.approve"]
    config = dict(runtime_root=ROOT, manifest=PROTOCOL / "fixtures" / "full-reference.instance.json",
                  native_store_root=native, advisory_state_root=advisory)
    write = dict(config, session_exchange_root=exchange, approval_store_root=approvals, write_principal=_principal())
    forward = TradeMindMCPServer(build_reference_gateway(**write, write_grant=grant))

    def call(server, name, arguments):
        return _call(server, name, arguments, request_id=name)

    def tool_names(server):
        return {row["name"] for row in server.handle_request(rpc("tools/list", request_id="list"))["result"]["tools"]}

    granted = {"preview_monitor_update", "apply_monitor_update",
               "preview_session_materialization", "apply_session_materialization"}
    assert granted <= tool_names(forward)
    assert not {"apply_portfolio_update", "apply_plan_update", "apply_knowledge_update"} & tool_names(forward)
    preview_only = dict(grant, permissions=["monitor.update"])
    limited = TradeMindMCPServer(build_reference_gateway(**write, write_grant=preview_only))
    assert (granted & tool_names(limited)) == {"preview_monitor_update"}
    assert not granted & tool_names(TradeMindMCPServer(build_reference_gateway(**write, write_grant=_grant())))

    monitor_request = {"update": {"action": "upsert", "monitor": _price_monitor(title="Synthetic price monitor")}}
    preview = call(forward, "preview_monitor_update", monitor_request)
    rejected = call(forward, "apply_monitor_update", {"preview_id": preview["preview_id"], "confirmation": "wrong"})
    assert rejected["error_code"] == "confirmation_mismatch"
    assert call(forward, "list_monitors", {})["count"] == 0
    with monkeypatch.context() as patch:
        patch.setattr(TrustedApprovalStore, "verify", lambda *args: {"verified": False})
        rejected = call(forward, "apply_monitor_update", {
            key: preview[key] for key in ("preview_id", "confirmation")
        })
        assert rejected["error_code"] == "trusted_approval_required"
        assert call(forward, "list_monitors", {})["count"] == 0

    for prefix, request in (("monitor_update", monitor_request), ("session_materialization", {"session_date": SESSION})):
        preview = call(forward, "preview_" + prefix, request)
        if prefix == "session_materialization":
            rejected = call(forward, "apply_" + prefix, {"preview_id": preview["preview_id"], "confirmation": "wrong"})
            assert rejected["error_code"] == "confirmation_mismatch"
            assert call(forward, "preview_" + prefix, request) == preview
        bound = {key: preview[key] for key in ("preview_id", "confirmation")}
        assert call(forward, "apply_" + prefix, bound)["status"] == "applied"
        assert call(forward, "apply_" + prefix, bound)["error_code"] == "preview_replayed"

    files = {path: path.read_bytes() for path in exchange.rglob("*") if path.is_file()}
    authority = SessionAuthorityProducer.from_exchange(exchange, SESSION)
    assert authority.events
    rollback = TradeMindMCPServer(build_reference_gateway(**config, read_only_stores=True))
    assert not granted & tool_names(rollback)
    assert call(rollback, "list_monitors", {})["count"] == 1
    assert {path: path.read_bytes() for path in exchange.rglob("*") if path.is_file()} == files
    fresh = TradeMindMCPServer(build_reference_gateway(**write, write_grant=grant))
    assert call(fresh, "preview_session_materialization", {"session_date": SESSION})["status"] == "already_current"
    assert call(fresh, "list_monitors", {}) == call(rollback, "list_monitors", {})
    journal = TrustedApprovalStore(approvals).read_journal()
    assert [row["approval"]["target"] for row in journal[-2:]] == [
        {"monitor_id": call(fresh, "list_monitors", {})["monitors"][0]["monitor_id"]}, {"session_date": SESSION},
    ]
