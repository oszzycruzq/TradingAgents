"""Tests for the pattern library and scanner. Run: python -m unittest discover tests -v"""

import json
import unittest
from datetime import datetime
from unittest import mock

import numpy as np
import pandas as pd
from fastapi import HTTPException

from tradingagents.teaching.patterns import FAMILIES, PATTERNS, pattern_library, payoff
from tradingagents.teaching.strategies import DIFFICULTIES
from tradingagents.teaching.tutor import build_messages
from webapp import patterns, server

BY_ID = {p["id"]: p for p in PATTERNS}


def frame(bars, volume=1000.0) -> pd.DataFrame:
    df = pd.DataFrame(bars, columns=["Open", "High", "Low", "Close"], dtype=float)
    df["Volume"] = volume
    df.insert(0, "Date", pd.bdate_range("2021-01-04", periods=len(df)))
    return df


def candle_frame(diagram) -> pd.DataFrame:
    """The diagram's candles after 30 days that trend into them."""
    first = diagram["bars"][0][0]
    step = 4 if diagram["bars"][1][3] < diagram["bars"][0][3] else -4
    lead = []
    for k in range(30, 0, -1):
        o, c = first + step * k, first + step * (k - 1)
        lead.append([o, max(o, c) + 1, min(o, c) - 1, c])
    return frame(lead + diagram["bars"])


def line_frame(diagram) -> pd.DataFrame:
    """Daily bars that follow the diagram's line, after 30 days drifting the other way (so it starts at a swing)."""
    xs, ys = zip(*diagram["points"], strict=True)
    path = np.interp(np.arange(xs[-1] + 1), xs, ys)
    drift = -np.sign(path[1] - path[0]) * 0.5
    path = np.concatenate([path[0] - drift * np.arange(30, 0, -1), path]) + 100
    opens = np.concatenate([path[:1], path[:-1]])
    return frame(np.column_stack([opens, np.maximum(opens, path) + 0.6, np.minimum(opens, path) - 0.6, path]))


def random_walk(seed, n=900) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    opens = np.concatenate([[100], close[:-1]]) * np.exp(rng.normal(0, 0.006, n))
    high = np.maximum(opens, close) * np.exp(np.abs(rng.normal(0, 0.007, n)))
    low = np.minimum(opens, close) * np.exp(-np.abs(rng.normal(0, 0.007, n)))
    df = frame(np.column_stack([opens, high, low, close]))
    df["Volume"] = rng.lognormal(10, 0.6, n)
    return df


def fired(df):
    return {e["id"] for e in patterns.detect(df)}


class LibraryTest(unittest.TestCase):
    def test_lessons_are_complete(self):
        lib = pattern_library()
        ids = [p["id"] for p in lib["patterns"]]
        self.assertEqual(len(ids), len(set(ids)))
        families = {f["id"] for f in FAMILIES}
        self.assertEqual({p["family"] for p in lib["patterns"]}, families)
        for p in lib["patterns"]:
            self.assertIn(p["bias"], ("bullish", "bearish", "neutral"))
            self.assertIn(p["difficulty"], DIFFICULTIES)
            for key in ("name", "timeframe", "summary", "fails"):
                self.assertTrue(p[key].strip(), f"{p['id']} is missing {key}")
            for key in ("spot", "act", "wrong", "risk", "diagram"):
                self.assertTrue(p[key], f"{p['id']} is missing {key}")

    def test_candles_are_valid(self):
        for p in PATTERNS:
            for o, h, lo, c in p["diagram"].get("bars", []):
                self.assertTrue(lo <= min(o, c) and h >= max(o, c), p["id"])

    def test_every_diagram_triggers_its_own_detector(self):
        for p in PATTERNS:
            if p["diagram"]["type"] == "candles":
                df = candle_frame(p["diagram"])
                last = {e["id"] for e in patterns.detect(df) if e["bar"] == len(df) - 1}
                self.assertIn(p["id"], last, p["id"])
            elif p["diagram"]["type"] == "line":
                self.assertIn(p["id"], fired(line_frame(p["diagram"])), p["id"])


class OptionsTest(unittest.TestCase):
    def test_known_numbers(self):
        call = BY_ID["long-call"]
        cost = call["legs"][0]["premium"]
        self.assertEqual(call["numbers"], {"max_profit": None, "max_loss": cost, "breakevens": [round(100 + cost, 2)]})
        spread = BY_ID["bull-call-spread"]["numbers"]
        self.assertAlmostEqual(spread["max_profit"] + spread["max_loss"], 10)
        condor = BY_ID["iron-condor"]["numbers"]
        self.assertAlmostEqual(condor["max_profit"] + condor["max_loss"], 5)
        self.assertEqual(len(condor["breakevens"]), 2)
        self.assertIsNone(BY_ID["long-straddle"]["numbers"]["max_profit"])

    def test_breakevens_are_zero_and_limits_hold(self):
        for p in PATTERNS:
            if p["family"] != "options":
                continue
            n = p["numbers"]
            self.assertTrue(n["breakevens"], p["id"])
            for price in n["breakevens"]:
                self.assertAlmostEqual(payoff(p["legs"], price), 0, places=1)
            for price in range(0, 301):
                value = payoff(p["legs"], price)
                if n["max_profit"] is not None:
                    self.assertLessEqual(value, n["max_profit"] + 0.011, p["id"])
                if n["max_loss"] is not None:
                    self.assertGreaterEqual(value, -n["max_loss"] - 0.011, p["id"])


class DetectorTest(unittest.TestCase):
    def test_never_uses_the_future(self):
        df = random_walk(1)
        full = [(e["id"], e["bar"], e["start"], e["points"]) for e in patterns.detect(df)]
        for cut in range(300, 900, 37):
            part = [(e["id"], e["bar"], e["start"], e["points"]) for e in patterns.detect(df.iloc[:cut])]
            self.assertEqual(part, [e for e in full if e[1] < cut], f"history changed at {cut}")

    def test_every_pattern_can_fire(self):
        seen = set()
        for seed in range(40):
            seen |= fired(random_walk(seed))
        drawn = {p["id"] for p in PATTERNS if p["diagram"]["type"] in ("candles", "line")}
        self.assertEqual(set(patterns.LIBRARY) - seen - drawn, set())

    def test_flat_prices_and_missing_volume_are_quiet(self):
        self.assertEqual(fired(frame([[50, 50, 50, 50]] * 300, volume=0)) - {"bollinger-squeeze"}, set())


class TrackRecordTest(unittest.TestCase):
    def test_moves_after_a_pattern(self):
        close = np.array([100.0] * 10 + [110.0] * 30)
        rec = patterns.track_record(close, [{"id": "hammer", "bar": 9}, {"id": "hammer", "bar": 38}, {"id": "shooting-star", "bar": 9}])
        after = rec["hammer"]["after"][5]
        self.assertEqual(rec["hammer"]["count"], 2)
        self.assertEqual((after["n"], after["avg_pct"], after["hit_pct"]), (1, 10.0, 100))  # bar 38 has no 5-day outcome yet
        self.assertEqual(rec["shooting-star"]["after"][5]["hit_pct"], 0)
        self.assertEqual(after["usual"]["n"], 35)
        self.assertEqual(rec["doji"]["after"][5]["n"], 0)


class ScanTest(unittest.TestCase):
    def test_scan_payload(self):
        df = random_walk(3)
        with mock.patch.object(patterns, "daily_bars", return_value=df):
            body = json.loads(json.dumps(patterns.scan("ABC", "2024-06-03"), allow_nan=False))
        self.assertEqual((body["ticker"], len(body["bars"])), ("ABC", patterns.CHART_BARS))
        self.assertEqual(set(body["record"]), set(patterns.LIBRARY))
        self.assertTrue(body["recent"])
        for hit in body["recent"]:
            self.assertLess(hit["days_ago"], patterns.RECENT_BARS)
            self.assertEqual(body["bars"][hit["bar"]][0], hit["date"])
            self.assertLessEqual(hit["start"], hit["bar"])

    def test_too_little_history(self):
        with mock.patch.object(patterns, "daily_bars", return_value=pd.DataFrame()):
            self.assertIsNone(patterns.scan("ABC", "2024-06-03"))

    def test_unknown_ticker_is_not_an_outage(self):
        def failing(status):
            error = RuntimeError("HTTP error")
            error.response = mock.Mock(status_code=status)
            return mock.Mock(**{"history.side_effect": error})
        with mock.patch.object(patterns.yf, "Ticker", return_value=failing(404)):
            self.assertIsNone(patterns.scan("NOSUCH1", "2024-06-03"))
        with mock.patch.object(patterns.yf, "Ticker", return_value=failing(500)), \
                self.assertRaises(patterns.PricesUnavailable):
            patterns.scan("NOSUCH2", "2024-06-03")

    def test_bad_ticker_is_refused(self):
        with self.assertRaises(HTTPException):
            server._check("A B", "2024-06-03")

    def test_library_endpoint(self):
        self.assertEqual(len(server.patterns_library()["patterns"]), len(PATTERNS))

    def test_todays_bar_counts_only_after_the_close(self):
        self.assertFalse(patterns._finished_today("NVDA", datetime(2026, 1, 5, 15, 0)))
        self.assertTrue(patterns._finished_today("NVDA", datetime(2026, 1, 5, 16, 30)))
        self.assertFalse(patterns._finished_today("BTC-USD", datetime(2026, 1, 5, 16, 30)))


class TutorTest(unittest.TestCase):
    def test_tutor_sees_the_scan(self):
        ctx = {"view": "strategies", "scan": {"ticker": "NVDA", "as_of": "2026-01-05", "hits": ["Hammer (bullish), 2026-01-02"]}}
        system = build_messages(ctx, [{"role": "user", "content": "What is this?"}])[0][1]
        self.assertIn("NVDA", system)
        self.assertIn("Hammer (bullish)", system)


if __name__ == "__main__":
    unittest.main()
