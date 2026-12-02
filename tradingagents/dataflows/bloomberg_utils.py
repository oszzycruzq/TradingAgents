import feedparser
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta
import time


BLOOMBERG_FEEDS = {
    "markets":   "https://feeds.bloomberg.com/markets/news.rss",
    "technology":"https://feeds.bloomberg.com/technology/news.rss",
    "economics": "https://feeds.bloomberg.com/economics/news.rss",
    "politics":  "https://feeds.bloomberg.com/politics/news.rss",
    "business":  "https://feeds.bloomberg.com/businessweek/smallbiz/news.rss",
}


def _parse_entry_date(entry) -> datetime | None:
    """Extract a timezone-aware datetime from a feed entry."""
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    return None


def get_bloomberg_news(query: str, curr_date: str, look_back_days: int = 7) -> str:
    """
    Fetch Bloomberg RSS headlines that fall within the look-back window and
    are loosely related to *query* (ticker or topic).

    Args:
        query:          Ticker symbol or topic string (e.g. 'AAPL', 'inflation').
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
    for feed_name, feed_url in BLOOMBERG_FEEDS.items():
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue

        for entry in feed.entries:
            pub_dt = _parse_entry_date(entry)
            if pub_dt and not (start_dt <= pub_dt <= end_dt):
                continue  # outside window

            title   = getattr(entry, "title",   "").strip()
            summary = getattr(entry, "summary", "").strip()
            combined = (title + " " + summary).lower()

            # include if query term appears, or if it's a global-news call (empty query)
            if query_lower and query_lower not in combined:
                continue

            date_str = pub_dt.strftime("%Y-%m-%d") if pub_dt else "unknown date"
            articles.append(f"### {title} ({date_str}) [Bloomberg/{feed_name}]\n{summary}")

    if not articles:
        return ""

    return (
        f"## Bloomberg News for '{query}', from "
        f"{start_dt.strftime('%Y-%m-%d')} to {curr_date}:\n\n"
        + "\n\n".join(articles)
    )


def get_bloomberg_global_news(curr_date: str, look_back_days: int = 7) -> str:
    """
    Fetch all Bloomberg headlines (all feed categories) within the window,
    without any keyword filter — suitable for macro / global news.
    """
    end_dt = datetime.strptime(curr_date, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=timezone.utc
    )
    start_dt = end_dt - relativedelta(days=look_back_days)

    articles = []
    for feed_name, feed_url in BLOOMBERG_FEEDS.items():
        try:
            feed = feedparser.parse(feed_url)
        except Exception:
            continue

        for entry in feed.entries:
            pub_dt = _parse_entry_date(entry)
            if pub_dt and not (start_dt <= pub_dt <= end_dt):
                continue

            title   = getattr(entry, "title",   "").strip()
            summary = getattr(entry, "summary", "").strip()
            date_str = pub_dt.strftime("%Y-%m-%d") if pub_dt else "unknown date"
            articles.append(f"### {title} ({date_str}) [Bloomberg/{feed_name}]\n{summary}")

    if not articles:
        return ""

    return (
        f"## Bloomberg Global News, from "
        f"{start_dt.strftime('%Y-%m-%d')} to {curr_date}:\n\n"
        + "\n\n".join(articles)
    )
