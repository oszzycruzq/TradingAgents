"""Pattern scanner: finds the library's patterns on daily bars and measures what happened after them.

Every detector is point-in-time: whether a pattern fires on a day depends only on that day and earlier
ones. Swing highs and lows are used only once the bars that confirm them exist.

Rules are written for the bullish pattern. The bearish twin is found by running the same rules on the
chart turned upside down.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

from tradingagents.teaching.patterns import PATTERNS

from .market import _cached

YEARS = 5
RECENT_BARS = 10       # "on the chart now" means it fired within this many trading days
CHART_BARS = 130
HORIZONS = (5, 20)
MIN_BARS = 60
FEW = 20               # fewer past cases than this says very little
SWING = 4              # bars on each side that confirm a swing high or low

LIBRARY = {p["id"]: p for p in PATTERNS if p["family"] != "options"}

# Bullish rule -> (pattern on the chart, pattern on the upside-down chart)
TWINS = {
    "dragonfly": ("dragonfly-doji", "gravestone-doji"), "hammer": ("hammer", "shooting-star"),
    "inv-hammer": ("inverted-hammer", "hanging-man"), "marubozu": ("bullish-marubozu", "bearish-marubozu"),
    "engulfing": ("bullish-engulfing", "bearish-engulfing"), "harami": ("bullish-harami", "bearish-harami"),
    "piercing": ("piercing-line", "dark-cloud-cover"), "tweezer": ("tweezer-bottom", "tweezer-top"),
    "star": ("morning-star", "evening-star"), "soldiers": ("three-white-soldiers", "three-black-crows"),
    "inside": ("three-inside-up", "three-inside-down"), "methods": ("rising-three-methods", "falling-three-methods"),
    "double": ("double-bottom", "double-top"), "triple": ("triple-bottom", "triple-top"),
    "hs": ("inverse-head-and-shoulders", "head-and-shoulders"), "triangle": ("ascending-triangle", "descending-triangle"),
    "symmetrical": ("symmetrical-triangle-up", "symmetrical-triangle-down"), "wedge": ("falling-wedge", "rising-wedge"),
    "rectangle": ("rectangle-breakout", "rectangle-breakdown"), "flag": ("bull-flag", "bear-flag"),
    "divergence": ("bullish-divergence", "bearish-divergence"), "gap": ("gap-up", "gap-down"),
    "extreme": ("new-52-week-high", "new-52-week-low"),
}


class PricesUnavailable(Exception):
    """The price source failed, as opposed to not knowing the ticker."""


# ---------- indicators ----------

def _atr(df: pd.DataFrame) -> pd.Series:
    prev = df["Close"].shift()
    tr = pd.concat([df["High"] - df["Low"], (df["High"] - prev).abs(), (df["Low"] - prev).abs()], axis=1).max(axis=1)
    return tr.rolling(14, min_periods=5).mean()


def _rsi(close: pd.Series) -> pd.Series:
    move = close.diff()
    gain = move.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    loss = (-move.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    return 100 * gain / (gain + loss).replace(0, np.nan)


def _crosses(a, b) -> pd.Series:
    """True on the day `a` moves from at-or-below `b` to above it."""
    gap = a - b
    return (gap > 0) & (gap.shift() <= 0)


def _fresh(hit: pd.Series, bars: int) -> pd.Series:
    """Keep a hit only when there was none in the previous `bars` days."""
    return hit & (hit.shift(fill_value=False).rolling(bars, min_periods=1).sum() == 0)


def _upside_down(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"Open": -df["Open"], "High": -df["Low"], "Low": -df["High"], "Close": -df["Close"],
                         "Volume": df["Volume"]})


# ---------- candlesticks ----------

def _candle_rules(df: pd.DataFrame) -> dict[str, tuple[pd.Series, int]]:
    """Bullish candlestick rules as {rule: (hits, number of candles)}."""
    o, h, lo, c = df["Open"], df["High"], df["Low"], df["Close"]
    body, span = (c - o).abs(), h - lo
    upper, lower = h - np.maximum(o, c), np.minimum(o, c) - lo
    usual = body.rolling(14, min_periods=10).mean().shift()  # typical body before this candle
    atr = _atr(df).shift()
    up, down = c > o, c < o
    real = span >= 0.5 * atr  # ignore candles on days that barely traded
    average = c.rolling(10).mean()

    def after_fall(first):
        """The trend was down on the day before the pattern's first candle (`first` bars ago)."""
        return ((c < average) & (c < c.shift(5))).shift(first + 1, fill_value=False)

    def after_rise(first):
        return ((c > average) & (c > c.shift(5))).shift(first + 1, fill_value=False)

    big_down1 = (down & (body >= usual)).shift(1, fill_value=False)
    big_down2 = (down & (body >= usual)).shift(2, fill_value=False)
    o1, c1, o2, c2 = o.shift(1), c.shift(1), o.shift(2), c.shift(2)
    harami = big_down1 & up & (o >= c1) & (c <= o1) & (body <= 0.5 * body.shift(1))

    soldier = up & (body >= 0.7 * usual) & (upper <= 0.3 * span)
    step = soldier & (c > c1) & (o >= o1) & (o <= c1)

    rest = pd.Series(True, index=df.index)
    for k in (1, 2, 3):
        rest &= (h.shift(k) <= h.shift(4)) & (lo.shift(k) >= lo.shift(4)) & (body.shift(k) <= 0.5 * body.shift(4))

    return {
        "dragonfly": (real & (body <= 0.1 * span) & (upper <= 0.1 * span) & (lower >= 0.6 * span) & after_fall(0), 1),
        "hammer": (real & (body > 0.1 * span) & (lower >= 2 * body) & (upper <= 0.1 * span) & after_fall(0), 1),
        "inv-hammer": (real & (body > 0.1 * span) & (upper >= 2 * body) & (lower <= 0.1 * span) & after_fall(0), 1),
        "marubozu": (up & (body >= 0.9 * span) & (body >= 1.5 * usual), 1),
        "engulfing": (down.shift(1, fill_value=False) & up & (o <= c1) & (c >= o1) & (body > body.shift(1)) & after_fall(1), 2),
        "harami": (harami & after_fall(1), 2),
        "piercing": (big_down1 & up & (o < c1) & (c > (o1 + c1) / 2) & (c < o1) & after_fall(1), 2),
        "tweezer": (down.shift(1, fill_value=False) & up & ((lo - lo.shift(1)).abs() <= 0.05 * atr) & after_fall(1), 2),
        "star": (big_down2 & (body.shift(1) <= 0.5 * body.shift(2)) & ((o1 + c1) / 2 <= c2) & up & (c > (o2 + c2) / 2) & after_fall(2), 3),
        "soldiers": (soldier.shift(2, fill_value=False) & step.shift(1, fill_value=False) & step, 3),
        "inside": (harami.shift(1, fill_value=False) & up & (c > o2) & after_fall(2), 3),
        "methods": ((up & (body >= usual)).shift(4, fill_value=False) & rest & up & (c > c.shift(4)) & after_rise(4), 5),
    }


def _neutral_candles(df: pd.DataFrame) -> dict[str, tuple[pd.Series, int]]:
    o, h, lo, c = df["Open"], df["High"], df["Low"], df["Close"]
    body, span = (c - o).abs(), h - lo
    upper, lower = h - np.maximum(o, c), np.minimum(o, c) - lo
    real = span >= 0.5 * _atr(df).shift()
    return {
        "doji": (real & (body <= 0.1 * span) & (upper > 0.1 * span) & (lower > 0.1 * span), 1),
        "spinning-top": (real & (body > 0.1 * span) & (body <= 0.3 * span) & (upper >= 0.3 * span) & (lower >= 0.3 * span), 1),
    }


# ---------- chart patterns ----------

def _swings(high: np.ndarray, low: np.ndarray):
    """Yield, for each bar, the alternating swing points known by then as [(bar, price, 'H' or 'L')]."""
    points: list[tuple[int, float, str]] = []
    for i in range(len(high)):
        j = i - SWING
        if j >= SWING:
            left, right = slice(j - SWING, j), slice(j + 1, i + 1)
            for kind, price, is_swing in (
                ("H", high[j], high[j] > high[left].max() and high[j] >= high[right].max()),
                ("L", low[j], low[j] < low[left].min() and low[j] <= low[right].min()),
            ):
                if not is_swing:
                    continue
                if points and points[-1][2] == kind:  # keep the more extreme of two in a row
                    if (price > points[-1][1]) == (kind == "H"):
                        points[-1] = (j, price, kind)
                else:
                    points.append((j, price, kind))
        yield i, points


def _shapes(df: pd.DataFrame, rsi: pd.Series, include_cup: bool) -> list[tuple[str, int, list]]:
    """Bullish chart patterns as (rule, bar it fired on, outline points)."""
    high, low, close = (df[k].to_numpy(float) for k in ("High", "Low", "Close"))
    atr, rsi = _atr(df).to_numpy(float), rsi.to_numpy(float)
    found, used = [], set()

    def fire(rule, i, points):
        # Once per structure: the last swing can still move, so key on a swing that is settled.
        key = (rule, points[0][0]) if rule in ("flag", "cup", "divergence") else (rule, points[-3][0])
        if key not in used:
            used.add(key)
            found.append((rule, i, [(int(x), float(y)) for x, y in points]))

    def broke_out(i, start, level):
        """Closed above `level` now, for the first time since `start` (or just before the last swing was confirmed)."""
        if close[i] <= level(i):
            return False
        first = next(b for b in range(start + 1, i + 1) if close[b] > level(b))
        return i - first <= SWING

    for i, pts in _swings(high, low):
        a = atr[i]
        if not np.isfinite(a) or a <= 0:
            continue
        if include_cup:
            _cup(i, high, low, close, fire)
        _flag(i, high, low, close, atr, fire)
        if len(pts) < 4 or pts[-1][2] != "L" or i - pts[-1][0] > 40:
            continue
        last = pts[-1][0]
        # The last swings, oldest first, ending on a low: ... h0 l1 h1 l2
        (h0x, h0, _), (l1x, l1, _), (h1x, h1, _), (l2x, l2, _) = pts[-4:]

        if i == last + SWING and l2 < l1 and rsi[l1x] < 40 and rsi[l2x] >= rsi[l1x] + 3 and l2x - l1x <= 60:
            fire("divergence", i, [(l1x, l1), (l2x, l2)])

        if last - h0x > 130:
            continue

        def flat(level):
            return lambda _b, level=level: level

        def through(x1, y1, x2, y2):
            return lambda b, x1=x1, y1=y1, x2=x2, y2=y2: y1 + (y2 - y1) * (b - x1) / (x2 - x1)

        five = len(pts) >= 6 and last - pts[-5][0] <= 130
        if five:
            (_, before, _), (l0x, l0, _) = pts[-6], pts[-5]
            outline = [(l0x, l0), (h0x, h0), (l1x, l1), (h1x, h1), (l2x, l2)]
            lows = (l0, l1, l2)
            fell = before - l0 >= 0.8 * (min(h0, h1) - l0)
            if fell and max(lows) - min(lows) <= 1.2 * a and min(h0, h1) - max(lows) >= 2.5 * a:
                if broke_out(i, last, flat(max(h0, h1))):
                    fire("triple", i, [*outline, (i, close[i])])
                    continue
            elif fell and min(l0, l2) - l1 >= 1.5 * a and abs(l0 - l2) <= 2.5 * a and abs(h0 - h1) <= 2.5 * a \
                    and min(h0, h1) - max(l0, l2) >= 1.5 * a and broke_out(i, last, through(h0x, h0, h1x, h1)):
                fire("hs", i, [*outline, (i, close[i])])
                continue

        outline = [(h0x, h0), (l1x, l1), (h1x, h1), (l2x, l2), (i, close[i])]
        flat_highs, flat_lows = abs(h0 - h1) <= 1.2 * a, abs(l1 - l2) <= 1.2 * a
        if flat_lows and 10 <= l2x - l1x <= 90 and h1 - max(l1, l2) >= 2 * a and h0 - h1 >= 1.2 * a:
            if broke_out(i, last, flat(h1)):
                fire("double", i, outline)
        elif flat_highs and flat_lows and min(h0, h1) - max(l1, l2) >= 2.5 * a:
            if broke_out(i, last, flat(max(h0, h1))):
                fire("rectangle", i, outline)
        elif flat_highs and l2 - l1 >= 1.5 * a:
            if broke_out(i, last, flat(max(h0, h1))):
                fire("triangle", i, outline)
        elif h0 - h1 >= 1.5 * a and l2 - l1 >= 1.5 * a:
            if broke_out(i, last, through(h0x, h0, h1x, h1)):
                fire("symmetrical", i, outline)
        elif h0 - h1 >= 1.5 * a and l1 - l2 >= 1 * a and h0 - l1 >= 3 * a:
            top, floor = (h1 - h0) / (h1x - h0x), (l2 - l1) / (l2x - l1x)
            if top < 1.3 * floor and broke_out(i, last, through(h0x, h0, h1x, h1)):
                fire("wedge", i, outline)
    return found


def _flag(i, high, low, close, atr, fire):
    for rest in range(5, 16):
        top = i - rest
        start = top - 10
        if start < 15 or close[i] <= high[top]:
            continue
        if high[top] < high[start:i].max():
            continue
        base = start + int(low[start:top + 1].argmin())
        pole = high[top] - low[base]
        dip = low[top + 1:i].min()
        if pole >= 5 * atr[start] and base < top and high[top] - dip <= 0.5 * pole:
            fire("flag", i, [(base, low[base]), (top, high[top]), (top + 1 + int(low[top + 1:i].argmin()), dip), (i, close[i])])
            return


def _cup(i, high, low, close, fire):
    for handle in range(5, 21):
        right = i - handle
        if right < 40 or close[i] <= high[right] or high[right] < high[right - 5:i].max():
            continue
        window = np.arange(max(5, right - 130), right - 29)
        # Left rim: a high about level with the right one, with nothing higher in between.
        for left in window[::-1]:
            rim = high[left]
            if abs(rim / high[right] - 1) > 0.03 or rim < high[left - 5:left + 6].max():
                continue
            inside = low[left:right]
            if high[left + 1:right].max() > max(rim, high[right]):
                break
            bottom = left + int(inside.argmin())
            depth = rim - low[bottom]
            place = (bottom - left) / (right - left)
            lower_part = (close[left:right] <= low[bottom] + depth / 3).mean()
            dip = low[right + 1:i].min()
            if 0.10 <= depth / rim <= 0.40 and 0.2 <= place <= 0.8 and lower_part >= 0.25 \
                    and high[right] - dip <= 0.5 * depth and close[i] > max(rim, high[right]):
                fire("cup", i, [(left, rim), (bottom, low[bottom]), (right, high[right]),
                                (right + 1 + int(low[right + 1:i].argmin()), dip), (i, close[i])])
                return
            break
        return


# ---------- all together ----------

def detect(df: pd.DataFrame) -> list[dict]:
    """Every pattern in the bars, oldest first: {id, bar, start, points}."""
    df = df.reset_index(drop=True)
    events = []

    def add(pattern, hits, length=1):
        for i in np.flatnonzero(hits.fillna(False).to_numpy(bool)):
            events.append({"id": pattern, "bar": int(i), "start": max(0, int(i) - length + 1), "points": []})

    close, rsi = df["Close"], _rsi(df["Close"])
    for side, bars, side_rsi in ((0, df, rsi), (1, _upside_down(df), 100 - rsi)):
        for rule, (hits, length) in _candle_rules(bars).items():
            add(TWINS[rule][side], hits, length)
        gap = bars["Low"] - bars["High"].shift()
        add(TWINS["gap"][side], (gap > 0) & (gap >= 0.5 * _atr(bars).shift()), 2)
        old = bars["High"].shift().rolling(252).max()
        add(TWINS["extreme"][side], _fresh(bars["Close"] > old, 21))
        for rule, i, points in _shapes(bars, side_rsi, include_cup=side == 0):
            name = "cup-and-handle" if rule == "cup" else TWINS[rule][side]
            sign = -1 if side else 1
            events.append({"id": name, "bar": i, "start": points[0][0], "points": [(x, sign * y) for x, y in points]})
    for name, (hits, length) in _neutral_candles(df).items():
        add(name, hits, length)

    sma50, sma200 = close.rolling(50).mean(), close.rolling(200).mean()
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    trigger = macd.ewm(span=9, adjust=False).mean()
    warm = pd.Series(np.arange(len(df)) >= 35, index=df.index)
    add("golden-cross", _crosses(sma50, sma200))
    add("death-cross", _crosses(sma200, sma50))
    add("above-200-day", _crosses(close, sma200))
    add("below-200-day", _crosses(sma200, close))
    add("rsi-oversold", _crosses(rsi, 30))
    add("rsi-overbought", _crosses(-rsi, -70))
    add("macd-bullish-cross", _crosses(macd, trigger) & warm)
    add("macd-bearish-cross", _crosses(trigger, macd) & warm)
    width = 4 * close.rolling(20).std() / close.rolling(20).mean()
    add("bollinger-squeeze", _fresh(width <= width.rolling(126).min(), 21))
    usual = df["Volume"].rolling(50).mean().shift()
    add("volume-spike", (usual > 0) & (df["Volume"] >= 3 * usual))
    return sorted(events, key=lambda e: (e["bar"], e["id"]))


# ---------- what happened next ----------

def _moves(close: np.ndarray, days: int) -> np.ndarray:
    """Percent change over the next `days` bars for every bar that has them."""
    return (close[days:] / close[:-days] - 1) * 100 if len(close) > days else np.array([])


def _summary(moves: np.ndarray, bias: str) -> dict:
    """`hit_pct` is how often the price went the way the pattern expects (None for neutral patterns)."""
    if not len(moves):
        return {"n": 0, "avg_pct": None, "size_pct": None, "hit_pct": None}
    hit = None if bias == "neutral" else float(((moves > 0) if bias == "bullish" else (moves < 0)).mean() * 100)
    return {"n": len(moves), "avg_pct": round(float(moves.mean()), 2), "size_pct": round(float(np.abs(moves).mean()), 2),
            "hit_pct": None if hit is None else round(hit)}


def track_record(close: np.ndarray, events: list[dict]) -> dict[str, dict]:
    """Per pattern and horizon: the moves after it, next to the moves after any day (`usual`)."""
    by_id: dict[str, list[int]] = {pid: [] for pid in LIBRARY}
    for e in events:
        by_id[e["id"]].append(e["bar"])
    out = {}
    every = {d: _moves(close, d) for d in HORIZONS}
    for pid, bars in by_id.items():
        bias = LIBRARY[pid]["bias"]
        out[pid] = {"count": len(bars), "after": {
            d: {**_summary(every[d][[b for b in bars if b < len(every[d])]], bias), "usual": _summary(every[d], bias)}
            for d in HORIZONS}}
    return out


def _finished_today(ticker: str, now: datetime) -> bool:
    """Whether today's daily bar is final. Round-the-clock markets never count until tomorrow."""
    around_the_clock = ticker.endswith(("-USD", "=X", "=F"))
    return not around_the_clock and (now.hour, now.minute) >= (16, 15)


def daily_bars(ticker: str, end_date: str) -> pd.DataFrame:
    now = datetime.now(ZoneInfo("America/New_York"))
    today = now.strftime("%Y-%m-%d")
    # An unfinished day would show patterns that vanish by the close, so leave it out.
    last = end_date if end_date < today or (end_date == today and _finished_today(ticker, now)) else \
        (now - timedelta(days=1)).strftime("%Y-%m-%d")

    def load():
        end = datetime.strptime(last, "%Y-%m-%d") + timedelta(days=1)
        start = end - timedelta(days=round(365.25 * YEARS))
        try:
            df = yf.Ticker(ticker).history(start=start.strftime("%Y-%m-%d"), end=end.strftime("%Y-%m-%d"), auto_adjust=True)
        except Exception as exc:
            # yfinance raises a 404 for a ticker it doesn't know, through whichever HTTP client it uses.
            if getattr(getattr(exc, "response", None), "status_code", None) == 404:
                return pd.DataFrame()
            raise PricesUnavailable("Yahoo Finance didn't answer. Try again in a minute.") from exc
        if df.empty:
            return df
        df = df.dropna(subset=["Open", "High", "Low", "Close"]).reset_index()
        df["Date"] = pd.to_datetime(df["Date"]).dt.tz_localize(None)
        return df[["Date", "Open", "High", "Low", "Close", "Volume"]]

    return _cached(("patterns", ticker, last), load)


def scan(ticker: str, end_date: str) -> dict | None:
    """Patterns that fired recently as of `end_date`, and the track record of each on this ticker."""
    df = daily_bars(ticker, end_date)
    if len(df) < MIN_BARS:
        return None
    events = detect(df)
    dates = [d.strftime("%Y-%m-%d") for d in df["Date"]]
    offset = max(0, len(df) - CHART_BARS)

    latest = {}
    for e in events:
        if e["bar"] >= len(df) - RECENT_BARS:
            latest[e["id"]] = e  # events are oldest first, so the newest wins
    recent = [{"id": e["id"], "date": dates[e["bar"]], "days_ago": len(df) - 1 - e["bar"],
               # Positions are on the returned bars; a long pattern can start before them.
               "bar": e["bar"] - offset, "start": max(0, e["start"] - offset),
               "points": [[x - offset, round(y, 4)] for x, y in e["points"] if x >= offset]}
              for e in sorted(latest.values(), key=lambda e: (-e["bar"], e["id"]))]
    tail = df.iloc[offset:]
    return {
        "ticker": ticker, "as_of": dates[-1], "since": dates[0], "recent_days": RECENT_BARS, "few": FEW,
        "horizons": list(HORIZONS),
        "bars": [[d, *(round(float(v), 4) for v in row)] for d, row in
                 zip(dates[offset:], tail[["Open", "High", "Low", "Close"]].to_numpy(), strict=True)],
        "recent": recent, "record": track_record(df["Close"].to_numpy(float), events),
    }
