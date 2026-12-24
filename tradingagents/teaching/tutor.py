"""Ask-the-tutor chat: answers a student's questions about the run they are looking at.

The tutor only sees what the student sees (reports, decision, quote, indicators, current tab,
or the strategy open on the Strategies page), so its answers stay grounded in the screen. One LLM call per question; nothing is saved.
"""

from .glossary import GLOSSARY, detect_terms

MAX_REPORT_CHARS = 12000
MAX_CONTEXT_CHARS = 60000
MAX_TURNS = 12
MAX_MESSAGE_CHARS = 4000

TAB_LABEL = {
    "market": "Market analyst report (technical analysis)",
    "social": "Social media analyst report (sentiment)",
    "news": "News analyst report",
    "fundamentals": "Fundamentals analyst report",
    "debate": "Bull vs Bear research debate",
    "trader": "Trader's plan",
    "risk": "Risk debate (aggressive, conservative, neutral)",
    "final": "Portfolio manager's final decision",
}

# Report keys in the order a reader meets them, with headings for the prompt.
REPORT_SECTIONS = [
    ("market", "Market analyst"),
    ("social", "Social media analyst"),
    ("news", "News analyst"),
    ("fundamentals", "Fundamentals analyst"),
    ("bull", "Bull researcher"),
    ("bear", "Bear researcher"),
    ("research_manager", "Research manager verdict"),
    ("trader", "Trader plan"),
    ("aggressive", "Aggressive risk analyst"),
    ("conservative", "Conservative risk analyst"),
    ("neutral", "Neutral risk analyst"),
    ("final", "Portfolio manager final decision"),
]

# Which reports belong to each tab, so the one on screen goes first and is never cut.
TAB_REPORTS = {
    "debate": ["bull", "bear", "research_manager"],
    "risk": ["aggressive", "conservative", "neutral"],
}

SYSTEM_PROMPT = """You are a patient investing tutor inside TradingAgents, a research app where a team of AI \
agents (analysts, a bull and a bear researcher, a trader, risk analysts and a portfolio manager) analyse a stock \
and reach a BUY, SELL or HOLD call. The student is new to investing and is asking about what is on their screen.

How to answer:
- Use plain language. Define any jargon the first time you use it, with a short everyday example.
- Keep answers short (under about 200 words) unless the student asks for more detail. Use short paragraphs or bullets.
- Ground your answer in the run below. Quote or point to the specific report when you use it. If the answer is not \
in the run, say so plainly, then give general background and label it as general.
- Be honest that the agents can be wrong, and point out weak or one-sided reasoning when you see it.
- On the Strategies page, teach the strategy on screen. When the student wrote it, review it like a coach: say \
what is clear, what is missing (exit rules, a stop-loss, position size) and how they could test it on paper first.
- For chart, candlestick and indicator patterns, be frank that the evidence they predict prices is weak, and that a \
good record on a few past cases is often luck. Always compare a pattern's record with the stock's usual move.
- This is a learning tool and a simulation. Do not tell the student what to do with their own money.
- Where it helps, end with one short question that checks their understanding or invites them to look at something \
on screen."""


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rstrip() + "\n[...cut for length]"


def _screen(ctx: dict) -> str:
    lines = [f"Stock: {ctx.get('ticker') or 'unknown'}   Analysis date: {ctx.get('date') or 'unknown'}"]
    view = {"room": "Agent Room (debate view)", "strategies": "Strategies page",
            "scorecard": "Scorecard page (how past decisions turned out)"}.get(ctx.get("view"), "Terminal")
    lines.append(f"View: {view}")
    if ctx.get("view") == "scorecard":
        lines.append(_scorecard(ctx.get("scorecard")))
        return "\n".join(lines)
    if ctx.get("view") == "strategies":
        strategy = _strategy(ctx.get("strategy"))
        scan = _scan(ctx.get("scan"))
        if scan:
            lines.append(scan)
        lines.append("Strategy open on screen:\n" + strategy if strategy else "No strategy is open; the student sees the list.")
        return "\n".join(lines)
    tab = ctx.get("tab")
    if tab in TAB_LABEL and ctx.get("view") != "room":
        lines.append(f"Open tab: {TAB_LABEL[tab]}")
    decision = ctx.get("decision")
    if decision and decision != "pending":
        lines.append(f"Final decision shown: {decision}")
    elif ctx.get("running"):
        lines.append("The agents are still running; some reports are not finished yet.")
    quote = ctx.get("quote") or {}
    if quote.get("last") is not None:
        lines.append(f"Price chart: last close {quote['last']} ({quote.get('change_pct', 0):+.2f}% on the day), "
                     f"as of {quote.get('as_of', '?')}")
    rows = ctx.get("indicators") or []
    if rows:
        lines.append("Indicator table: " + "; ".join(
            f"{r.get('name')} {r.get('value')} ({r.get('signal')})" for r in rows[:8]))
    return "\n".join(lines)


def _strategy(strategy) -> str:
    if not isinstance(strategy, dict) or not strategy.get("name"):
        return ""
    who = "a built-in lesson from the app" if strategy.get("builtin") else "written by the student (they may want feedback)"
    lines = [f"Name: {strategy['name']} ({who})"]
    for key, label in (("category", "Type"), ("difficulty", "Level"), ("timeframe", "Holding period"),
                       ("summary", "Summary"), ("how", "How it works"), ("good_when", "Works well when"),
                       ("bad_when", "Struggles when"), ("example", "Example"), ("agents", "Related agents"),
                       ("notes", "Student's notes")):
        if isinstance(strategy.get(key), str) and strategy[key].strip():
            lines.append(f"{label}: {strategy[key].strip()}")
    for key, label in (("entry", "Entry rules"), ("exit", "Exit rules"), ("risk", "Risk rules"), ("indicators", "Uses")):
        items = [i for i in strategy.get(key) or [] if isinstance(i, str) and i.strip()]
        if items:
            lines.append(f"{label}: " + "; ".join(items))
    return _clip("\n".join(lines), 8000)


def _scan(scan) -> str:
    if not isinstance(scan, dict) or not scan.get("ticker"):
        return ""
    hits = [h for h in scan.get("hits") or [] if isinstance(h, str)]
    return _clip(f"Pattern scan of {scan['ticker']} as of {scan.get('as_of', '?')} (a rule-based scan, not a prediction):\n"
                 + ("\n".join(f"- {h}" for h in hits) or "- no patterns in the last few days"), 6000)


def _scorecard(sc) -> str:
    if not isinstance(sc, dict) or not isinstance(sc.get("decisions"), list):
        return "The scorecard hasn't loaded."
    bench = sc.get("benchmark") or "SPY"
    lines = [f"Each BUY counts as right if the stock beat {bench} over the period, each SELL if it lagged {bench}. "
             "HOLD and unclear calls are not graded. Edge = how far the call beat (or lost to) the benchmark."]
    for h, s in (sc.get("summary") or {}).items():
        if isinstance(s, dict) and s.get("graded"):
            lines.append(f"After {h} trading days: {s['hits']} of {s['graded']} right ({s['hit_rate']}%), "
                         f"average edge {s['avg_edge_pct']:+}%")
        else:
            lines.append(f"After {h} trading days: nothing graded yet")
    lines.append("Decisions:")
    for d in sc["decisions"][:40]:
        if not isinstance(d, dict):
            continue
        row = f"- {d.get('date')} {d.get('ticker')} {d.get('decision')}"
        if d.get("error"):
            row += f": {d['error']}"
        for h, r in (d.get("results") or {}).items():
            if isinstance(r, dict) and not r.get("pending"):
                row += f"; {h}d stock {r.get('stock_pct')}% vs {bench} {r.get('bench_pct')}%"
        lines.append(row)
    return _clip("\n".join(lines), 8000)


def _reports(ctx: dict) -> str:
    reports = ctx.get("reports") or {}
    tab = ctx.get("tab")
    on_screen = TAB_REPORTS.get(tab, [tab])
    order = [s for s in REPORT_SECTIONS if s[0] in on_screen] + [s for s in REPORT_SECTIONS if s[0] not in on_screen]
    parts, used = [], 0
    for key, heading in order:
        text = reports.get(key)
        if not isinstance(text, str) or not text.strip():
            continue
        budget = min(MAX_REPORT_CHARS, MAX_CONTEXT_CHARS - used)
        if budget < 500:
            parts.append(f"## {heading}\n[left out for length]")
            continue
        body = _clip(text, budget)
        used += len(body)
        parts.append(f"## {heading}{'  (ON SCREEN NOW)' if key in on_screen else ''}\n{body}")
    return "\n\n".join(parts) or "No reports yet. The student has not run or opened an analysis."


def _glossary_hints(ctx: dict) -> str:
    if ctx.get("view") == "strategies":
        text = _strategy(ctx.get("strategy"))
    elif ctx.get("view") == "scorecard":
        return ""
    else:
        reports = ctx.get("reports") or {}
        tab = ctx.get("tab")
        text = "\n".join(reports.get(k) or "" for k in TAB_REPORTS.get(tab, [tab]) if isinstance(reports.get(k), str))
    keys = detect_terms(text)[:15]
    if not keys:
        return ""
    return "\n".join(f"- {GLOSSARY[k].name}: {GLOSSARY[k].definition}" for k in keys)


def build_messages(ctx: dict, history: list[dict]) -> list[tuple[str, str]]:
    """LangChain-style (role, content) messages. `history` is [{role, content}, ...] ending with the question."""
    system = SYSTEM_PROMPT + "\n\n# What the student is looking at\n" + _screen(ctx)
    hints = _glossary_hints(ctx)
    if hints:
        system += "\n\n# App glossary (use these definitions so the app stays consistent)\n" + hints
    system += "\n\n# The run's reports\n" + _reports(ctx)

    turns = []
    for m in history[-MAX_TURNS:]:
        role = m.get("role")
        content = _clip(m.get("content") or "", MAX_MESSAGE_CHARS)
        if role not in ("user", "assistant") or not content:
            continue
        if turns and turns[-1][0] == role:  # merge so roles alternate
            turns[-1] = (role, turns[-1][1] + "\n\n" + content)
        else:
            turns.append((role, content))
    while turns and turns[0][0] != "user":
        turns.pop(0)
    if not turns or turns[-1][0] != "user":
        raise ValueError("The last message must be the student's question.")
    return [("system", system)] + turns


def _chunk_text(chunk) -> str:
    text = getattr(chunk, "text", None)
    if callable(text):
        return text()
    if isinstance(text, str):
        return text
    content = getattr(chunk, "content", "")
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return content or ""


def stream_answer(llm, ctx: dict, history: list[dict]):
    """Yield the tutor's answer as text pieces."""
    for chunk in llm.stream(build_messages(ctx, history)):
        piece = _chunk_text(chunk)
        if piece:
            yield piece
