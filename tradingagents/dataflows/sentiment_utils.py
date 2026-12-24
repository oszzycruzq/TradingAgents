import json
import os
from concurrent.futures import ThreadPoolExecutor
from typing import TypedDict

import anthropic


class ArticleSentiment(TypedDict):
    title: str
    source: str
    date: str
    sentiment: str   # "bullish" | "bearish" | "neutral"
    score: float     # -1.0 (very bearish) to +1.0 (very bullish)
    reason: str


class SentimentReport(TypedDict):
    ticker: str
    overall_sentiment: str   # "bullish" | "bearish" | "neutral"
    overall_score: float
    bullish_count: int
    bearish_count: int
    neutral_count: int
    articles: list[ArticleSentiment]
    summary: str


_SYSTEM_PROMPT = """\
You are a financial analyst specializing in sentiment analysis for trading.
Given a news headline and snippet, determine the market sentiment for the \
named stock or the broader market.

Rules:
- bullish  = positive outlook, price likely to rise
- bearish  = negative outlook, price likely to fall
- neutral  = no clear directional bias

Always respond with valid JSON only — no extra text."""

_USER_TEMPLATE = """\
Ticker: {ticker}
Headline: {title}
Snippet: {snippet}

Respond with ONLY this JSON (no markdown, no extra text):
{{"sentiment": "bullish" | "bearish" | "neutral", "score": <float -1.0 to 1.0>, "reason": "<one sentence max>"}}"""


def _analyze_single(client: anthropic.Anthropic, ticker: str, title: str, snippet: str) -> dict:
    """Call Claude to score a single article. Returns dict with sentiment/score/reason."""
    try:
        msg = client.messages.create(
            model="claude-haiku-5-5",
            max_tokens=1024,
            system=_SYSTEM_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": _USER_TEMPLATE.format(
                        ticker=ticker, title=title, snippet=snippet[:400]
                    ),
                }
            ],
        )
        raw = next(b.text for b in msg.content if b.type == "text").strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        result = json.loads(raw)
        result["score"] = max(-1.0, min(1.0, float(result.get("score", 0.0))))
        return result
    except Exception:
        return {"sentiment": "neutral", "score": 0.0, "reason": "Analysis unavailable."}


def analyze_articles_sentiment(
    ticker: str,
    articles: list[dict],
) -> SentimentReport:
    """
    Run Claude sentiment analysis on a list of news articles.

    Args:
        ticker:   Stock ticker, used as context for each analysis call.
        articles: List of dicts with keys: title, source, date, snippet (or summary).

    Returns:
        SentimentReport with per-article scores and an aggregated verdict.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise OSError("ANTHROPIC_API_KEY not set.")

    client = anthropic.Anthropic(api_key=api_key)

    def _score(art):
        snippet = art.get("snippet", art.get("summary", ""))
        return _analyze_single(client, ticker, art.get("title", ""), snippet)

    # Score articles in parallel; one request per article is slow in sequence.
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(_score, articles))

    scored: list[ArticleSentiment] = []
    for art, result in zip(articles, results, strict=True):
        title = art.get("title", "")

        scored.append(
            ArticleSentiment(
                title    = title,
                source   = art.get("source", ""),
                date     = art.get("date", ""),
                sentiment= result["sentiment"],
                score    = result["score"],
                reason   = result.get("reason", ""),
            )
        )

    if not scored:
        return SentimentReport(
            ticker=ticker, overall_sentiment="neutral", overall_score=0.0,
            bullish_count=0, bearish_count=0, neutral_count=0,
            articles=[], summary="No articles to analyze.",
        )

    bullish_count = sum(1 for a in scored if a["sentiment"] == "bullish")
    bearish_count = sum(1 for a in scored if a["sentiment"] == "bearish")
    neutral_count = sum(1 for a in scored if a["sentiment"] == "neutral")
    avg_score     = sum(a["score"] for a in scored) / len(scored)

    if avg_score >= 0.15:
        overall = "bullish"
    elif avg_score <= -0.15:
        overall = "bearish"
    else:
        overall = "neutral"

    summary = (
        f"{ticker.upper()} sentiment ({len(scored)} articles): "
        f"{bullish_count} bullish, {neutral_count} neutral, {bearish_count} bearish. "
        f"Average score: {avg_score:+.2f}. Overall: {overall.upper()}."
    )

    return SentimentReport(
        ticker           = ticker,
        overall_sentiment= overall,
        overall_score    = round(avg_score, 3),
        bullish_count    = bullish_count,
        bearish_count    = bearish_count,
        neutral_count    = neutral_count,
        articles         = scored,
        summary          = summary,
    )


def parse_articles_from_news_str(news_str: str) -> list[dict]:
    """
    Parse the formatted news string (as produced by our RSS utils) into
    a list of article dicts ready for sentiment analysis.
    """
    articles = []
    if not news_str:
        return articles

    blocks = news_str.split("### ")
    for block in blocks[1:]:   # skip header
        lines = block.strip().split("\n", 1)
        if not lines:
            continue
        header  = lines[0]
        snippet = lines[1].strip() if len(lines) > 1 else ""

        # Parse "Title (date) [Source]"
        date, source = "", ""
        title = header
        if "(" in header and ")" in header:
            pre, rest = header.rsplit("(", 1)
            date_part, rest2 = rest.split(")", 1)
            title  = pre.strip()
            date   = date_part.strip()
            source = rest2.strip().strip("[]")

        articles.append({"title": title, "date": date, "source": source, "snippet": snippet})

    return articles
