"""Plain-language glossary of investing terms, plus detection and highlighting in agent reports.

No LLM calls: terms are found with case-insensitive regular expressions. When two terms
overlap (e.g. "earnings" inside "price-to-earnings"), the longer match wins.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    name: str
    definition: str
    why: str
    patterns: tuple


GLOSSARY = {
    "pe_ratio": Term(
        "P/E ratio",
        "The share price divided by the company's yearly profit per share. "
        "It tells you how many dollars investors pay for each $1 the company earns.",
        "A high P/E means investors expect strong growth; a low one can mean a bargain or a struggling business.",
        (r"\bP\s?/\s?E\b(?:\s+ratios?)?", r"\bprice[-\s]to[-\s]earnings(?:\s+ratios?)?", r"\bPE\s+ratios?\b"),
    ),
    "eps": Term(
        "EPS (earnings per share)",
        "The company's profit divided by the number of shares. It's the slice of profit that belongs to one share.",
        "Rising EPS usually pushes a stock up; missing the EPS that analysts expected often pushes it down.",
        (r"\bEPS\b", r"\bearnings\s+per\s+share\b"),
    ),
    "revenue": Term(
        "Revenue",
        "All the money a company brings in from selling its products or services, before paying any costs.",
        "Growing revenue shows people want what the company sells, even before it turns a profit.",
        (r"\brevenues?\b", r"\btop[-\s]line\b"),
    ),
    "earnings": Term(
        "Earnings",
        "The company's profit: what is left of revenue after paying all its costs and taxes. "
        "Companies report it every three months.",
        "Stocks often jump or drop on earnings day, depending on whether profit beat or missed expectations.",
        (r"\bearnings\b",),
    ),
    "guidance": Term(
        "Guidance",
        "The company's own forecast of how much it expects to sell or earn in the coming months.",
        "Markets look ahead, so a weaker forecast can sink a stock even after a good quarter.",
        (r"\bguidance\b",),
    ),
    "market_cap": Term(
        "Market cap",
        "The total value of all of a company's shares: share price times the number of shares.",
        "It tells you how big a company is; large companies usually move more slowly and steadily than small ones.",
        (r"\bmarket[-\s]cap(?:italization|italisation)?s?\b",),
    ),
    "dividend": Term(
        "Dividend",
        "Cash a company pays out to its shareholders, usually every three months, as a share of its profits.",
        "Dividends give you income without selling shares; a cut is often a warning sign.",
        (r"\bdividends?\b",),
    ),
    "volatility": Term(
        "Volatility",
        "How much and how fast a price swings up and down.",
        "Higher volatility means bigger possible gains but also bigger possible losses in a short time.",
        (r"\bvolatil(?:ity|e)\b",),
    ),
    "beta": Term(
        "Beta",
        "A number comparing how much a stock moves versus the whole market. "
        "1.0 moves with the market; 1.5 swings about 50% more.",
        "Beta tells you how bumpy a stock is likely to be when the overall market rises or falls.",
        (r"\bbeta\b",),
    ),
    "rsi": Term(
        "RSI (Relative Strength Index)",
        "A score from 0 to 100 measuring how strongly a price has been rising or falling recently.",
        "Above 70 is often read as 'risen too fast' and below 30 as 'fallen too fast', hinting at a possible turn.",
        (r"\bRSI\b", r"\brelative\s+strength\s+index\b"),
    ),
    "macd": Term(
        "MACD",
        "A trend tool that compares a short-term average price with a longer-term one to show whether momentum is speeding up or slowing down.",
        "When the MACD line crosses above its signal line, traders read it as upward momentum (and below as downward).",
        (r"\bMACD\b", r"\bmoving\s+average\s+convergence[-\s]divergence\b"),
    ),
    "moving_average": Term(
        "Moving average (50-day / 200-day)",
        "The average closing price over the last 50 or 200 trading days, updated every day. It smooths out daily noise.",
        "A price above its 200-day average is usually seen as a long-term uptrend; below it, a downtrend.",
        (
            r"\b\d{1,3}[-\s]?day\s+(?:simple\s+|exponential\s+)?(?:moving\s+averages?|SMAs?|EMAs?|MAs?)\b",
            r"\b(?:simple\s+|exponential\s+)?moving\s+averages?\b",
            r"\b(?:\d{1,3}[-\s]?)?(?:SMA|EMA|DMA)s?\b",
            r"\bclose_\d+_[se]ma\b",
        ),
    ),
    "support": Term(
        "Support",
        "A price level where a falling stock has tended to stop dropping, because buyers step in there.",
        "If price breaks below support, traders often expect it to keep falling.",
        (
            r"\bsupport\s+(?:levels?|zones?|lines?|areas?|at|near|around)\b",
            r"\b(?:key|major|strong|nearest|immediate|first)\s+support\b",
            r"\b(?:held|holds|holding|broke|breaks|breaking|test(?:s|ed|ing)?|near|above|below)\s+support\b",
        ),
    ),
    "resistance": Term(
        "Resistance",
        "A price level where a rising stock has tended to stop climbing, because sellers step in there.",
        "If price breaks above resistance, traders often expect it to keep rising.",
        (r"\bresistance\b",),
    ),
    "bull": Term(
        "Bull / bullish",
        "Expecting prices to go up. A 'bull market' is a long period of rising prices.",
        "When you see 'bullish', the writer is arguing the stock is more likely to rise.",
        (r"\bbull(?:s|ish|ishly|ishness)?\b",),
    ),
    "bear": Term(
        "Bear / bearish",
        "Expecting prices to go down. A 'bear market' is a fall of 20% or more from a recent high.",
        "When you see 'bearish', the writer is arguing the stock is more likely to fall.",
        (r"\bbear(?:s|ish|ishly|ishness)?\b",),
    ),
    "short_selling": Term(
        "Short selling",
        "Borrowing shares, selling them now, and buying them back later, hoping the price has dropped in between.",
        "Lots of short selling shows many investors are betting against the stock; losses are unlimited if it rises.",
        (
            r"\bshort[-\s]sell(?:ing|ers?)?\b",
            r"\bshorting\b",
            r"\bshort\s+(?:interest|positions?|squeeze|sellers?)\b",
        ),
    ),
    "sentiment": Term(
        "Sentiment",
        "The overall mood of investors and the public toward a stock: optimistic, pessimistic, or mixed.",
        "Mood can move prices in the short run even when the business itself hasn't changed.",
        (r"\bsentiment\b",),
    ),
    "insider_trading": Term(
        "Insider trading (legal filings)",
        "Company executives and directors buying or selling their own company's stock, which they must report publicly (SEC Form 4).",
        "Insiders know the business best, so heavy insider buying can signal confidence; the illegal kind uses secret information.",
        (
            r"\binsider\s+(?:trading|transactions?|buying|selling|sales?|purchases?|sentiment|activity|ownership)\b",
            r"\bForm\s+4\b",
        ),
    ),
    "10k": Term(
        "10-K",
        "The detailed yearly report every US public company must file with the SEC, covering its finances, risks and business.",
        "It's the most complete, audited picture of a company you can read for free.",
        (r"\b10-K\b",),
    ),
    "10q": Term(
        "10-Q",
        "The shorter quarterly report a US public company files with the SEC every three months.",
        "It shows how the business is doing between yearly reports, but isn't fully audited.",
        (r"\b10-Q\b",),
    ),
    "free_cash_flow": Term(
        "Free cash flow",
        "The cash a company has left after paying its bills and investing in equipment and buildings.",
        "This is the money that can fund dividends, buybacks, or growth; it's harder to fake than profit.",
        (r"\bfree\s+cash\s+flows?\b", r"\bFCF\b"),
    ),
    "debt_to_equity": Term(
        "Debt-to-equity",
        "How much a company owes compared with what its owners have put in. 2.0 means $2 of debt for every $1 of owners' money.",
        "A high number means more risk if business slows, because debt payments are due no matter what.",
        (r"\bdebt[-\s]to[-\s]equity(?:\s+ratios?)?\b", r"\bD/E\b"),
    ),
    "valuation": Term(
        "Valuation",
        "An estimate of what a company (or its stock) is really worth, compared with its current price.",
        "A great company can still be a bad buy if its price is already far above what it's worth.",
        (r"\bvaluations?\b", r"\b(?:over|under)valued\b"),
    ),
    "overbought": Term(
        "Overbought",
        "A stock whose price has risen so fast that it may be due for a pause or a drop.",
        "It's a warning that buying now could mean buying at a short-term peak, not a guarantee of a fall.",
        (r"\boverbought\b",),
    ),
    "oversold": Term(
        "Oversold",
        "A stock whose price has fallen so fast that it may be due for a bounce.",
        "It can point to a buying chance, but falling stocks can keep falling.",
        (r"\boversold\b",),
    ),
    "momentum": Term(
        "Momentum",
        "The speed and direction of a price move: whether a trend is picking up or losing steam.",
        "Trends often continue for a while, so traders like to buy strong momentum and avoid weak momentum.",
        (r"\bmomentum\b",),
    ),
    "sector": Term(
        "Sector",
        "A group of companies in the same kind of business, such as technology, energy, or healthcare.",
        "Stocks in a sector often move together, so news about rivals or the whole industry matters.",
        (r"\bsectors?\b",),
    ),
    "etf": Term(
        "ETF (exchange-traded fund)",
        "A single investment you buy like a stock that holds a basket of many stocks or bonds.",
        "ETFs let you spread your money across many companies at once, which lowers your risk.",
        (r"\bETFs?\b", r"\bexchange[-\s]traded\s+funds?\b"),
    ),
    "stop_loss": Term(
        "Stop-loss",
        "An order that automatically sells your shares if the price falls to a level you choose.",
        "It caps how much you can lose on a trade, so one bad call doesn't wipe you out.",
        (r"\bstop[-\s]loss(?:es)?\b", r"\btrailing\s+stops?\b", r"\bstop\s+orders?\b"),
    ),
}

_COMPILED = [
    (key, re.compile(pattern, re.IGNORECASE))
    for key, term in GLOSSARY.items()
    for pattern in term.patterns
]


def find_matches(text: str) -> list[tuple[int, int, str]]:
    """Return non-overlapping (start, end, term_key) spans in text order. Longer matches win."""
    if not text:
        return []
    spans = [
        (m.start(), m.end(), key)
        for key, rx in _COMPILED
        for m in rx.finditer(text)
        if m.end() > m.start()
    ]
    chosen, taken = [], []
    for start, end, key in sorted(spans, key=lambda s: (s[0] - s[1], s[0])):
        if all(end <= a or start >= b for a, b in taken):
            taken.append((start, end))
            chosen.append((start, end, key))
    return sorted(chosen)


def detect_terms(text: str) -> list[str]:
    """Term keys found in text, in order of first appearance, each listed once."""
    seen = []
    for _, _, key in find_matches(text):
        if key not in seen:
            seen.append(key)
    return seen


# Regions that must not get extra ** markers: already-bold text and inline code.
_PROTECTED = re.compile(r"\*\*.+?\*\*|__.+?__|`[^`]*`")


def highlight(text: str) -> str:
    """Wrap each detected term in Markdown bold, skipping text that's already bold or code."""
    protected = [(m.start(), m.end()) for m in _PROTECTED.finditer(text)]
    out, pos = [], 0
    for start, end, _ in find_matches(text):
        if any(a <= start < b for a, b in protected):
            continue
        out.append(text[pos:start])
        out.append(f"**{text[start:end]}**")
        pos = end
    out.append(text[pos:])
    return "".join(out)
