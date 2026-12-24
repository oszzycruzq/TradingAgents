"""
TradingAgents Sentiment Dashboard
Run with: streamlit run dashboard/app.py
"""

# The project path and .env must be loaded before the imports that use them.
# ruff: noqa: E402

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv

load_dotenv()

from datetime import date

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from tradingagents.dataflows.bloomberg_utils import get_bloomberg_news
from tradingagents.dataflows.google_news_rss_utils import get_google_news_rss
from tradingagents.dataflows.sentiment_utils import (
    analyze_articles_sentiment,
    parse_articles_from_news_str,
)
from tradingagents.dataflows.tradingview_utils import get_tradingview_analysis
from tradingagents.dataflows.wsj_utils import get_wsj_news
from tradingagents.dataflows.yahoo_news_utils import get_yahoo_finance_news

# ── Page config ──────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="TradingAgents Dashboard",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .block-container { padding-top: 1.5rem; }
    .metric-label { font-size: 0.8rem; }
    .bullish  { color: #00cc66; font-weight: bold; }
    .bearish  { color: #ff4444; font-weight: bold; }
    .neutral  { color: #ffaa00; font-weight: bold; }
</style>
""", unsafe_allow_html=True)

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.title("📊 TradingAgents")
    st.caption("Sentiment & Technical Dashboard")
    st.divider()

    ticker = st.text_input("Ticker Symbol", value="AAPL").strip().upper()
    analysis_date = st.date_input("Analysis Date", value=date.today())
    look_back = st.slider("News Look-Back (days)", min_value=1, max_value=30, value=7)
    tv_interval = st.selectbox("TradingView Interval", ["1d", "4h", "1h", "1w"], index=0)

    st.divider()
    run_btn = st.button("🔍 Analyze", use_container_width=True, type="primary")

# ── Helpers ───────────────────────────────────────────────────────────────────

@st.cache_data(ttl=300, show_spinner=False)
def fetch_news(ticker, curr_date_str, look_back):
    sections = []
    for fn, args in [
        (get_google_news_rss,   (ticker, curr_date_str, look_back)),
        (get_yahoo_finance_news,(ticker, curr_date_str, look_back)),
        (get_bloomberg_news,    (ticker, curr_date_str, look_back)),
        (get_wsj_news,          (ticker, curr_date_str, look_back)),
    ]:
        try:
            r = fn(*args)
            if r:
                sections.append(r)
        except Exception:
            pass
    return "\n\n".join(sections)


@st.cache_data(ttl=300, show_spinner=False)
def fetch_sentiment(ticker, curr_date_str, look_back):
    raw = fetch_news(ticker, curr_date_str, look_back)
    articles = parse_articles_from_news_str(raw)
    if not articles:
        return None
    return analyze_articles_sentiment(ticker, articles)


@st.cache_data(ttl=300, show_spinner=False)
def fetch_tradingview(ticker, interval):
    return get_tradingview_analysis(ticker, interval)


def sentiment_gauge(score: float, label: str):
    """Plotly gauge from -1 (bearish) to +1 (bullish)."""
    color = "#00cc66" if score > 0.15 else ("#ff4444" if score < -0.15 else "#ffaa00")
    fig = go.Figure(go.Indicator(
        mode="gauge+number+delta",
        value=score,
        delta={"reference": 0, "valueformat": ".3f"},
        number={"valueformat": ".3f", "font": {"size": 28}},
        title={"text": label, "font": {"size": 14}},
        gauge={
            "axis": {"range": [-1, 1], "tickwidth": 1},
            "bar":  {"color": color, "thickness": 0.25},
            "steps": [
                {"range": [-1, -0.15], "color": "#ff4444"},
                {"range": [-0.15, 0.15], "color": "#ffaa00"},
                {"range": [0.15, 1],   "color": "#00cc66"},
            ],
            "threshold": {
                "line": {"color": "white", "width": 3},
                "thickness": 0.75,
                "value": score,
            },
        },
    ))
    fig.update_layout(height=220, margin={"t": 40, "b": 10, "l": 20, "r": 20})
    return fig


def tv_bar_chart(data: dict):
    """Plotly bar showing BUY / NEUTRAL / SELL signal counts."""
    counts = [data["buy"], data["neutral"], data["sell"]]
    labels = ["BUY", "NEUTRAL", "SELL"]
    colors = ["#00cc66", "#ffaa00", "#ff4444"]
    fig = go.Figure(go.Bar(
        x=labels, y=counts,
        marker_color=colors,
        text=counts, textposition="outside",
    ))
    fig.update_layout(
        title="Signal Count",
        yaxis_title="Indicators",
        height=250,
        margin={"t": 40, "b": 10, "l": 10, "r": 10},
        showlegend=False,
    )
    return fig


def sentiment_distribution_pie(report):
    labels = ["Bullish", "Neutral", "Bearish"]
    values = [report["bullish_count"], report["neutral_count"], report["bearish_count"]]
    colors = ["#00cc66", "#ffaa00", "#ff4444"]
    fig = go.Figure(go.Pie(
        labels=labels, values=values,
        marker_colors=colors,
        hole=0.4,
        textinfo="label+percent",
    ))
    fig.update_layout(height=250, margin={"t": 10, "b": 10, "l": 10, "r": 10}, showlegend=False)
    return fig


# ── Main content ──────────────────────────────────────────────────────────────

st.title("📈 TradingAgents Dashboard")

if not run_btn:
    st.info("Enter a ticker in the sidebar and click **Analyze** to start.")
    st.stop()

curr_date_str = analysis_date.strftime("%Y-%m-%d")

# ── Fetch data ────────────────────────────────────────────────────────────────
with st.spinner(f"Fetching data for **{ticker}** on {curr_date_str}…"):
    sentiment_report = fetch_sentiment(ticker, curr_date_str, look_back)
    tv_data          = fetch_tradingview(ticker, tv_interval)

# ── Top metrics row ───────────────────────────────────────────────────────────
st.subheader(f"{ticker} — {curr_date_str}")
col1, col2, col3, col4, col5 = st.columns(5)

if sentiment_report:
    overall = sentiment_report["overall_sentiment"]
    score   = sentiment_report["overall_score"]
    color_class = overall  # matches CSS class
    col1.metric("Overall Sentiment", overall.upper())
    col2.metric("Sentiment Score",   f"{score:+.3f}")
    col3.metric("Articles Analyzed", len(sentiment_report["articles"]))
    col4.metric("Bullish",  sentiment_report["bullish_count"])
    col5.metric("Bearish",  sentiment_report["bearish_count"])
else:
    col1.warning("No sentiment data")

st.divider()

# ── Tabs ──────────────────────────────────────────────────────────────────────
tab_sent, tab_ta, tab_news = st.tabs(["📊 Sentiment", "📉 Technical Analysis", "📰 News Feed"])

# ── Tab 1: Sentiment ──────────────────────────────────────────────────────────
with tab_sent:
    if sentiment_report:
        g1, g2 = st.columns([1, 1])
        with g1:
            st.plotly_chart(
                sentiment_gauge(sentiment_report["overall_score"], f"{ticker} Sentiment Score"),
                use_container_width=True,
            )
        with g2:
            st.plotly_chart(
                sentiment_distribution_pie(sentiment_report),
                use_container_width=True,
            )

        # Score distribution histogram
        scores = [a["score"] for a in sentiment_report["articles"]]
        if scores:
            fig_hist = px.histogram(
                x=scores, nbins=20,
                color_discrete_sequence=["#4f8ef7"],
                labels={"x": "Sentiment Score"},
                title="Distribution of Article Scores",
            )
            fig_hist.add_vline(x=0, line_dash="dash", line_color="white")
            fig_hist.update_layout(height=220, margin={"t": 40, "b": 10})
            st.plotly_chart(fig_hist, use_container_width=True)
    else:
        st.warning(f"No news articles found for **{ticker}** in the selected window.")

# ── Tab 2: TradingView TA ─────────────────────────────────────────────────────
with tab_ta:
    if tv_data:
        rec = tv_data["recommendation"]
        rec_color = (
            "#00cc66" if "BUY" in rec and "STRONG" not in rec
            else "#00ff99" if "STRONG_BUY" in rec
            else "#ff4444" if "STRONG_SELL" in rec
            else "#ff8888" if "SELL" in rec
            else "#ffaa00"
        )

        st.markdown(
            f"<h3 style='color:{rec_color}'>TradingView: {rec}</h3>",
            unsafe_allow_html=True,
        )

        ta_col1, ta_col2 = st.columns([1, 2])
        with ta_col1:
            st.plotly_chart(tv_bar_chart(tv_data), use_container_width=True)

        with ta_col2:
            ind = tv_data["indicators"]
            if ind:
                df_ind = pd.DataFrame(
                    [(k, round(v, 4)) for k, v in ind.items()],
                    columns=["Indicator", "Value"],
                )
                st.dataframe(df_ind, use_container_width=True, hide_index=True)
    else:
        st.warning(f"TradingView data unavailable for **{ticker}**. The ticker may not be listed on a supported US exchange.")

# ── Tab 3: News Feed ──────────────────────────────────────────────────────────
with tab_news:
    if sentiment_report and sentiment_report["articles"]:
        badge = {"bullish": "🟢", "bearish": "🔴", "neutral": "🟡"}

        # Sort by score descending (most bullish first)
        articles = sorted(
            sentiment_report["articles"],
            key=lambda a: a["score"],
            reverse=True,
        )

        for art in articles:
            b = badge.get(art["sentiment"], "⚪")
            score_str = f"{art['score']:+.2f}"
            with st.expander(
                f"{b} [{art['sentiment'].upper()} {score_str}]  {art['title']}",
                expanded=False,
            ):
                cols = st.columns([2, 2, 6])
                cols[0].write(f"**Date:** {art['date']}")
                cols[1].write(f"**Source:** {art['source']}")
                cols[2].write(f"**Analysis:** {art['reason']}")
    else:
        st.warning(f"No news articles found for **{ticker}** in the selected window.")
