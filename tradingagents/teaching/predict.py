"""Predict, then reveal: collect the student's call before the run, compare it with the desk after."""

import json
import re
from dataclasses import dataclass

CALLS = ("BUY", "HOLD", "SELL")
STANCES = ("SUPPORTS", "CONTRADICTS")

# Analyst name -> key in the graph's final state.
REPORTS = {
    "market": "market_report",
    "sentiment": "sentiment_report",
    "news": "news_report",
    "fundamentals": "fundamentals_report",
}

# Keeps the comparison call cheap: each report is cut to this many characters.
MAX_REPORT_CHARS = 6000


@dataclass
class Prediction:
    call: str
    reason: str


def parse_call(text: str) -> str | None:
    """'buy', ' Sell ', '**HOLD**' -> 'BUY' / 'SELL' / 'HOLD'. Anything else -> None."""
    m = re.fullmatch(r"[\s*#_`]*(buy|hold|sell)[\s*_`.!]*", text or "", re.IGNORECASE)
    return m.group(1).upper() if m else None


# The Portfolio Manager rates on a 5-tier scale. For the student's BUY / HOLD / SELL
# comparison a lean counts in its direction; REVIEW (no readable rating) is no call.
RATING_TO_CALL = {
    "buy": "BUY",
    "overweight": "BUY",
    "hold": "HOLD",
    "underweight": "SELL",
    "sell": "SELL",
}


def rating_call(rating: str | None) -> str | None:
    """'Buy' / 'Overweight' -> 'BUY', 'Hold' -> 'HOLD', 'Underweight' / 'Sell' -> 'SELL'. Else None."""
    return RATING_TO_CALL.get(str(rating or "").strip().strip("*").lower())


def desk_decision(signal: str, final_trade_decision: str) -> str | None:
    """The agents' BUY/HOLD/SELL. Uses the rating (or a bare call), then the PM's own wording. None if unclear."""
    call = rating_call(signal) or parse_call(signal)
    if call:
        return call
    found = {
        m.upper()
        for m in re.findall(
            r"FINAL TRANSACTION PROPOSAL:\s*\**\s*(BUY|HOLD|SELL)", final_trade_decision or "", re.IGNORECASE
        )
    }
    return found.pop() if len(found) == 1 else None


def ask_prediction(ticker: str, input_fn=input, print_fn=print) -> Prediction:
    """Ask the student for a call and a one-sentence reason, re-asking until both are valid."""
    print_fn(f"\nBefore the agents look at {ticker}, make your own call.")
    while True:
        call = parse_call(input_fn("Your call (BUY / HOLD / SELL): "))
        if call:
            break
        print_fn("Please type BUY, HOLD, or SELL.")
    while True:
        reason = " ".join(input_fn("In one sentence, why? ").split())
        if len(reason) >= 5:
            break
        print_fn("Give at least a short sentence, so the desk has something to check.")
    return Prediction(call, reason)


def _build_messages(ticker, trade_date, prediction, decision, final_state):
    reports = []
    for name, key in REPORTS.items():
        text = (final_state.get(key) or "").strip()
        if text:
            reports.append(f"=== {name} report ===\n{text[:MAX_REPORT_CHARS]}")
    analysts = [name for name, key in REPORTS.items() if (final_state.get(key) or "").strip()]
    system = (
        "You are a patient teacher helping a college freshman who is new to investing. "
        "Write in plain language with no jargon; if you must use a term, explain it in a few words. "
        "Reply with ONLY a JSON object, no other text, in exactly this shape:\n"
        '{"reports": [{"analyst": "<name>", "stance": "SUPPORTS" or "CONTRADICTS", '
        '"key_point": "<one sentence: the most important point from that report>"}], '
        '"tip": "<one sentence: what the student should look at next time>"}\n'
        f"Include one entry for each of these analysts, in this order: {', '.join(analysts)}. "
        "stance says whether that report supports or contradicts the student's REASON (not just their call). "
        "If a report is mixed, pick the side it leans toward."
    )
    human = (
        f"Stock: {ticker}, date: {trade_date}\n"
        f"Student's call: {prediction.call}\n"
        f"Student's reason: {prediction.reason}\n"
        f"The trading desk's final decision: {decision or 'unclear'}\n\n" + "\n\n".join(reports)
    )
    return [("system", system), ("human", human)]


def _reply_text(message) -> str:
    text = getattr(message, "text", "")
    return text() if callable(text) else str(text or message.content)


def parse_comparison(raw: str, analysts: list[str]) -> dict:
    """Read the model's JSON reply. Missing or malformed parts become 'UNCLEAR' instead of raising."""
    data = {}
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            data = {}
    by_name = {}
    for item in data.get("reports") or []:
        if isinstance(item, dict):
            by_name[str(item.get("analyst", "")).strip().lower()] = item
    rows = []
    for name in analysts:
        item = by_name.get(name, {})
        stance = str(item.get("stance", "")).strip().upper()
        rows.append({
            "analyst": name,
            "stance": stance if stance in STANCES else "UNCLEAR",
            "key_point": str(item.get("key_point") or "(no summary returned)").strip(),
        })
    tip = str(data.get("tip") or "").strip() or (
        "Next time, pick one report and check whether its main point agrees with your reason before you decide."
    )
    return {"reports": rows, "tip": tip, "parsed": bool(data)}


def compare(quick_llm, ticker, trade_date, prediction: Prediction, decision, final_state) -> dict:
    """One quick-model call that compares the student's reasoning with each analyst report."""
    analysts = [name for name, key in REPORTS.items() if (final_state.get(key) or "").strip()]
    try:
        reply = quick_llm.invoke(_build_messages(ticker, trade_date, prediction, decision, final_state))
        result = parse_comparison(_reply_text(reply), analysts)
    except Exception as exc:  # A failed teaching call must never lose the agents' result.
        result = parse_comparison("", analysts)
        result["error"] = f"{type(exc).__name__}: {exc}"
    result["match"] = None if decision is None else prediction.call == decision
    return result
