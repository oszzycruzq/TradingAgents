"""The web UI reads upstream 0.7's 5-tier ratings, and paper trading never acts on a lean."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from webapp import runs, trading


class SavedDecisionTest(unittest.TestCase):
    def test_ratings_map_to_a_direction(self):
        cases = {"Buy": "BUY", "Overweight": "BUY", "Hold": "HOLD", "Underweight": "SELL", "Sell": "SELL"}
        for rating, call in cases.items():
            self.assertEqual(runs.saved_decision({"final_rating": rating}), (call, rating))

    def test_review_or_unknown_rating_is_unclear(self):
        self.assertEqual(runs.saved_decision({"final_rating": "REVIEW"}), (None, "REVIEW"))
        self.assertEqual(runs.saved_decision({"final_rating": "Strong Buy"}), (None, "REVIEW"))

    def test_runs_saved_before_the_upgrade_read_the_text_strictly(self):
        old = {"final_trade_decision": "FINAL TRANSACTION PROPOSAL: **SELL**"}
        self.assertEqual(runs.saved_decision(old), ("SELL", None))
        self.assertEqual(runs.saved_decision({"final_trade_decision": "Buy or sell?"}), (None, None))


class SavedRunFormatTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def write(self, ticker, day, payload):
        logs = self.root / ticker / "TradingAgentsStrategy_logs"
        logs.mkdir(parents=True)
        (logs / f"full_states_log_{day}.json").write_text(json.dumps(payload), encoding="utf-8")

    def test_reads_old_nested_and_new_flat_logs(self):
        self.write("OLD", "2026-01-02", {"2026-01-02": {
            "final_trade_decision": "FINAL TRANSACTION PROPOSAL: **BUY**",
            "trader_investment_decision": "trader text",
            "risk_debate_state": {"risky_history": "r", "safe_history": "s", "neutral_history": "n",
                                  "history": "Risky Analyst: go\nSafe Analyst: wait"},
        }})
        self.write("NEW", "2026-01-02", {
            "company_of_interest": "NEW", "trade_date": "2026-01-02",
            "final_trade_decision": "**Rating**: Underweight", "final_rating": "Underweight",
            "investment_plan": "plan", "trader_investment_plan": "trader text",
            "risk_debate_state": {"aggressive_history": "a", "conservative_history": "c", "neutral_history": "n",
                                  "history": "Aggressive Analyst: go\nConservative Analyst: wait"},
        })
        with mock.patch.object(runs, "RESULTS_ROOT", self.root):
            old = runs.load_history("OLD", "2026-01-02")
            new = runs.load_history("NEW", "2026-01-02")
        self.assertEqual((old["decision"], old["rating"]), ("BUY", None))
        self.assertEqual((new["decision"], new["rating"]), ("SELL", "Underweight"))
        for view, aggressive in ((old, "r"), (new, "a")):
            self.assertEqual(view["reports"]["trader"], "trader text")
            self.assertEqual(view["reports"]["aggressive"], aggressive)
            self.assertEqual([m["speaker"] for m in view["risk_debate"]], ["aggressive", "conservative"])
        self.assertEqual(new["reports"]["research_manager"], "plan")


class LeanRatingTest(unittest.TestCase):
    def test_paper_trading_refuses_leans_before_touching_the_broker(self):
        with mock.patch.object(trading, "broker") as broker:
            for rating, call in (("Overweight", "BUY"), ("Underweight", "SELL")):
                out = trading.plan("NVDA", "2026-01-02", call, rating)
                self.assertFalse(out["allowed"])
                self.assertEqual(out["action"], "none")
                self.assertIn(rating, out["reason"])
        broker.account.assert_not_called()
        broker.submit_order.assert_not_called()

    def test_execute_blocks_a_lean(self):
        with mock.patch.object(trading, "broker") as broker, mock.patch.object(trading, "_log"):
            broker.BrokerError = RuntimeError
            with self.assertRaises(RuntimeError):
                trading.execute("NVDA", "2026-01-02", "BUY", "Overweight")
        broker.submit_order.assert_not_called()


if __name__ == "__main__":
    unittest.main()
