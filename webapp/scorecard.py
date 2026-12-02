"""Scorecard: grades every saved BUY / SELL decision against what the price did next.

Each call is compared with simply holding SPY over the same days. A BUY is right if the
stock beat SPY, a SELL is right if it lagged SPY. HOLD and unclear decisions are listed
but not graded. Entry is the close on the analysis date, the last price the agents saw.
"""

from datetime import date, datetime, timedelta

import pandas as pd

from . import trading
from .runs import RESULTS_ROOT, read_saved_run, saved_decision

HORIZONS = (5, 20, 60)  # trading days after the analysis date
BENCHMARK = "SPY"
MIN_GRADED = 30  # below this, hit rates are mostly luck


def saved_decisions(root=RESULTS_ROOT) -> list[dict]:
    rows = []
    for path in root.glob("*/TradingAgentsStrategy_logs/full_states_log_*.json"):
        ticker = path.parts[-3]
        trade_date = path.stem.replace("full_states_log_", "")
        try:
            data = read_saved_run(path, trade_date) or {}
        except (OSError, ValueError):
            continue
        decision, rating = saved_decision(data)
        rows.append({"ticker": ticker, "date": trade_date, "decision": decision or "UNCLEAR", "rating": rating})
    rows.sort(key=lambda r: (r["date"], r["ticker"]), reverse=True)
    return rows


def yahoo_closes(ticker: str, start: str) -> pd.DataFrame:
    """Daily closes from a little before `start` to today, as columns Date and Close."""
    import yfinance as yf

    begin = datetime.strptime(start, "%Y-%m-%d") - timedelta(days=10)
    df = yf.Ticker(ticker).history(start=begin.strftime("%Y-%m-%d"),
                                   end=(date.today() + timedelta(days=1)).isoformat(), auto_adjust=True)
    if df.empty:
        return pd.DataFrame(columns=["Date", "Close"])
    # yfinance 1.x can return today's unfinished bar with no close.
    df = df.dropna(subset=["Close"]).reset_index()
    df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None).dt.normalize()
    return df[["Date", "Close"]]


def _close_on_or_before(df: pd.DataFrame, day) -> float | None:
    rows = df[df["Date"] <= pd.Timestamp(day)]
    return float(rows["Close"].iloc[-1]) if len(rows) else None


def grade(decision: str, trade_date: str, stock: pd.DataFrame, bench: pd.DataFrame) -> dict:
    """Returns {"results": {horizon: {...}}} or {"error": message}."""
    stock = stock.sort_values("Date").reset_index(drop=True)
    on_or_before = stock.index[stock["Date"] <= pd.Timestamp(trade_date)]
    if not len(on_or_before):
        return {"error": "No price on or before the analysis date"}
    entry_i = int(on_or_before[-1])  # plain int, so results stay JSON-safe
    entry_day, entry = stock["Date"][entry_i], float(stock["Close"][entry_i])
    bench_entry = _close_on_or_before(bench, entry_day)
    if bench_entry is None:
        return {"error": f"No {BENCHMARK} price for the analysis date"}

    results = {}
    for h in HORIZONS:
        exit_i = entry_i + h
        if exit_i >= len(stock):
            results[h] = {"pending": True, "days_so_far": len(stock) - 1 - entry_i}
            continue
        exit_day = stock["Date"][exit_i]
        stock_ret = float(stock["Close"][exit_i]) / entry - 1
        bench_ret = _close_on_or_before(bench, exit_day) / bench_entry - 1
        edge = {"BUY": stock_ret - bench_ret, "SELL": bench_ret - stock_ret}.get(decision)
        results[h] = {
            "pending": False, "exit_date": exit_day.strftime("%Y-%m-%d"),
            "stock_pct": round(stock_ret * 100, 2), "bench_pct": round(bench_ret * 100, 2),
            "edge_pct": None if edge is None else round(edge * 100, 2),
            "hit": None if edge is None else edge > 0,
        }
    return {"entry_date": entry_day.strftime("%Y-%m-%d"), "entry_price": round(entry, 2), "results": results}


def summarize(rows: list[dict]) -> dict:
    out = {}
    for h in HORIZONS:
        graded = [r["results"][h] for r in rows if r.get("results") and r["results"][h].get("hit") is not None]
        hits = sum(1 for g in graded if g["hit"])
        out[h] = {
            "graded": len(graded), "hits": hits,
            "hit_rate": round(hits / len(graded) * 100, 1) if graded else None,
            "avg_edge_pct": round(sum(g["edge_pct"] for g in graded) / len(graded), 2) if graded else None,
        }
    return out


def build(price_fn=yahoo_closes, root=RESULTS_ROOT) -> dict:
    rows = saved_decisions(root)
    ordered = {(e.get("ticker"), e.get("trade_date")) for e in trading._log_entries() if e.get("event") == "submitted"}
    prices: dict[str, pd.DataFrame | str] = {}

    def closes(ticker, start):
        if ticker not in prices:
            try:
                df = price_fn(ticker, start)
                prices[ticker] = df if len(df) else (
                    f"No price data for {ticker}. Check the ticker symbol: Apple is AAPL, and stocks "
                    "listed outside the US need an exchange suffix, such as SIX2.DE for Sixt.")
            except Exception as exc:  # network or data-source errors become a per-row message
                prices[ticker] = f"Couldn't load prices for {ticker}: {exc}"
        return prices[ticker]

    earliest = min((r["date"] for r in rows), default=date.today().isoformat())
    bench = closes(BENCHMARK, earliest)
    for r in rows:
        r["paper_order"] = (r["ticker"], r["date"]) in ordered
        if isinstance(bench, str):
            r["error"] = bench
            continue
        stock = closes(r["ticker"], earliest)
        r.update({"error": stock} if isinstance(stock, str) else grade(r["decision"], r["date"], stock, bench))

    return {"horizons": list(HORIZONS), "benchmark": BENCHMARK, "min_graded": MIN_GRADED,
            "summary": summarize(rows), "decisions": rows}
