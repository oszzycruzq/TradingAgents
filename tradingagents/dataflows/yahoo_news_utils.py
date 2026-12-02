import feedparser
from datetime import datetime, timezone
from dateutil.relativedelta import relativedelta


def _parse_entry_date(entry) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        t = getattr(entry, attr, None)
        if t:
            return datetime(*t[:6], tzinfo=timezone.utc)
    return None


def get_yahoo_finance_news(ticker: str, curr_date: str, look_back_days: int = 7) -> str:
    """
    Fetch recent news headlines for a ticker from Yahoo Finance RSS.

    Args:
        ticker:         Stock ticker symbol, e.g. 'AAPL'.
        curr_date:      Reference date in yyyy-mm-dd format.
        look_back_days: How many calendar days before curr_date to include.

    Returns:
        Formatted string of headlines + summaries, or empty string.
    """
    end_dt = datetime.strptime(curr_date, "%Y-%m-%d").replace(
        hour=23, minute=59, second=59, tzinfo=timezone.utc
    )
    start_dt = end_dt - relativedelta(days=look_back_days)

    url = (
        f"https://feeds.finance.yahoo.com/rss/2.0/headline"
        f"?s={ticker.upper()}&region=US&lang=en-US"
    )

    try:
        feed = feedparser.parse(url)
    except Exception:
        return ""

    articles = []
    for entry in feed.entries:
        pub_dt = _parse_entry_date(entry)
        if pub_dt and not (start_dt <= pub_dt <= end_dt):
            continue

        title   = getattr(entry, "title",   "").strip()
        summary = getattr(entry, "summary", getattr(entry, "description", "")).strip()
        date_str = pub_dt.strftime("%Y-%m-%d") if pub_dt else "unknown date"
        articles.append(f"### {title} ({date_str}) [Yahoo Finance]\n{summary}")

    if not articles:
        return ""

    return (
        f"## Yahoo Finance News for {ticker.upper()}, from "
        f"{start_dt.strftime('%Y-%m-%d')} to {curr_date}:\n\n"
        + "\n\n".join(articles)
    )
