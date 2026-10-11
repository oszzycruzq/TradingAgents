import feedparser
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta


# WSJ is subscription-only; MarketWatch is published by the same Dow Jones / News Corp
# parent company and provides free real-time financial news via RSS.
WSJ_FEEDS = {
    "top_stories":       "https://feeds.marketwatch.com/marketwatch/topstories/",
    "realtime_headlines":"https://feeds.marketwatch.com/marketwatch/realtimeheadlines/",
    "market_pulse":      "https://feeds.marketwatch.com/marketwatch/marketpulse/",
}


def _parse_entry_date(entry) -> datetime | None:
    """Extract a timezone-aware datetime from a feed entry."""
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    return None


def get_wsj_news(query: str, curr_date: str, look_back_days: int = 7) -> str:
    """
    Fetch WSJ RSS headlines within the look-back window that mention *query*.

    Args:
        query:          Ticker symbol or topic string (e.g. 'AAPL', 'Fed').
        curr_date:      Reference date in yyyy-mm-dd format.
        look_back_days: How many calendar days before curr_date to include.

    Returns:
        Formatted string of matching headlines + summaries, or empty string.
    """
    end_dt = datetime.strptime(curr_date, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=timezone.utc
    )
    start_dt = end_dt - relativedelta(days=look_back_days)
    query_lower = query.lower()

    articles = []
    for feed_name, feed_url in WSJ_FEEDS.items():
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue

        for entry in feed.entries:
            pub_dt = _parse_entry_date(entry)
            if pub_dt and not (start_dt <= pub_dt <= end_dt):
                continue

            title   = getattr(entry, "title",   "").strip()
            summary = getattr(entry, "summary", getattr(entry, "description", "")).strip()
            combined = (title + " " + summary).lower()

            if query_lower and query_lower not in combined:
                continue

            date_str = pub_dt.strftime("%Y-%m-%d") if pub_dt else "unknown date"
            articles.append(f"### {title} ({date_str}) [WSJ/{feed_name}]\n{summary}")

    if not articles:
        return ""

    return (
        f"## WSJ News for '{query}', from "
        f"{start_dt.strftime('%Y-%m-%d')} to {curr_date}:\n\n"
        + "\n\n".join(articles)
    )


def get_wsj_global_news(curr_date: str, look_back_days: int = 7) -> str:
    """
    Fetch all WSJ headlines within the window without keyword filtering,
    suitable for macro / global news.
    """
    end_dt = datetime.strptime(curr_date, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=timezone.utc
    )
    start_dt = end_dt - relativedelta(days=look_back_days)

    articles = []
    for feed_name, feed_url in WSJ_FEEDS.items():
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue

        for entry in feed.entries:
            pub_dt = _parse_entry_date(entry)
            if pub_dt and not (start_dt <= pub_dt <= end_dt):
                continue

            title    = getattr(entry, "title",   "").strip()
            summary  = getattr(entry, "summary", getattr(entry, "description", "")).strip()
            date_str = pub_dt.strftime("%Y-%m-%d") if pub_dt else "unknown date"
            articles.append(f"### {title} ({date_str}) [WSJ/{feed_name}]\n{summary}")

    if not articles:
        return ""

    return (
        f"## WSJ Global News, from "
        f"{start_dt.strftime('%Y-%m-%d')} to {curr_date}:\n\n"
        + "\n\n".join(articles)
    )
