"""Strategy library for students: built-in lessons plus strategies the student writes and saves.

Built-in strategies are fixed teaching content. The student's own strategies are kept in a JSON
file under teaching_logs/ (gitignored). No LLM calls here.
"""

import json
import re
import time
import uuid
from pathlib import Path

DEFAULT_STORE_PATH = Path("teaching_logs") / "strategies.json"

CATEGORIES = ["Long-term investing", "Trend following", "Mean reversion", "Breakout", "Fundamental", "Event-driven", "Other"]
DIFFICULTIES = ["Beginner", "Intermediate", "Advanced"]

BUILTIN = [
    {
        "id": "buy-and-hold",
        "name": "Buy and hold",
        "category": "Long-term investing",
        "difficulty": "Beginner",
        "timeframe": "Years",
        "summary": "Buy shares of good businesses (or a whole-market index fund) and keep them for years, ignoring day-to-day swings.",
        "how": "Over long periods, stock markets have tended to rise as companies grow their profits. Buy and hold tries to "
               "capture that growth while avoiding the costs and mistakes of frequent trading. You only sell when the "
               "reason you bought is no longer true, not because the price dropped this week.",
        "entry": ["Pick a broad index fund or a company you understand and believe will grow for years",
                  "Buy, ideally spreading money across several holdings"],
        "exit": ["Sell when the business itself gets worse (for example, profits shrink for years)",
                 "Or when you need the money for a goal you planned for"],
        "risk": ["Diversify so one company can't sink you", "Only invest money you won't need for 5+ years"],
        "indicators": ["Fundamentals: revenue growth, profit, debt"],
        "good_when": "Markets trend up over the long run and you can sit through crashes without selling.",
        "bad_when": "You buy a single company that declines for good, or you panic-sell during a crash.",
        "example": "Someone who bought a US total-market index fund and held through the 2020 crash was back above "
                   "their purchase price within months, while panic-sellers locked in losses.",
        "agents": "The Fundamentals analyst is closest: it looks at the business, not short-term price moves.",
    },
    {
        "id": "dollar-cost-averaging",
        "name": "Dollar-cost averaging",
        "category": "Long-term investing",
        "difficulty": "Beginner",
        "timeframe": "Months to years",
        "summary": "Invest the same amount on a fixed schedule (say $100 every month), whatever the price.",
        "how": "Instead of trying to guess the best day to buy, you buy regularly. When prices are low your fixed amount "
               "buys more shares, and when prices are high it buys fewer. This smooths out your average price and "
               "removes the stress of timing the market.",
        "entry": ["Choose an amount and a schedule you can keep (e.g. $100 on the 1st of each month)",
                  "Buy automatically every time, even when the news is scary"],
        "exit": ["Usually none: this is a way to build a position over time",
                 "Stop or sell only when your goal or situation changes"],
        "risk": ["Use it with diversified funds rather than one risky stock",
                 "Make sure the schedule fits your budget so you never have to sell early"],
        "indicators": ["None needed"],
        "good_when": "Prices are bumpy and you'd otherwise freeze or try to time the bottom.",
        "bad_when": "The price rises steadily the whole time (a lump sum on day one would have done better).",
        "example": "$100/month into a fund priced $10, $5, then $10 buys 10 + 20 + 10 = 40 shares for $300, an average "
                   "of $7.50 each, below the $8.33 average price.",
        "agents": "Not something the agents do; they make one call for one day. DCA is about how you put money in.",
    },
    {
        "id": "moving-average-crossover",
        "name": "Moving average crossover",
        "category": "Trend following",
        "difficulty": "Beginner",
        "timeframe": "Weeks to months",
        "summary": "Buy when a short-term average price crosses above a long-term average, sell when it crosses below.",
        "how": "A moving average is the average closing price over the last N days, which smooths out noise. When the "
               "50-day average climbs above the 200-day average (a 'golden cross'), the recent trend is stronger than "
               "the long-term one, which trend followers read as an uptrend starting. The opposite is a 'death cross'.",
        "entry": ["Buy when the 50-day SMA crosses above the 200-day SMA"],
        "exit": ["Sell when the 50-day SMA crosses back below the 200-day SMA"],
        "risk": ["Accept that signals come late: you miss the first part of every move",
                 "Expect several small losing trades when the price moves sideways"],
        "indicators": ["50-day SMA", "200-day SMA"],
        "good_when": "A stock trends strongly in one direction for months.",
        "bad_when": "The price chops sideways, causing repeated false crosses ('whipsaws').",
        "example": "In the Terminal view, the chart's gold line is the 50-day SMA; the indicator table shows whether the "
                   "price is above the 50 and 200 SMA.",
        "agents": "The Market analyst reports moving averages, and the indicator table shows the 50 and 200 SMA.",
    },
    {
        "id": "momentum",
        "name": "Momentum",
        "category": "Trend following",
        "difficulty": "Intermediate",
        "timeframe": "Weeks to months",
        "summary": "Buy what has been rising strongly recently, on the idea that winners tend to keep winning for a while.",
        "how": "Research has found that stocks with the strongest returns over the past 3 to 12 months have often kept "
               "outperforming for a few more months. Momentum traders rank stocks by recent performance, hold the "
               "leaders, and replace them as the ranking changes.",
        "entry": ["Rank stocks by their return over the last 6 to 12 months",
                  "Buy the top few, often confirmed by MACD above its signal line"],
        "exit": ["Sell when a holding drops out of the top group at the next monthly review",
                 "Or when it falls a set amount below its recent high"],
        "risk": ["Use a stop-loss: momentum can reverse suddenly ('momentum crash')",
                 "Spread across several stocks and review on a fixed schedule"],
        "indicators": ["Past 6-12 month return", "MACD", "RSI"],
        "good_when": "Markets have clear leaders and steady trends.",
        "bad_when": "Sharp market turns, when last year's winners fall the hardest.",
        "example": "A stock up 60% over the year with MACD above its signal line would rank high; if it then drops 15% "
                   "from its peak, a momentum trader exits.",
        "agents": "The Market analyst covers MACD and RSI; the Bull researcher often argues momentum.",
    },
    {
        "id": "rsi-mean-reversion",
        "name": "RSI mean reversion",
        "category": "Mean reversion",
        "difficulty": "Intermediate",
        "timeframe": "Days to weeks",
        "summary": "Buy after a sharp drop pushes RSI below 30 ('oversold') and sell once it bounces back toward normal.",
        "how": "RSI (Relative Strength Index) measures how fast the price has moved on a 0 to 100 scale. Below 30 means it "
               "has fallen unusually fast, above 70 unusually fast up. Mean reversion bets that extreme moves tend to "
               "snap back toward the average, like a stretched rubber band.",
        "entry": ["Buy when RSI(14) drops below 30", "Prefer stocks still in a long-term uptrend (price above the 200-day SMA)"],
        "exit": ["Sell when RSI climbs back above 50", "Or after a fixed number of days if nothing happens"],
        "risk": ["Set a stop-loss: 'oversold' can get more oversold when bad news is real",
                 "Keep each trade small"],
        "indicators": ["RSI (14)", "200-day SMA"],
        "good_when": "Prices swing around a stable range and drops are overreactions.",
        "bad_when": "A real problem (bad earnings, fraud) causes a lasting fall: buying the dip just catches a falling knife.",
        "example": "In the Terminal view, the indicator table labels RSI below 30 as OVERSOLD and above 70 as OVERBOUGHT.",
        "agents": "The Market analyst reports RSI; the Bear researcher often warns when 'cheap' is cheap for a reason.",
    },
    {
        "id": "breakout",
        "name": "Breakout",
        "category": "Breakout",
        "difficulty": "Intermediate",
        "timeframe": "Days to weeks",
        "summary": "Buy when the price pushes above a level it has failed to break several times, ideally on high volume.",
        "how": "Prices often bounce between a floor ('support') and a ceiling ('resistance'). When the price finally "
               "closes above resistance, especially with more shares traded than usual, it can mean buyers have taken "
               "control and a new move is starting.",
        "entry": ["Mark a resistance level the price has touched 2-3 times",
                  "Buy when it closes above that level with above-average volume"],
        "exit": ["Sell if it falls back below the old resistance (a 'false breakout')",
                 "Take profit at a target, e.g. the height of the old range added to the breakout point"],
        "risk": ["Place the stop just below the breakout level", "Size the position so that stop costs at most 1-2% of the account"],
        "indicators": ["Support and resistance levels", "Volume", "Bollinger Bands"],
        "good_when": "A stock has been quiet in a tight range and a catalyst arrives.",
        "bad_when": "Breakouts fail and reverse, which happens often in choppy markets.",
        "example": "A stock stuck between $40 and $50 for months closes at $52 on double the usual volume: a breakout buy "
                   "with a stop near $49 and a target near $60 (the $10 range added to the $50 breakout level).",
        "agents": "The Market analyst may mention Bollinger Bands and volume; news often explains the catalyst.",
    },
    {
        "id": "value-investing",
        "name": "Value investing",
        "category": "Fundamental",
        "difficulty": "Intermediate",
        "timeframe": "Years",
        "summary": "Buy solid companies when their share price is low compared with what the business is really worth.",
        "how": "Value investors estimate a company's worth from its profits, cash and assets, then buy only when the "
               "market price is well below that estimate (a 'margin of safety'). They expect the price to rise toward "
               "fair value as the market notices.",
        "entry": ["Look for a low P/E or price-to-book compared with similar companies and the company's own history",
                  "Check the business is healthy: steady profits, manageable debt, positive free cash flow"],
        "exit": ["Sell when the price reaches your estimate of fair value",
                 "Or when the business gets worse and your estimate no longer holds"],
        "risk": ["Demand a margin of safety (e.g. buy only 25%+ below fair value)", "Hold several companies, not one"],
        "indicators": ["P/E ratio", "Price-to-book", "Free cash flow", "Debt to equity"],
        "good_when": "The market overreacts to temporary bad news about a strong business.",
        "bad_when": "The stock is cheap because the business is in permanent decline (a 'value trap').",
        "example": "A profitable retailer trading at a P/E of 8 while peers trade at 15, with little debt, could be a "
                   "value candidate, if its sales aren't shrinking.",
        "agents": "The Fundamentals analyst covers P/E, cash flow and debt; the Bull and Bear debate whether it's a bargain or a trap.",
    },
    {
        "id": "news-sentiment",
        "name": "News and sentiment",
        "category": "Event-driven",
        "difficulty": "Advanced",
        "timeframe": "Days",
        "summary": "Trade on how news and public mood about a company are shifting, before or as the price reacts.",
        "how": "Prices move when expectations change. Earnings surprises, product news, lawsuits and shifts in social "
               "media mood can all move a stock. Event-driven traders try to judge whether news is better or worse than "
               "expected and how much of it the price already reflects.",
        "entry": ["Buy after clearly better-than-expected news that the price hasn't fully reacted to",
                  "Or avoid / sell when sentiment turns sharply negative"],
        "exit": ["Exit within days, once the news is 'priced in'", "Exit immediately if new information contradicts the trade"],
        "risk": ["Never trade on rumors alone", "Expect big gaps at the open after news: keep positions small"],
        "indicators": ["News sentiment score", "Social media sentiment", "Earnings vs expectations"],
        "good_when": "News is clear, surprising and not yet reflected in the price.",
        "bad_when": "Everyone already knows ('buy the rumor, sell the news'), or the headline is misleading.",
        "example": "In the Terminal view, the News Sentiment panel scores the last week of headlines from negative to positive.",
        "agents": "The News and Social analysts do exactly this; the sentiment panel shows the headline scores.",
    },
]

_FIELD_LIMITS = {"name": 80, "category": 40, "timeframe": 60, "summary": 600, "notes": 4000}
_LIST_FIELDS = ("entry", "exit", "risk")


def builtin_strategies() -> list[dict]:
    return [{**s, "builtin": True} for s in BUILTIN]


def clean_strategy(data: dict) -> dict:
    """Validate and normalise a student's strategy. Raises ValueError with a message for the student."""
    out = {}
    for field, limit in _FIELD_LIMITS.items():
        value = data.get(field) or ""
        if not isinstance(value, str):
            raise ValueError(f"{field} must be text")
        value = value.strip()
        if len(value) > limit:
            raise ValueError(f"{field.capitalize()} is too long (max {limit} characters)")
        out[field] = value
    if not out["name"]:
        raise ValueError("Give your strategy a name")
    if out["category"] not in CATEGORIES:
        out["category"] = "Other"
    for field in _LIST_FIELDS:
        value = data.get(field) or []
        if isinstance(value, str):
            value = value.splitlines()
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ValueError(f"{field} must be a list of rules")
        rules = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", v).strip() for v in value]
        rules = [r[:400] for r in rules if r][:12]
        out[field] = rules
    if not out["entry"]:
        raise ValueError("Add at least one entry rule: when would you buy?")
    if not out["exit"]:
        raise ValueError("Add at least one exit rule: when would you sell?")
    return out


def load_user_strategies(path=DEFAULT_STORE_PATH) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    with open(path, encoding="utf-8") as f:
        items = json.load(f)
    if not isinstance(items, list) or not all(isinstance(s, dict) and isinstance(s.get("id"), str) for s in items):
        raise ValueError(f"{path} is not a list of strategies")
    return items


def _save(items: list[dict], path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _load_for_write(path: Path) -> list[dict]:
    try:
        return load_user_strategies(path)
    except (ValueError, OSError):
        # Keep the unreadable file for the student instead of overwriting it.
        path.replace(path.with_name(f"{path.stem}.unreadable-{int(time.time())}{path.suffix}"))
        return []


def save_user_strategy(data: dict, strategy_id: str | None = None, path=DEFAULT_STORE_PATH) -> dict:
    """Create (no id) or update a strategy. Raises ValueError on bad input, KeyError if the id is unknown."""
    path = Path(path)
    cleaned = clean_strategy(data)
    items = _load_for_write(path)
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    if strategy_id is None:
        entry = {"id": uuid.uuid4().hex[:10], **cleaned, "created": now, "updated": now}
        items.append(entry)
    else:
        idx = next((i for i, s in enumerate(items) if s.get("id") == strategy_id), None)
        if idx is None:
            raise KeyError(strategy_id)
        entry = {**items[idx], **cleaned, "updated": now}
        items[idx] = entry
    _save(items, path)
    return entry


def delete_user_strategy(strategy_id: str, path=DEFAULT_STORE_PATH) -> bool:
    path = Path(path)
    items = _load_for_write(path)
    kept = [s for s in items if s.get("id") != strategy_id]
    if len(kept) == len(items):
        return False
    _save(kept, path)
    return True
