from tradingview_ta import TA_Handler, Interval, Exchange


# Map of common exchanges to try for US stocks
_US_EXCHANGES = ["NASDAQ", "NYSE", "AMEX", "OTC"]

_INTERVAL_MAP = {
    "1d": Interval.INTERVAL_1_DAY,
    "4h": Interval.INTERVAL_4_HOURS,
    "1h": Interval.INTERVAL_1_HOUR,
    "1w": Interval.INTERVAL_1_WEEK,
}


def _get_handler(ticker: str, interval: str = "1d"):
    """Try each US exchange until one succeeds."""
    iv = _INTERVAL_MAP.get(interval, Interval.INTERVAL_1_DAY)
    for exchange in _US_EXCHANGES:
        try:
            handler = TA_Handler(
                symbol=ticker.upper(),
                screener="america",
                exchange=exchange,
                interval=iv,
            )
            # Probe to confirm the exchange works
            handler.get_analysis()
            return handler
        except Exception:
            continue
    return None


def get_tradingview_analysis(ticker: str, interval: str = "1d") -> dict | None:
    """
    Fetch TradingView technical analysis for a ticker.

    Args:
        ticker:   Stock ticker symbol, e.g. 'AAPL'.
        interval: Timeframe — '1d', '4h', '1h', '1w'.

    Returns:
        dict with keys:
            recommendation  str   — 'STRONG_BUY' | 'BUY' | 'NEUTRAL' | 'SELL' | 'STRONG_SELL'
            buy             int   — number of bullish indicator signals
            sell            int   — number of bearish indicator signals
            neutral         int   — number of neutral indicator signals
            indicators      dict  — key indicator values (RSI, MACD, moving averages, etc.)
        or None if data unavailable.
    """
    handler = _get_handler(ticker, interval)
    if handler is None:
        return None

    try:
        analysis = handler.get_analysis()
    except Exception:
        return None

    summary = analysis.summary
    indicators = analysis.indicators

    # Pull the most useful indicators
    key_indicators = {
        "RSI":           indicators.get("RSI"),
        "MACD":          indicators.get("MACD.macd"),
        "MACD_signal":   indicators.get("MACD.signal"),
        "SMA_20":        indicators.get("SMA20"),
        "SMA_50":        indicators.get("SMA50"),
        "SMA_200":       indicators.get("SMA200"),
        "EMA_20":        indicators.get("EMA20"),
        "Stoch_K":       indicators.get("Stoch.K"),
        "Stoch_D":       indicators.get("Stoch.D"),
        "ADX":           indicators.get("ADX"),
        "CCI20":         indicators.get("CCI20"),
        "BB_upper":      indicators.get("BB.upper"),
        "BB_lower":      indicators.get("BB.lower"),
        "close":         indicators.get("close"),
        "volume":        indicators.get("volume"),
    }

    return {
        "recommendation": summary.get("RECOMMENDATION", "NEUTRAL"),
        "buy":            summary.get("BUY", 0),
        "sell":           summary.get("SELL", 0),
        "neutral":        summary.get("NEUTRAL", 0),
        "indicators":     {k: v for k, v in key_indicators.items() if v is not None},
    }


def get_tradingview_summary_str(ticker: str, interval: str = "1d") -> str:
    """
    Return a human-readable TradingView technical analysis summary string.

    Args:
        ticker:   Stock ticker symbol.
        interval: Timeframe — '1d' (default), '4h', '1h', '1w'.

    Returns:
        Formatted string summary, or empty string if unavailable.
    """
    data = get_tradingview_analysis(ticker, interval)
    if data is None:
        return ""

    rec = data["recommendation"]
    buy, sell, neutral = data["buy"], data["sell"], data["neutral"]
    total = buy + sell + neutral or 1

    lines = [
        f"## TradingView Technical Analysis — {ticker.upper()} ({interval})",
        "",
        f"**Overall Recommendation:** {rec}",
        f"**Signal breakdown:** {buy} BUY | {neutral} NEUTRAL | {sell} SELL  "
        f"({buy/total*100:.0f}% / {neutral/total*100:.0f}% / {sell/total*100:.0f}%)",
        "",
        "### Key Indicators",
    ]

    ind = data["indicators"]
    for name, value in ind.items():
        if value is not None:
            lines.append(f"- **{name}**: {round(value, 4)}")

    return "\n".join(lines)
