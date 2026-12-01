"""Tests for the decision scorecard. Run: python -m unittest discover tests -v"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd

from webapp import scorecard


def closes(start: str, values: list[float]) -> pd.DataFrame:
    days = pd.bdate_range(start, periods=len(values))
    return pd.DataFrame({"Date": days, "Close": values})


FLAT = [100.0] * 70


class GradeTest(unittest.TestCase):
    def test_buy_that_beats_spy_is_a_hit(self):
        stock = closes("2026-01-01", [100.0] * 5 + [110.0] * 65)  # +10% from day 5 on
        spy = closes("2026-01-01", [100.0] * 5 + [102.0] * 65)    # +2%
        out = scorecard.grade("BUY", "2026-01-01", stock, spy)
        r5 = out["results"][5]
        self.assertEqual((r5["stock_pct"], r5["bench_pct"], r5["edge_pct"], r5["hit"]), (10.0, 2.0, 8.0, True))
        self.assertEqual(out["entry_price"], 100.0)

    def test_sell_is_right_when_the_stock_lags(self):
        stock = closes("2026-01-01", [100.0] * 5 + [95.0] * 65)
        out = scorecard.grade("SELL", "2026-01-01", stock, closes("2026-01-01", FLAT))
        self.assertEqual((out["results"][20]["edge_pct"], out["results"][20]["hit"]), (5.0, True))
        out = scorecard.grade("BUY", "2026-01-01", stock, closes("2026-01-01", FLAT))
        self.assertEqual((out["results"][20]["edge_pct"], out["results"][20]["hit"]), (-5.0, False))

    def test_hold_is_shown_but_not_graded(self):
        out = scorecard.grade("HOLD", "2026-01-01", closes("2026-01-01", FLAT), closes("2026-01-01", FLAT))
        self.assertEqual(out["results"][5]["stock_pct"], 0.0)
        self.assertIsNone(out["results"][5]["hit"])

    def test_not_enough_days_yet_is_pending(self):
        out = scorecard.grade("BUY", "2026-01-01", closes("2026-01-01", [100.0] * 8), closes("2026-01-01", FLAT))
        self.assertFalse(out["results"][5]["pending"])
        self.assertEqual(out["results"][20], {"pending": True, "days_so_far": 7})
        json.dumps(out)  # numpy numbers would make the API response fail

    def test_weekend_analysis_date_uses_the_last_close_before_it(self):
        stock = closes("2026-01-05", [100.0, 101.0, 102.0, 103.0, 104.0] + [120.0] * 65)  # Mon 5 Jan onward
        out = scorecard.grade("BUY", "2026-01-10", stock, closes("2026-01-05", FLAT))     # Saturday
        self.assertEqual((out["entry_date"], out["entry_price"]), ("2026-01-09", 104.0))

    def test_no_price_before_the_date(self):
        out = scorecard.grade("BUY", "2025-12-01", closes("2026-01-01", FLAT), closes("2026-01-01", FLAT))
        self.assertIn("error", out)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        for ticker, day, final in (("NVDA", "2026-01-01", "FINAL TRANSACTION PROPOSAL: **BUY**"),
                                   ("AMD", "2026-01-02", "FINAL TRANSACTION PROPOSAL: **SELL**"),
                                   ("MSFT", "2026-01-02", "Buy or sell, hard to say"),
                                   ("BAD", "2026-01-02", "FINAL TRANSACTION PROPOSAL: **BUY**")):
            logs = self.root / ticker / "TradingAgentsStrategy_logs"
            logs.mkdir(parents=True)
            (logs / f"full_states_log_{day}.json").write_text(json.dumps({day: {"final_trade_decision": final}}))

    def tearDown(self):
        self.dir.cleanup()

    def prices(self, ticker, start):
        if ticker == "BAD":
            raise RuntimeError("boom")
        up = [100.0] + [110.0] * 69
        down = [100.0, 100.0] + [90.0] * 68
        return closes("2026-01-01", {"NVDA": up, "AMD": down}.get(ticker, FLAT))

    def test_builds_rows_and_summary(self):
        log = [{"event": "submitted", "ticker": "NVDA", "trade_date": "2026-01-01"}]
        with mock.patch.object(scorecard.trading, "_log_entries", return_value=log):
            out = scorecard.build(price_fn=self.prices, root=self.root)
        rows = {r["ticker"]: r for r in out["decisions"]}
        self.assertEqual([r["date"] for r in out["decisions"]], sorted([r["date"] for r in out["decisions"]], reverse=True))
        self.assertTrue(rows["NVDA"]["paper_order"])
        self.assertFalse(rows["AMD"]["paper_order"])
        self.assertEqual(rows["MSFT"]["decision"], "UNCLEAR")
        self.assertIn("boom", rows["BAD"]["error"])
        self.assertEqual(out["summary"][5], {"graded": 2, "hits": 2, "hit_rate": 100.0, "avg_edge_pct": 10.0})
        json.dumps(out)

    def test_benchmark_failure_marks_every_row(self):
        def no_spy(ticker, start):
            return pd.DataFrame(columns=["Date", "Close"]) if ticker == "SPY" else self.prices(ticker, start)
        with mock.patch.object(scorecard.trading, "_log_entries", return_value=[]):
            out = scorecard.build(price_fn=no_spy, root=self.root)
        self.assertTrue(all(r["error"].startswith("No price data for SPY.") for r in out["decisions"]))
        self.assertEqual(out["summary"][20]["graded"], 0)


if __name__ == "__main__":
    unittest.main()
