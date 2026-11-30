from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from protocol.v1.adapters import reflection_adapter
from protocol.v1.adapters.common import timepoint
from protocol.v1.adapters.gateway_facade import ReadOnlyGatewayFacade
from protocol.v1.adapters.market_legacy import adapt_market_result
from protocol.v1.tests.fixture_handlers import synthetic_handlers
from protocol.v1.transport.mcp_stdio import MCP_PROTOCOL_VERSION, TradeMindMCPServer, serve_lines


ROOT = Path(__file__).resolve().parents[3]
REQUESTED_AT = "2026-09-17T12:00:00+09:00"
FRESH_TRADE = "2026-09-17T02:59:57Z"
CONDITION = "005930 현재가 >= 81000 KRW"


def _server(handler, **options):
    gateway = ReadOnlyGatewayFacade(
        workspace=ROOT,
        manifest=ROOT / "protocol/v1/fixtures/full-reference.instance.json",
        handlers=synthetic_handlers(market_handlers={"market.quote": handler}),
    )
    return TradeMindMCPServer(gateway, **options)


def _request_line(*, condition=CONDITION, scenario="before_action", verify=True):
    request = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {
            "_meta": {"io.modelcontextprotocol/protocolVersion": MCP_PROTOCOL_VERSION,
                      "io.modelcontextprotocol/clientCapabilities": {}},
            "name": "start_reflection",
            "arguments": {"mode": "pre", "brief_pre": {
                "scenario": scenario, "original_waiting_condition": condition,
                "trigger_reason": "가격 상승", "verify_current_quote": verify,
                "signal_observation": {"status": "confirmed", "source_ref": "caller:untrusted",
                                       "condition": condition, "observed_at": REQUESTED_AT},
            }},
        },
    }
    return json.dumps(request) + "\n"


def _session(line):
    result = json.loads(line)["result"]
    assert result["isError"] is False
    return result["structuredContent"]["data"]


def _reflection(server, **parameters):
    output = io.StringIO()
    assert serve_lines(server, io.StringIO(_request_line(**parameters)), output) == 0
    return _session(output.getvalue())


def _quote(*, stamp=FRESH_TRADE, price="81000", symbol="005930", currency="KRW", quote_status="available"):
    return adapt_market_result({
        "as_of": REQUESTED_AT, "retrieved_at": REQUESTED_AT,
        "quotes": {"005930": {"symbol": symbol, "currency": currency, "timestamp": stamp, "lastPrice": price}},
        "components": {"quotes": {"status": quote_status}},
    }, capability="market.quote", source_mode="fixture")


@pytest.fixture(autouse=True)
def fixed_time(monkeypatch):
    monkeypatch.setattr(reflection_adapter, "timepoint", lambda: timepoint(REQUESTED_AT))


@pytest.mark.parametrize(("scenario", "price", "status", "step"), [
    ("before_action", "81000", "confirmed", "recap"),
    ("before_action", "80999", "not_met", "recap"),
    ("preopen", "81001", "confirmed", "wait"),
])
def test_stdio_short_pre_compares_a_fresh_authorized_quote(scenario, price, status, step):
    def quote(payload):
        assert payload == {"symbols": ["005930"]}
        return _quote(price=price)

    session = _reflection(_server(quote), scenario=scenario)
    assert session["brief_pre"]["signal_status"] == status
    assert session["brief_pre"]["signal_observation"] == {
        "status": status, "source_ref": "market.quote:005930", "price": price,
        "observed_at": "2026-09-17T02:59:57+00:00",
    }
    assert [entry["step_id"] for entry in session["steps"]] == [step]


@pytest.mark.parametrize("quote_fields", [
    pytest.param({"stamp": "2026-09-16T15:30:00+09:00"}, id="previous-close"),
    pytest.param({"stamp": "2026-09-17T11:59:56+09:00"}, id="old-same-day"),
    pytest.param({"stamp": "2026-09-17T03:00:01Z"}, id="future"),
    pytest.param({"stamp": None}, id="missing-trade-timestamp"),
    pytest.param({"stamp": "2026-09-17T12:00:00"}, id="missing-offset"),
    pytest.param({"quote_status": "stale"}, id="provider-stale"),
    pytest.param({"quote_status": "partial"}, id="provider-partial"),
    pytest.param({"symbol": "000660"}, id="wrong-instrument"),
    pytest.param({"currency": "USD"}, id="wrong-currency"),
    pytest.param({"price": None}, id="missing-price"),
])
def test_stdio_short_pre_leaves_unqualified_quotes_unverified(quote_fields):
    session = _reflection(_server(lambda _: _quote(**quote_fields)))
    assert session["brief_pre"]["signal_status"] == "unverified"
    assert session["brief_pre"]["signal_observation"] is None
    assert len(session["steps"]) == 1 and session["steps"][0]["prompt"].count("?") == 1


@pytest.mark.parametrize(("stamp", "status"), [
    pytest.param("2026-09-17T12:00:07+09:00", "confirmed", id="trade-arrived-during-read"),
    pytest.param("2026-09-17T11:59:59+09:00", "unverified", id="trade-expired-during-read"),
    pytest.param("2026-09-17T12:00:09+09:00", "unverified", id="future-after-read"),
])
def test_stdio_short_pre_checks_time_after_the_quote_read(monkeypatch, stamp, status):
    server_time = REQUESTED_AT
    monkeypatch.setattr(reflection_adapter, "timepoint", lambda: timepoint(server_time))

    def delayed_quote(_):
        nonlocal server_time
        server_time = "2026-09-17T12:00:08+09:00"
        return _quote(stamp=stamp)

    session = _reflection(_server(delayed_quote))
    assert session["started_at"] == timepoint(REQUESTED_AT)
    assert session["brief_pre"]["signal_status"] == status
    assert (session["brief_pre"]["signal_observation"] is None) == (status == "unverified")


def test_stdio_short_pre_does_not_reuse_a_previous_seoul_date_within_the_age_limit(monkeypatch):
    monkeypatch.setattr(reflection_adapter, "timepoint", lambda: timepoint("2026-09-17T00:00:01+09:00"))
    session = _reflection(_server(lambda _: _quote(stamp="2026-09-16T23:59:59+09:00")))
    assert session["brief_pre"]["signal_status"] == "unverified"


@pytest.mark.parametrize("server_options", [
    {"visibility_filter": lambda names, _: names - {"get_market_quote"}},
    {"tool_authorizer": lambda name, args, _: name != "get_market_quote" or args != {"symbols": ["005930"]}},
])
def test_stdio_short_pre_keeps_quote_visibility_and_authorization(server_options):
    def denied(_):
        pytest.fail("a hidden or denied quote must not be fetched")

    assert _reflection(_server(denied, **server_options))["brief_pre"]["signal_status"] == "unverified"


def test_stdio_short_pre_leaves_lookup_failure_unverified():
    def unreachable(_):
        raise OSError("synthetic source unavailable")

    assert _reflection(_server(unreachable))["brief_pre"]["signal_status"] == "unverified"


def test_stdio_short_pre_does_not_use_a_quote_to_verify_a_different_condition():
    def unrelated(_):
        pytest.fail("a price threshold cannot confirm a close or a compound condition")

    server = _server(unrelated)
    for condition in ("005930 종가 >= 81000 KRW", CONDITION + " 및 거래대금 증가"):
        assert _reflection(server, condition=condition)["brief_pre"]["signal_status"] == "unverified"
    assert _reflection(server, verify=False)["brief_pre"]["signal_status"] == "unverified"


def test_short_pre_through_the_mcp_process_and_quote_provider_subprocess(tmp_path):
    worker = tmp_path / "protocol/v1/providers/toss_readonly_worker.py"
    worker.parent.mkdir(parents=True)
    worker.write_text(
        "import json, sys\n"
        "assert json.load(sys.stdin) == {'capability': 'market.quote', 'input': {'symbols': ['005930']}}\n"
        f"print({json.dumps(_quote())!r})\n",
        encoding="utf-8",
    )
    fixture_secret = tmp_path / "unused-fixture-secret.json"
    fixture_secret.write_text("{}", encoding="utf-8")
    entrypoint = (
        "from protocol.v1.adapters import reflection_adapter\n"
        "from protocol.v1.adapters.common import timepoint\n"
        f"reflection_adapter.timepoint = lambda: timepoint({REQUESTED_AT!r})\n"
        "from protocol.v1.transport.mcp_stdio import main\n"
        "raise SystemExit(main())\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", entrypoint, "--runtime-root", str(tmp_path),
         "--market-provider", "toss-native-subprocess", "--market-secret-file", str(fixture_secret)],
        input=_request_line(), cwd=ROOT, encoding="utf-8", capture_output=True, check=True, timeout=15,
    )
    assert result.stderr == ""
    session = _session(result.stdout)
    assert session["brief_pre"]["signal_status"] == "confirmed"
    assert session["brief_pre"]["signal_observation"]["source_ref"] == "market.quote:005930"
