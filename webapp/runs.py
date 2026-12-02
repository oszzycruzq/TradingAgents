"""Runs the TradingAgents graph in a background thread and records progress events."""

import json
import os
import re
import threading
import time
import traceback
import uuid
from pathlib import Path

from tradingagents.agents.rating import RATING_REVIEW, RATINGS_5_TIER
from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.teaching.predict import rating_call

# Model presets offered in the UI. `env` is the API key the provider needs.
# backend_url None lets each provider client use its own default endpoint.
PRESETS = {
    "claude": {
        "label": "Claude Opus + Sonnet",
        "provider": "anthropic", "backend_url": None,
        "deep": "claude-opus-5-5", "quick": "claude-sonnet-5-5",
        "env": "ANTHROPIC_API_KEY",
    },
    "claude-fast": {
        "label": "Claude Sonnet + Haiku",
        "provider": "anthropic", "backend_url": None,
        "deep": "claude-sonnet-5-5", "quick": "claude-haiku-5-5",
        "env": "ANTHROPIC_API_KEY",
    },
    "openai": {
        "label": "OpenAI GPT-6 Sol + Luna",
        "provider": "openai", "backend_url": None,
        "deep": "gpt-6-sol", "quick": "gpt-6-luna",
        "env": "OPENAI_API_KEY",
    },
    "google": {
        "label": "Gemini 3.1 Pro + 3.8 Flash",
        "provider": "google", "backend_url": None,
        "deep": "gemini-3.1-pro-preview", "quick": "gemini-3.8-flash",
        "env": "GOOGLE_API_KEY",
    },
}

ANALYSTS = ["market", "social", "news", "fundamentals"]
ANALYST_REPORT_KEY = {
    "market": "market_report",
    "social": "sentiment_report",
    "news": "news_report",
    "fundamentals": "fundamentals_report",
}
ANALYST_LABEL = {"market": "Market", "social": "Social", "news": "News", "fundamentals": "Fundamentals"}

# Where the web UI saves and reads its runs. Kept at ./eval_results (not the
# upstream default ~/.tradingagents/logs) so runs saved before the upgrade still load.
RESULTS_ROOT = Path(os.getenv("TRADINGAGENTS_RESULTS_DIR") or "eval_results")


def available_presets():
    return [
        {"id": key, "label": p["label"], "available": bool(os.environ.get(p["env"])), "env": p["env"]}
        for key, p in PRESETS.items()
    ]


_WORD = r"\b(buy|sell|hold)\b"


def extract_decision(text: str) -> str | None:
    """Pull BUY / SELL / HOLD out of the portfolio manager's text without an LLM call.

    Returns None unless the text states one decision clearly. Callers must treat None
    as "unclear", never as HOLD, because paper trading acts on this value.
    """
    if not text:
        return None
    text = text.strip()
    # A bare answer, e.g. from the signal-processing LLM: "SELL" or "**Sell**".
    bare = re.fullmatch(r"[\s*#_`]*(buy|sell|hold)[\s*_`.!]*", text, re.I)
    if bare:
        return bare.group(1).upper()

    found = [m.upper() for m in re.findall(r"FINAL TRANSACTION PROPOSAL:\s*\**\s*(BUY|SELL|HOLD)", text, re.I)]
    if not found:
        # The portfolio manager writes a line like "## Recommendation: **SELL**, meaning ..."
        for line in re.findall(r"^.*\brecommendation\b\s*:.*$", text, re.I | re.M):
            after = line.split(":", 1)[1]
            bold = re.findall(r"\*\*\s*" + _WORD, after, re.I)
            if bold:
                found.append(bold[0].upper())
                continue
            words = {w.upper() for w in re.findall(_WORD, after, re.I)}
            if words:
                # "Sell, not Hold" names two decisions: too ambiguous to act on.
                found.append(words.pop() if len(words) == 1 else None)
    if not found or None in found or len(set(found)) > 1:
        return None
    return found[0]


_SPEAKERS = {
    "Bull Analyst": "bull", "Bear Analyst": "bear",
    "Aggressive Analyst": "aggressive", "Conservative Analyst": "conservative", "Neutral Analyst": "neutral",
    # Names in runs saved before the upstream 0.7 upgrade.
    "Risky Analyst": "aggressive", "Safe Analyst": "conservative",
}
_SPEAKER_RE = re.compile(r"(?:^|\n)(" + "|".join(_SPEAKERS) + r"):\s*")


def split_debate(history: str) -> list[dict]:
    """Turn a debate history ("Bull Analyst: ...\nBear Analyst: ...") into ordered messages."""
    if not history:
        return []
    parts = _SPEAKER_RE.split(history)
    # parts = [preamble, speaker, text, speaker, text, ...]
    return [
        {"speaker": _SPEAKERS[parts[i]], "text": parts[i + 1].strip()}
        for i in range(1, len(parts) - 1, 2)
        if parts[i + 1].strip()
    ]


def saved_decision(data: dict) -> tuple[str | None, str | None]:
    """A saved run's (decision, rating). decision is BUY / SELL / HOLD, or None when unclear.

    Runs from upstream 0.7+ carry the Portfolio Manager's 5-tier ``final_rating``;
    a lean (Overweight / Underweight) counts in its direction, REVIEW is unclear.
    Older runs have no rating and are read from the decision text, strictly.
    """
    rating = data.get("final_rating")
    if rating:
        if rating not in RATINGS_5_TIER:
            return None, RATING_REVIEW
        return rating_call(rating), rating
    return extract_decision(data.get("final_trade_decision", "")), None


def read_saved_run(path: Path, trade_date: str) -> dict | None:
    """Load a full_states_log file. Older runs nest the state under the date; 0.7+ runs don't."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return None
    nested = raw.get(trade_date)
    if isinstance(nested, dict):
        return nested
    return raw if "final_trade_decision" in raw else None


def state_to_view(state: dict, analysts: list[str]) -> dict:
    """Convert a (possibly partial) graph state into pipeline statuses and report texts."""
    debate = state.get("investment_debate_state") or {}
    risk = state.get("risk_debate_state") or {}
    reports = {a: state.get(ANALYST_REPORT_KEY[a]) or "" for a in analysts}
    analysts_done = all(reports.values())

    judge = state.get("investment_plan") or debate.get("judge_decision") or ""
    trader = state.get("trader_investment_plan") or state.get("trader_investment_decision") or ""
    final = state.get("final_trade_decision") or ""

    def st(done, running):
        return "done" if done else "running" if running else "queued"

    # Analysts run in parallel: each is working until its report is filed.
    analyst_rows = [
        {"id": a, "name": ANALYST_LABEL[a], "status": st(bool(reports[a]), not reports[a])}
        for a in analysts
    ]

    debating = analysts_done and not judge
    risk_active = bool(trader) and not final
    stages = [
        {"group": "01 ANALYSTS", "agents": analyst_rows},
        {"group": "02 RESEARCH DEBATE", "agents": [
            {"id": "bull", "name": "Bull researcher", "status": st(bool(judge), debating)},
            {"id": "bear", "name": "Bear researcher", "status": st(bool(judge), debating)},
            {"id": "research_manager", "name": "Research manager", "status": st(bool(judge), False)},
        ]},
        {"group": "03 TRADER", "agents": [
            {"id": "trader", "name": "Trader", "status": st(bool(trader), bool(judge) and not trader)},
        ]},
        {"group": "04 RISK DEBATE", "agents": [
            {"id": "aggressive", "name": "Aggressive", "status": st(bool(final), risk_active)},
            {"id": "conservative", "name": "Conservative", "status": st(bool(final), risk_active)},
            {"id": "neutral", "name": "Neutral", "status": st(bool(final), risk_active)},
        ]},
        {"group": "05 DECISION", "agents": [
            {"id": "portfolio_manager", "name": "Portfolio manager", "status": st(bool(final), False)},
        ]},
    ]

    return {
        "stages": stages,
        "reports": {
            **reports,
            "bull": debate.get("bull_history") or "",
            "bear": debate.get("bear_history") or "",
            "research_manager": judge,
            "trader": trader,
            "aggressive": risk.get("aggressive_history") or risk.get("risky_history") or "",
            "conservative": risk.get("conservative_history") or risk.get("safe_history") or "",
            "neutral": risk.get("neutral_history") or "",
            "final": final,
        },
        "debate": split_debate(debate.get("history") or ""),
        "risk_debate": split_debate(risk.get("history") or ""),
    }


def _error_message(exc: Exception) -> str:
    """Prefer the provider's own error text (e.g. "credit balance is too low") over the raw repr."""
    body = getattr(exc, "body", None)
    if isinstance(body, dict):
        msg = (body.get("error") or {}).get("message") or body.get("message")
        if msg:
            return msg
    return f"{type(exc).__name__}: {exc}"


class Run:
    def __init__(self, ticker, trade_date, preset, debate_rounds, analysts):
        self.id = uuid.uuid4().hex[:12]
        self.ticker = ticker
        self.trade_date = trade_date
        self.preset = preset
        self.debate_rounds = debate_rounds
        self.analysts = analysts
        self.events: list[dict] = []
        self.finished = False
        self.started = time.time()
        self._lock = threading.Lock()

    def emit(self, event: dict):
        event["elapsed"] = round(time.time() - self.started, 1)
        with self._lock:
            self.events.append(event)

    def events_since(self, index: int) -> list[dict]:
        with self._lock:
            return self.events[index:]

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            # Imported here so the server starts fast; the graph pulls in a lot.
            from tradingagents.graph.trading_graph import TradingAgentsGraph

            p = PRESETS[self.preset]
            config = DEFAULT_CONFIG.copy()
            config.update({
                "llm_provider": p["provider"],
                "backend_url": p["backend_url"],
                "deep_think_llm": p["deep"],
                "quick_think_llm": p["quick"],
                "max_debate_rounds": self.debate_rounds,
                "max_risk_discuss_rounds": self.debate_rounds,
                "results_dir": str(RESULTS_ROOT),
            })
            self.emit({"type": "status", "message": "Starting agents"})
            ta = TradingAgentsGraph(selected_analysts=self.analysts, config=config)

            init_state = ta.create_run_state(self.ticker, self.trade_date)
            args = ta.propagator.get_graph_args()

            seen_calls: set[str] = set()
            last_view = None
            # stream_run yields each analyst's report as it is filed and the run's
            # full state after each top-level step; merge them into one picture.
            final_state: dict = {}
            for messages, state in ta.stream_run(init_state, **args):
                for msg in messages:
                    for call in getattr(msg, "tool_calls", None) or []:
                        seen_calls.add(call.get("id") or repr(call))
                if state:
                    final_state.update(state)
                view = state_to_view(final_state, self.analysts)
                key = json.dumps(view, sort_keys=True)
                if key != last_view:
                    last_view = key
                    self.emit({"type": "state", "tool_calls": len(seen_calls), **view})

            if not final_state.get("final_trade_decision"):
                raise RuntimeError("The agent graph finished without a final decision.")

            # Saves the state log (read back by history, the scorecard and paper
            # trading) and adds the decision to the memory log for later reflection.
            ta.record_decision(self.ticker, self.trade_date, final_state)
            # Read from the saved run, exactly as paper trading will, so the two always agree.
            saved = load_history(self.ticker, self.trade_date) or {}
            self.emit({"type": "done", "decision": saved.get("decision"), "rating": saved.get("rating"),
                       "tool_calls": len(seen_calls)})
        except Exception as exc:
            traceback.print_exc()
            self.emit({"type": "error", "message": _error_message(exc)})
        finally:
            self.finished = True


class RunManager:
    def __init__(self):
        self.runs: dict[str, Run] = {}

    def start(self, **kwargs) -> Run:
        run = Run(**kwargs)
        self.runs[run.id] = run
        run.start()
        return run

    def get(self, run_id: str) -> Run | None:
        return self.runs.get(run_id)


def list_history() -> list[dict]:
    items = []
    for path in RESULTS_ROOT.glob("*/TradingAgentsStrategy_logs/full_states_log_*.json"):
        ticker = path.parts[-3]
        trade_date = path.stem.replace("full_states_log_", "")
        items.append({"ticker": ticker, "date": trade_date, "mtime": path.stat().st_mtime})
    items.sort(key=lambda i: i["mtime"], reverse=True)
    for item in items:
        item.pop("mtime")
    return items[:50]


def load_history(ticker: str, trade_date: str) -> dict | None:
    if not re.fullmatch(r"[A-Za-z0-9.\-^=]{1,15}", ticker) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", trade_date):
        return None
    path = RESULTS_ROOT / ticker / "TradingAgentsStrategy_logs" / f"full_states_log_{trade_date}.json"
    if not path.exists():
        return None
    data = read_saved_run(path, trade_date)
    if not data:
        return None
    analysts = [a for a in ANALYSTS if data.get(ANALYST_REPORT_KEY[a])]
    view = state_to_view(data, analysts or ANALYSTS)
    decision, rating = saved_decision(data)
    return {
        "ticker": ticker,
        "date": trade_date,
        "decision": decision,  # None = unclear
        "rating": rating,      # 5-tier rating, REVIEW, or None for runs saved before 0.7
        **view,
    }
