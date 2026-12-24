"""Market data for the web UI: price history, technical indicators, news sentiment."""

import threading
from datetime import datetime, timedelta

import pandas as pd
import yfinance as yf
from stockstats import wrap

from tradingagents.dataflows.bloomberg_utils import get_bloomberg_news
from tradingagents.dataflows.google_news_rss_utils import get_google_news_rss
from tradingagents.dataflows.sentiment_utils import (
    analyze_articles_sentiment,
    parse_articles_from_news_str,
)
from tradingagents.dataflows.wsj_utils import get_wsj_news
from tradingagents.dataflows.yahoo_news_utils import get_yahoo_finance_news

_cache: dict = {}
_cache_lock = threading.Lock()


def _cached(key, fn):
    with _cache_lock:
        if key in _cache:
            return _cache[key]
    value = fn()
    with _cache_lock:
        _cache[key] = value
    return value


def _history(ticker: str, end_date: str) -> pd.DataFrame:
    """About 18 months of daily bars ending on end_date (inclusive)."""
    def load():
        end = datetime.strptime(end_date, "%Y-%m-%d") + timedelta(days=1)
        start = end - timedelta(days=550)
        df = yf.Ticker(ticker).history(
            start=start.strftime("%Y-%m-%d"),
            end=end.strftime("%Y-%m-%d"),
            auto_adjust=True,
        )
        if df.empty:
            return df
        # yfinance 1.x can return today's unfinished bar with volume but no prices.
        df = df.dropna(subset=["Close"]).reset_index()
        df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None)
        return df[["Date", "Open", "High", "Low", "Close", "Volume"]]

    return _cached(("hist", ticker, end_date), load)


def get_quote(ticker: str, end_date: str) -> dict | None:
    df = _history(ticker, end_date)
    if df.empty:
        return None
    close = df["Close"]
    sma50 = close.rolling(50).mean()
    tail = df.tail(260)
    last, prev = float(close.iloc[-1]), float(close.iloc[-2]) if len(close) > 1 else float(close.iloc[-1])
    return {
        "ticker": ticker,
        "as_of": df["Date"].iloc[-1].strftime("%Y-%m-%d"),
        "last": round(last, 2),
        "change_pct": round((last / prev - 1) * 100, 2) if prev else 0.0,
        "dates": [d.strftime("%Y-%m-%d") for d in tail["Date"]],
        "close": [round(float(v), 2) for v in tail["Close"]],
        "sma50": [None if pd.isna(v) else round(float(v), 2) for v in sma50.tail(260)],
    }


def get_indicators(ticker: str, end_date: str) -> list[dict]:
    df = _history(ticker, end_date)
    if len(df) < 30:
        return []
    s = wrap(df.rename(columns=str.lower).copy())

    def last(col):
        return float(s[col].iloc[-1])

    close = last("close")
    rows = []

    rsi = last("rsi_14")
    rows.append({
        "name": "RSI (14)", "value": f"{rsi:.1f}",
        "signal": "OVERBOUGHT" if rsi > 70 else "OVERSOLD" if rsi < 30 else "NEUTRAL",
        "tone": "bear" if rsi > 70 else "bull" if rsi < 30 else "neutral",
    })

    macd, macds = last("macd"), last("macds")
    rows.append({
        "name": "MACD", "value": f"{macd:+.2f}",
        "signal": "BUY" if macd > macds else "SELL",
        "tone": "bull" if macd > macds else "bear",
    })

    for window in (50, 200):
        if len(df) >= window:
            sma = last(f"close_{window}_sma")
            rows.append({
                "name": f"{window} SMA", "value": f"{sma:.2f}",
                "signal": "BUY" if close > sma else "SELL",
                "tone": "bull" if close > sma else "bear",
            })

    ub, lb = last("boll_ub"), last("boll_lb")
    pct_b = (close - lb) / (ub - lb) if ub != lb else 0.5
    rows.append({
        "name": "Bollinger %B", "value": f"{pct_b:.2f}",
        "signal": "OVERBOUGHT" if pct_b > 1 else "OVERSOLD" if pct_b < 0 else "NEUTRAL",
        "tone": "bear" if pct_b > 1 else "bull" if pct_b < 0 else "neutral",
    })

    atr = last("atr")
    atr_pct = atr / close * 100 if close else 0
    rows.append({
        "name": "ATR (14)", "value": f"{atr:.2f}",
        "signal": "HIGH VOL" if atr_pct > 4 else "NORMAL",
        "tone": "bear" if atr_pct > 4 else "neutral",
    })
    return rows


def get_news_sentiment(ticker: str, end_date: str, look_back: int = 7) -> dict | None:
    def load():
        sections = []
        for fn in (get_google_news_rss, get_yahoo_finance_news, get_bloomberg_news, get_wsj_news):
            try:
                text = fn(ticker, end_date, look_back)
                if text:
                    sections.append(text)
            except Exception:
                pass
        articles = parse_articles_from_news_str("\n\n".join(sections))
        if not articles:
            return None
        return analyze_articles_sentiment(ticker, articles[:40])

    return _cached(("news", ticker, end_date, look_back), load)
