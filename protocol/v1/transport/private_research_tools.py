"""MCP contracts for private research and saved-condition brief PRE."""
from __future__ import annotations

from protocol.v1.adapters.reflection_adapter import start_reflection
from protocol.v1.runtime.private_research import ACCOUNT, READ_BRIEF, READ_FIELDS, READ_OBSERVATION, UPDATE_SCHEMA, object_schema


GET_BRIEFS = "get_private_strategy_briefings"
GET_OBSERVATIONS = "get_personal_observation_conditions"
CHECK_OBSERVATION = "check_personal_observation_pre"
PREVIEW_PRIVATE = "preview_private_research_save"
APPLY_PRIVATE = "apply_private_research_save"
PRIVATE_READ_PERMISSIONS = {GET_BRIEFS: READ_BRIEF, GET_OBSERVATIONS: READ_OBSERVATION, CHECK_OBSERVATION: READ_OBSERVATION}

PRIVATE_READ_TOOLS = {
    GET_BRIEFS: {
        "description": "Read approved, immutable briefing context and exact research pins for one authorized account. "
                       "Use the trade date for that session or request_id for exact read-back.",
        "inputSchema": object_schema({**READ_FIELDS, "trade_date": {"type": "string"}}, ACCOUNT),
    },
    GET_OBSERVATIONS: {
        "description": "Restore approved personal observation conditions for one authorized account. "
                       "Use check_on for the next trading date or request_id for exact read-back.",
        "inputSchema": object_schema({**READ_FIELDS, "check_on": {"type": "string"}}, ACCOUNT),
    },
    CHECK_OBSERVATION: {
        "description": "Run brief PRE with a saved condition. Explicitly request a fresh KRX/KRW last price check. "
                       "Other observations remain unverified. Skip returns immediately.",
        "inputSchema": object_schema({**ACCOUNT, "request_id": READ_FIELDS["request_id"],
                                      "scenario": {"enum": ["preopen", "before_action"]},
                                      "verify_current_quote": {"type": "boolean"}, "skip": {"type": "boolean"},
                                      "trigger_reason": {"type": "string", "maxLength": 600}},
                                     (*ACCOUNT, "request_id", "scenario")),
    },
}

PRIVATE_WRITE_TOOLS = {
    PREVIEW_PRIVATE: {
        "description": "Preview one account's pinned briefing or structured observation for explicit user approval. "
                       "Reuse request_id after uncertain delivery. The record has no execution authority.",
        "inputSchema": object_schema({"update": UPDATE_SCHEMA}),
    },
    APPLY_PRIVATE: {
        "description": "Apply the exact authenticated browser review and read back the private record.",
        "inputSchema": object_schema({
            "preview_id": {"type": "string", "pattern": "^private-research-preview:[0-9a-f]{32}$"},
            "confirmation": {"type": "string", "pattern": "^APPROVE PRIVATE RESEARCH [0-9a-f]{12}$"},
        }),
    },
}


def check_observation_pre(record, *, scenario, verify_current_quote=False, trigger_reason=None, read_quote=None):
    threshold = f'{record["comparator"]} {record["threshold"]} {record["currency"]}'
    labels = {"last_price": "현재가", "close_price": "종가", "traded_value": "거래대금"}
    condition = f'{record["symbol"]} {labels[record["kind"]]} {threshold}'
    supported = (record["kind"], record["market"], record["venue"], record["currency"]) == ("last_price", "KR", "KRX", "KRW")

    def same_venue_quote(symbol):
        result = read_quote(symbol)
        data = result.get("data") if isinstance(result, dict) else None
        quotes = data.get("quotes") if isinstance(data, dict) else None
        quote = quotes.get(symbol) if isinstance(quotes, dict) else None
        return result if isinstance(quote, dict) and quote.get("venue") == record["venue"] else None

    return start_reflection("pre", brief_pre={"scenario": scenario, "original_waiting_condition": condition,
                                               "trigger_reason": trigger_reason,
                                               "verify_current_quote": verify_current_quote and supported},
                            read_quote=same_venue_quote if read_quote is not None else None)
