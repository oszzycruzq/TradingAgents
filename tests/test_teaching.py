"""Tests for the teaching layer. Run: python -m unittest discover tests -v"""

import io
import tempfile
import unittest
from pathlib import Path

from rich.console import Console

from tradingagents.default_config import DEFAULT_CONFIG
from tradingagents.teaching.glossary import GLOSSARY, detect_terms, highlight
from tradingagents.teaching.log import load_predictions, log_prediction
from tradingagents.teaching.predict import (
    Prediction,
    compare,
    desk_decision,
    parse_call,
    parse_comparison,
)
from tradingagents.teaching.render import render_comparison, terms_panel


class GlossaryTest(unittest.TestCase):
    def test_about_thirty_terms_each_complete(self):
        self.assertGreaterEqual(len(GLOSSARY), 30)
        for key, term in GLOSSARY.items():
            self.assertTrue(term.definition and term.why and term.patterns, key)

    def test_variants_and_case(self):
        cases = {
            "pe_ratio": ["P/E of 32", "trades at a p/e ratio of 30", "Price-to-Earnings", "price to earnings", "PE ratio"],
            "eps": ["EPS beat", "earnings per share rose"],
            "moving_average": ["50-day moving average", "200 day SMA", "the 50 SMA", "close_200_sma", "moving averages"],
            "debt_to_equity": ["debt-to-equity ratio", "Debt to Equity", "D/E of 1.5"],
            "market_cap": ["market cap", "market capitalization", "Market-Cap"],
            "10k": ["the latest 10-K"],
            "10q": ["its 10-Q filing"],
            "short_selling": ["short selling", "short-sellers", "short interest"],
            "insider_trading": ["insider selling", "Insider transactions", "a Form 4 filing"],
            "stop_loss": ["set a stop-loss", "stop loss at $180", "trailing stop"],
            "etf": ["ETFs", "exchange-traded fund"],
            "rsi": ["RSI at 72", "relative strength index"],
            "bull": ["Bullish", "the bull case"],
        }
        for key, texts in cases.items():
            for text in texts:
                self.assertIn(key, detect_terms(text), f"{key!r} not found in {text!r}")

    def test_longer_match_wins(self):
        self.assertEqual(detect_terms("price-to-earnings ratio"), ["pe_ratio"])
        self.assertEqual(detect_terms("earnings per share"), ["eps"])
        self.assertEqual(detect_terms("MACD (moving average convergence divergence)"), ["macd"])

    def test_no_false_hits(self):
        text = "The bearing factory had a short-term support from analysts who support the plan. Betamax."
        self.assertEqual(detect_terms(text), [])

    def test_order_and_once(self):
        text = "RSI is high. Revenue grew. RSI again, and revenue again."
        self.assertEqual(detect_terms(text), ["rsi", "revenue"])

    def test_highlight_bolds_terms_but_not_existing_bold_or_code(self):
        out = highlight("RSI is 72 and **RSI overbought** in `close_50_sma`.")
        self.assertTrue(out.startswith("**RSI** is 72"))
        self.assertIn("**RSI overbought**", out)
        self.assertNotIn("****", out)
        self.assertIn("`close_50_sma`", out)

    def test_each_definition_shown_once_per_run(self):
        seen = set()
        self.assertIsNotNone(terms_panel(["rsi", "macd"], seen))
        self.assertEqual(seen, {"rsi", "macd"})
        terms_panel(["rsi", "beta"], seen)  # rsi is a repeat: only listed by name
        self.assertEqual(seen, {"rsi", "macd", "beta"})
        self.assertIsNone(terms_panel([], seen))


class PredictionTest(unittest.TestCase):
    def test_parse_call(self):
        self.assertEqual(parse_call(" buy "), "BUY")
        self.assertEqual(parse_call("**Sell**"), "SELL")
        self.assertIsNone(parse_call("maybe buy"))

    def test_desk_decision(self):
        self.assertEqual(desk_decision("HOLD", ""), "HOLD")
        self.assertEqual(desk_decision("", "...FINAL TRANSACTION PROPOSAL: **SELL**"), "SELL")
        self.assertIsNone(desk_decision("I think buy", "no proposal here"))
        # Upstream 0.7 signals are 5-tier ratings; a lean counts in its direction.
        self.assertEqual(desk_decision("Overweight", ""), "BUY")
        self.assertEqual(desk_decision("Underweight", ""), "SELL")
        self.assertIsNone(desk_decision("REVIEW", ""))

    def test_parse_comparison_good_and_bad(self):
        raw = 'Sure! {"reports": [{"analyst": "Market", "stance": "supports", "key_point": "Uptrend."}], "tip": "Check RSI."}'
        result = parse_comparison(raw, ["market", "news"])
        self.assertEqual(result["reports"][0]["stance"], "SUPPORTS")
        self.assertEqual(result["reports"][1]["stance"], "UNCLEAR")  # missing from the reply
        self.assertEqual(result["tip"], "Check RSI.")
        bad = parse_comparison("not json at all", ["market"])
        self.assertFalse(bad["parsed"])
        self.assertTrue(bad["tip"])

    def test_compare_makes_one_call_and_survives_failure(self):
        class FakeLLM:
            calls = 0
            def invoke(self, messages):
                FakeLLM.calls += 1
                class Reply:  # langchain messages expose .text() on recent versions
                    def text(self):
                        return '{"reports": [{"analyst": "news", "stance": "CONTRADICTS", "key_point": "Weak [sic] guidance."}], "tip": "Read guidance."}'
                return Reply()

        class BrokenLLM:
            def invoke(self, messages):
                raise RuntimeError("401 invalid x-api-key")

        state = {"news_report": "Guidance was cut.", "market_report": ""}
        result = compare(FakeLLM(), "AAPL", "2026-10-20", Prediction("BUY", "Strong sales."), "SELL", state)
        self.assertEqual(FakeLLM.calls, 1)
        self.assertEqual([r["analyst"] for r in result["reports"]], ["news"])  # empty reports skipped
        self.assertEqual(result["reports"][0]["stance"], "CONTRADICTS")
        self.assertIs(result["match"], False)

        broken = compare(BrokenLLM(), "AAPL", "2026-10-20", Prediction("SELL", "Weak."), "SELL", state)
        self.assertIn("401", broken["error"])
        self.assertIs(broken["match"], True)

        console = Console(record=True, width=120, file=io.StringIO())
        render_comparison(console, "AAPL", "2026-10-20", Prediction("BUY", "My [own] idea."), "SELL", result)
        out = console.export_text()
        self.assertIn("Weak [sic] guidance.", out)  # brackets are text, not Rich markup
        self.assertIn("My [own] idea.", out)

    def test_teaching_mode_off_by_default(self):
        self.assertIs(DEFAULT_CONFIG["teaching_mode"], False)


class PredictionLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "teaching_logs" / "predictions.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_creates_file_and_appends(self):
        log_prediction("AAPL", "2026-10-20", Prediction("BUY", "New iPhone sells well."), "BUY", path=self.path)
        log_prediction("NVDA", "2026-10-20", Prediction("BUY", "AI demand."), "SELL", path=self.path)
        entries = load_predictions(self.path)
        self.assertEqual(len(entries), 2)
        first = entries[0]
        for field in ("ticker", "date", "student_call", "student_reason", "agent_decision", "match"):
            self.assertIn(field, first)
        self.assertEqual((first["ticker"], first["student_call"], first["match"]), ("AAPL", "BUY", True))
        self.assertIs(entries[1]["match"], False)

    def test_unclear_desk_is_not_a_match(self):
        entry = log_prediction("AAPL", "2026-10-20", Prediction("HOLD", "Not sure yet."), None, path=self.path)
        self.assertIsNone(entry["match"])

    def test_keeps_comparison_summary(self):
        comparison = {"reports": [{"analyst": "news", "stance": "CONTRADICTS", "key_point": "x"}], "tip": "Read guidance."}
        entry = log_prediction("AAPL", "2026-10-20", Prediction("BUY", "Strong."), "SELL", comparison, path=self.path)
        self.assertEqual(entry["report_stances"], {"news": "CONTRADICTS"})
        self.assertEqual(entry["tip"], "Read guidance.")

    def test_unreadable_log_is_set_aside_not_lost(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{broken", encoding="utf-8")
        log_prediction("AAPL", "2026-10-20", Prediction("BUY", "Strong."), "BUY", path=self.path)
        self.assertEqual(len(load_predictions(self.path)), 1)
        backups = list(self.path.parent.glob("predictions.corrupt-*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), "{broken")


if __name__ == "__main__":
    unittest.main()
