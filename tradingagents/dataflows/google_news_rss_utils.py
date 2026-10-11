import feedparser
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta
import urllib.parse


def get_google_news_rss(query: str, curr_date: str, look_back_days: int = 7) -> str:
    """
    Fetch news from Google News RSS for a given query and date window.

    Args:
        query:          Search query, e.g. 'AAPL' or 'Federal Reserve inflation'.
        curr_date:      Reference date in yyyy-mm-dd format.
        look_back_days: How many calendar days before curr_date to include.

    Returns:
        Formatted string of headlines + snippets, or empty string.
    """
    end_dt = datetime.strptime(curr_date, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=timezone.utc
    )
    start_dt = end_dt - relativedelta(days=look_back_days)

    encoded_query = urllib.parse.quote(query)
    url = (
        f"https://news.google.com/rss/search"
        f"?q={encoded_query}&hl=en-US&gl=US&ceid=US:en"
    )

    try:
        feed = feedparser.parse(url)
    except Exception:
        return ""

    articles = []
    for entry in feed.entries:
        pub_parsed = getattr(entry, "published_parsed", None)
        if pub_parsed:
            pub_dt = datetime(*pub_parsed[:6], tzinfo=timezone.utc)
            if not (start_dt <= pub_dt <= end_dt):
                continue
            date_str = pub_dt.strftime("%Y-%m-%d")
        else:
            date_str = "unknown date"

        title   = getattr(entry, "title",   "").strip()
        source  = getattr(entry, "source",  {})
        source_name = source.get("title", "Google News") if isinstance(source, dict) else "Google News"
        summary = getattr(entry, "summary", "").strip()

        articles.append(
            f"### {title} ({date_str}) [{source_name} via Google News]\n{summary}"
        )

    if not articles:
        return ""

    return (
        f"## Google News for '{query}', from "
        f"{start_dt.strftime('%Y-%m-%d')} to {curr_date}:\n\n"
        + "\n\n".join(articles)
    )
