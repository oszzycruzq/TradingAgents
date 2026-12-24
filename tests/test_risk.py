"""Tests for the account risk panel. Run: python -m unittest discover tests -v"""

import json
import unittest
from datetime import datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from webapp import broker, patterns, risk


def history(*equity):
    start = datetime(2026, 1, 5, 16, tzinfo=ZoneInfo("America/New_York"))
    return {"timestamp": [int((start + timedelta(days=i)).timestamp()) for i in range(len(equity))], "equity": list(equity)}


def position(symbol, qty, price):
    return {"symbol": symbol, "qty": str(qty), "current_price": str(price), "market_value": str(qty * price)}


def stop(symbol, qty, price, **extra):
    return {"id": f"{symbol}{price}", "symbol": symbol, "side": "sell", "type": "stop", "status": "held", "qty": str(qty),
            "stop_price": str(price), "time_in_force": "gtc", **extra}


def prices(changes):
    return pd.Series(100 * np.cumprod(1 + np.asarray(changes)), index=pd.bdate_range("2025-01-01", periods=len(changes)))


RNG = np.random.default_rng(0)
A, B = RNG.normal(0, 0.01, 300), RNG.normal(0, 0.02, 300)


class DrawdownTest(unittest.TestCase):
    def test_worst_fall_and_current_fall(self):
        out = risk.drawdown(history(0, 0, 100, 120, 90, 130), 117)
        self.assertEqual((out["worst"]["pct"], out["worst"]["usd"]), (-25.0, -30.0))
        self.assertEqual((out["worst"]["from"], out["worst"]["to"]), ("2026-01-08", "2026-01-09"))
        self.assertEqual((out["now_pct"], out["now_usd"], out["peak"]), (-10.0, -13.0, 130.0))
        self.assertEqual(out["since"], "2026-01-07")  # days before funding don't count

    def test_no_fall_and_no_history(self):
        self.assertEqual(risk.drawdown(history(100, 100), 100)["worst"]["pct"], 0)
        self.assertIsNone(risk.drawdown({}, 0))


class StopRiskTest(unittest.TestCase):
    def test_uses_open_stops_and_flags_the_rest(self):
        out = risk.stop_risk(
            [position("AAA", 10, 100), position("BBB", 5, 40), position("CCC", 10, 20)],
            [stop("AAA", 10, 95, time_in_force="day"), stop("BBB", 5, 38, status="expired"), stop("CCC", 4, 18)])
        a, b, c = out["rows"]
        self.assertEqual((a["loss"], a["unprotected_qty"], a["expires_today"]), (50.0, 0, True))
        self.assertEqual((b["loss"], b["unprotected_value"]), (None, 200.0))
        self.assertEqual((c["loss"], c["unprotected_qty"], c["expires_today"]), (8.0, 6, False))
        self.assertEqual((out["total"], out["unprotected_value"]), (58.0, 320.0))

    def test_never_counts_more_shares_than_held(self):
        out = risk.stop_risk([position("AAA", 10, 100)], [stop("AAA", 10, 90), stop("AAA", 10, 95)])
        self.assertEqual((out["total"], out["rows"][0]["stops"]), (50.0, [95.0]))

    def test_short_position_uses_buy_stops(self):
        out = risk.stop_risk([position("AAA", -10, 100)], [stop("AAA", 10, 95), stop("AAA", 10, 104, side="buy")])
        self.assertEqual((out["total"], out["unprotected_value"]), (40.0, 0))


class MovesTest(unittest.TestCase):
    def test_one_holding(self):
        out = risk.moves({"AAA": 1000.0}, {"AAA": prices(A)})
        self.assertAlmostEqual(out["normal_day_usd"], 1000 * A[-252:].std(ddof=1), places=2)
        self.assertAlmostEqual(out["bad_day_usd"], -1000 * np.quantile(A[-252:], 0.05), places=2)
        self.assertEqual((out["days"], out["holdings"][0]["risk_pct"], out["closest_pair"]), (252, 100.0, None))

    def test_twins_add_up_and_opposites_cancel(self):
        twins = risk.moves({"AAA": 1000.0, "BBB": 1000.0}, {"AAA": prices(A), "BBB": prices(A)})
        self.assertAlmostEqual(twins["normal_day_usd"], 2000 * A[-252:].std(ddof=1), places=2)
        self.assertEqual(twins["average_correlation"], 1.0)
        hedged = risk.moves({"AAA": 1000.0, "BBB": -1000.0}, {"AAA": prices(A), "BBB": prices(A)})
        self.assertEqual(hedged["normal_day_usd"], 0)

    def test_unrelated_holdings_spread_risk(self):
        out = risk.moves({"AAA": 1000.0, "BBB": 1000.0}, {"AAA": prices(A), "BBB": prices(B)})
        self.assertLess(abs(out["average_correlation"]), 0.2)
        self.assertAlmostEqual(sum(h["risk_pct"] for h in out["holdings"]), 100, places=0)
        self.assertGreater(out["holdings"][1]["risk_pct"], 60)  # twice as volatile, so most of the risk

    def test_too_little_history(self):
        self.assertIsNone(risk.moves({"AAA": 1000.0}, {"AAA": prices(A[:30])}))
        self.assertIsNone(risk.moves({}, {}))


class ReportTest(unittest.TestCase):
    def run_report(self, positions, orders=lambda status, limit: [], bars=None):
        patches = {
            "account": lambda: {"equity": "10000"}, "positions": lambda: positions, "orders": orders,
            "portfolio_history": mock.Mock(side_effect=broker.BrokerError("down")),
        }
        with mock.patch.multiple(broker, **patches), mock.patch.object(patterns, "daily_bars", side_effect=bars):
            return json.loads(json.dumps(risk.report(), allow_nan=False))

    def test_empty_account(self):
        out = self.run_report([])
        self.assertEqual((out["positions"], out["moves"], out["drawdown"], out["stops"]["total"]), (0, None, None, 0))

    def test_held_stop_is_found_and_missing_prices_are_named(self):
        def bars(symbol, _date):
            if symbol == "BRK-B":
                return prices(A).rename_axis("Date").rename("Close").reset_index()
            raise patterns.PricesUnavailable("down")

        def orders(status, limit):  # the open list leaves out the held half of a bracket
            return [stop("BRK.B", 2, 95)] if status == "all" else []

        out = self.run_report([position("BRK.B", 2, 100), position("ZZZ", 1, 50)], orders, bars)
        self.assertEqual((out["moves"]["symbols"], out["left_out"]), (["BRK.B"], ["ZZZ"]))
        self.assertEqual((out["stops"]["total"], out["stops"]["unprotected_value"]), (10.0, 50.0))


if __name__ == "__main__":
    unittest.main()
