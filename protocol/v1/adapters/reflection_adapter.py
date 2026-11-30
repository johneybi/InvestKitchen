from __future__ import annotations

import operator
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable

from .common import PROTOCOL_VERSION, digest, result_envelope, timepoint


_PRE_STEPS = [
    ("situation", "지금 하려는 행동과 그 행동을 촉발한 상황을 분리해서 적는다.", ["considered_action"]),
    ("emotion", "지금 느끼는 감정과 행동 충동을 이름 붙인다.", ["emotions"]),
    ("assumption", "이 행동이 필요하다고 느끼게 하는 핵심 가정이나 자동 사고를 적는다.", ["assumptions"]),
    ("counterevidence", "그 가정과 반대되는 근거 또는 아직 확인되지 않은 사실을 찾는다.", ["counterevidence", "bias_candidates"]),
    ("wait", "지금 실행하지 않아도 되는 조건과 기다리면 확인 가능한 신호를 정한다.", ["waiting_conditions"]),
    ("conclusion", "분석을 마친 뒤 사용자가 선택한 결론을 기록한다.", ["user_conclusion"]),
]

_POST_STEPS = [
    ("action", "실제로 무엇을 했는지와 당시 의도했던 행동을 구분해 적는다.", ["considered_action"]),
    ("emotion", "결과를 안 지금의 감정과 당시 감정을 구분한다.", ["emotions"]),
    ("assumption", "당시 판단을 이끈 가정 중 무엇이 확인되거나 깨졌는지 적는다.", ["assumptions"]),
    ("process", "결과의 좋고 나쁨과 별개로 판단 과정에서 놓친 반대 근거와 편향 후보를 찾는다.", ["counterevidence", "bias_candidates"]),
    ("next", "다음에 같은 상황이 오면 기다릴 조건과 반복하거나 바꿀 규칙을 정한다.", ["waiting_conditions", "user_conclusion"]),
]


ReflectionQuoteReader = Callable[[str], dict[str, Any] | None]
_PRICE = r"[0-9]{1,12}(?:\.[0-9]{1,8})?"
_QUOTE_CONDITION = re.compile(rf"([A-Z0-9]{{6}}) 현재가 (>=|<=|>|<) ({_PRICE}) KRW")
_COMPARE = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt}
_KST = timezone(timedelta(hours=9))
# Apply the quote cache's three-second horizon to the provider observation as well.
_MAX_QUOTE_AGE = timedelta(seconds=3)


def _instant(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result if result.tzinfo is not None else None


def _check_quote_condition(
    condition: str | None,
    read_quote: ReflectionQuoteReader | None,
) -> dict[str, str] | None:
    match = _QUOTE_CONDITION.fullmatch(condition or "")
    if match is None or read_quote is None:
        return None
    symbol, comparison, threshold = match.groups()
    if Decimal(threshold) <= 0:
        return None

    try:
        result = read_quote(symbol)
    except (OSError, RuntimeError, ValueError):
        return None
    checked_at = _instant(timepoint()["value"])
    if (not isinstance(result, dict) or result.get("capability") != "market.quote"
            or result.get("authority") != "market_observation" or result.get("status") != "ok"
            or result.get("freshness") not in ("current", "cached")):
        return None
    data = result.get("data")
    if not isinstance(data, dict) or data.get("failed_symbols") or data.get("stale_symbols"):
        return None
    quotes = data.get("quotes")
    quote = quotes.get(symbol) if isinstance(quotes, dict) else None
    if not isinstance(quote, dict) or quote.get("symbol") != symbol or quote.get("currency") != "KRW":
        return None

    # Require the provider's per-symbol price timestamp. Batch as_of can fall back to retrieval time.
    observed_at = _instant(quote.get("timestamp"))
    if (observed_at is None or checked_at is None
            or not timedelta(0) <= checked_at - observed_at <= _MAX_QUOTE_AGE
            or observed_at.astimezone(_KST).date() != checked_at.astimezone(_KST).date()):
        return None
    price = str(quote.get("lastPrice", quote.get("price")))
    if not re.fullmatch(_PRICE, price) or Decimal(price) <= 0:
        return None
    return {
        "status": "confirmed" if _COMPARE[comparison](Decimal(price), Decimal(threshold)) else "not_met",
        "source_ref": f"market.quote:{symbol}",
        "observed_at": observed_at.astimezone(timezone.utc).isoformat(),
        "price": price,
    }


def _brief_pre_step(
    scenario: str,
    condition: str | None,
    trigger_reason: str | None,
    signal_status: str,
    selected_condition: str | None,
) -> tuple[str, str, list[str]]:
    if scenario == "preopen":
        return "wait", "기존 대기 조건과 확인 상태를 먼저 짧게 보여준다. 조건이 없으면 확인 가능한 기존 조건이 없다고 알린다.", []
    if selected_condition:
        return "recap", "이번 대화에서 사용자가 정한 대기·재확인 조건을 응답에 표시한다.", ["waiting_conditions"]
    if not trigger_reason:
        if not condition:
            return "check", "지금 서두르게 된 계기와 원래 기다리던 신호를 알려 주실래요?", []
        if signal_status == "unverified":
            return "check", "지금 서두르게 된 계기와 원래 기다리던 신호에서 확인한 점을 알려 주실래요?", []
        return "check", "지금 행동을 서두르게 된 계기가 무엇인가요?", []
    if not condition:
        return "check", "원래 어떤 신호를 기다리기로 했나요?", []
    if signal_status == "unverified":
        return "check", "원래 기다리던 신호에서 지금 확인한 점이 있나요?", []
    return "recap", "행동을 서두른 계기와 원래 기다린 신호의 확인 결과를 짧게 정리한다.", []


def start_reflection(
    mode: str,
    *,
    context: dict[str, Any] | None = None,
    started_at: dict[str, str] | None = None,
    brief_pre: dict[str, Any] | None = None,
    read_quote: ReflectionQuoteReader | None = None,
) -> dict[str, Any]:
    if mode not in {"pre", "post"}:
        raise ValueError("mode must be 'pre' or 'post'")
    started_at = started_at or timepoint()
    context_ref = context.get("context_id") if isinstance(context, dict) else None
    seed = {"mode": mode, "started_at": started_at, "context_ref": context_ref}
    steps = _PRE_STEPS if mode == "pre" else _POST_STEPS
    record_draft = {
        "considered_action": None,
        "emotions": [],
        "assumptions": [],
        "bias_candidates": [],
        "counterevidence": [],
        "waiting_conditions": [],
        "user_conclusion": None,
    }
    brief_result = {}
    if brief_pre is not None:
        scenario = brief_pre.get("scenario")
        if mode != "pre" or scenario not in ("preopen", "before_action"):
            raise ValueError("brief_pre requires pre mode and a supported scenario")
        condition = (brief_pre.get("original_waiting_condition") or "").strip() or None
        reason = (brief_pre.get("trigger_reason") or "").strip() or None
        selected_condition = (brief_pre.get("selected_waiting_condition") or "").strip() or None
        observation = None
        if brief_pre.get("verify_current_quote") is True:
            observation = _check_quote_condition(condition, read_quote)
        signal_status = observation["status"] if observation else "unverified"
        steps = [_brief_pre_step(scenario, condition, reason, signal_status, selected_condition)]
        seed["brief_pre"] = scenario
        record_draft["considered_action"] = (brief_pre.get("considered_action") or "").strip() or None
        if selected_condition:
            record_draft["waiting_conditions"] = [selected_condition]
        brief_result = {
            "brief_pre": {
                "scenario": scenario,
                "original_waiting_condition": condition,
                "trigger_reason": reason,
                "signal_status": signal_status,
                "signal_observation": observation,
            },
        }
    session = {
        "protocol_version": PROTOCOL_VERSION,
        "session_id": f"reflection-session:{digest(seed)[:24]}",
        "mode": mode,
        "method": {
            "method_id": "official.reflection.cbt.pre-post",
            "version": "1.0-draft",
            "framework": "CBT-informed investment decision reflection",
            "context_dependencies": [
                {"capability": "decision.history", "optional": True},
                {"capability": "portfolio.summary", "optional": True},
            ],
        },
        "started_at": started_at,
        "context_ref": context_ref,
        "steps": [
            {"step_id": step_id, "prompt": prompt, "captures": captures}
            for step_id, prompt, captures in steps
        ],
        "record_draft": record_draft,
        **brief_result,
    }
    return result_envelope(
        capability="reflection.session",
        producer="official.reflection.cbt",
        status="ok",
        data=session,
        authority="reflection_session",
        generated_at=started_at,
        freshness="current",
        source_mode="unknown" if brief_result else "local_store",
        provenance=[{
            "source_type": "reflection_method",
            "source_id": "official.reflection.cbt.pre-post@1.0-draft",
            "producer": "official.reflection.cbt",
            "producer_version": "0.1.0",
        }],
        permissions_used=["reflection.session.start" if brief_result else "reflection.write"],
    )
