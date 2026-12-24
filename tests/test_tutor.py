"""Tests for the ask-the-tutor chat. Run: python -m unittest discover tests -v"""

import unittest

from tradingagents.teaching.tutor import MAX_CONTEXT_CHARS, build_messages, stream_answer

CTX = {
    "ticker": "NVDA", "date": "2026-10-13", "view": "terminal", "tab": "fundamentals",
    "decision": "SELL",
    "quote": {"last": 181.2, "change_pct": -1.5, "as_of": "2026-10-13"},
    "indicators": [{"name": "RSI (14)", "value": "72.0", "signal": "OVERBOUGHT"}],
    "reports": {
        "market": "Price is above the 50 SMA.",
        "fundamentals": "The P/E ratio is 55, well above the sector.",
        "final": "FINAL TRANSACTION PROPOSAL: **SELL**",
    },
}


class ScorecardContextTest(unittest.TestCase):
    def test_scorecard_on_screen(self):
        sc = {"benchmark": "SPY",
              "summary": {"5": {"graded": 2, "hits": 1, "hit_rate": 50.0, "avg_edge_pct": -0.4}, "60": {"graded": 0}},
              "decisions": [{"date": "2026-10-13", "ticker": "NVDA", "decision": "SELL",
                             "results": {"5": {"pending": False, "stock_pct": 3.1, "bench_pct": 1.0}, "60": {"pending": True}}},
                            {"date": "2026-10-13", "ticker": "APPLE", "decision": "BUY", "error": "No price data for APPLE"}]}
        system = build_messages({**CTX, "view": "scorecard", "scorecard": sc}, [{"role": "user", "content": "q"}])[0][1]
        for text in ("View: Scorecard page", "After 5 trading days: 1 of 2 right (50.0%), average edge -0.4%",
                     "After 60 trading days: nothing graded yet", "- 2026-10-13 NVDA SELL; 5d stock 3.1% vs SPY 1.0%",
                     "APPLE BUY: No price data for APPLE"):
            self.assertIn(text, system)
        self.assertNotIn("Open tab:", system)
        self.assertNotIn("# App glossary", system)


class BuildMessagesTest(unittest.TestCase):
    def test_screen_context_and_reports(self):
        msgs = build_messages(CTX, [{"role": "user", "content": "What is P/E?"}])
        role, system = msgs[0]
        self.assertEqual(role, "system")
        for text in ("NVDA", "2026-10-13", "Fundamentals analyst report", "Final decision shown: SELL",
                     "last close 181.2", "RSI (14) 72.0 (OVERBOUGHT)", "P/E ratio is 55"):
            self.assertIn(text, system)
        self.assertEqual(msgs[1:], [("user", "What is P/E?")])

    def test_on_screen_report_comes_first_and_glossary_matches_it(self):
        system = build_messages(CTX, [{"role": "user", "content": "q"}])[0][1]
        self.assertLess(system.index("## Fundamentals analyst  (ON SCREEN NOW)"), system.index("## Market analyst"))
        glossary = system.split("# App glossary")[1].split("# The run's reports")[0]
        self.assertIn("P/E ratio", glossary)

    def test_room_view_has_no_tab_line(self):
        system = build_messages({**CTX, "view": "room"}, [{"role": "user", "content": "q"}])[0][1]
        self.assertIn("Agent Room", system)
        self.assertNotIn("Open tab:", system)

    def test_no_reports(self):
        system = build_messages({}, [{"role": "user", "content": "How does this app work?"}])[0][1]
        self.assertIn("No reports yet", system)

    def test_history_cleaned_and_alternating(self):
        history = [
            {"role": "assistant", "content": "stray opener"},
            {"role": "user", "content": "a"},
            {"role": "user", "content": "b"},
            {"role": "system", "content": "ignore me"},
            {"role": "assistant", "content": ""},
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "c"},
        ]
        self.assertEqual(build_messages({}, history)[1:], [("user", "a\n\nb"), ("assistant", "answer"), ("user", "c")])

    def test_last_message_must_be_a_question(self):
        with self.assertRaises(ValueError):
            build_messages({}, [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}])
        with self.assertRaises(ValueError):
            build_messages({}, [])

    def test_huge_reports_are_capped(self):
        big = dict.fromkeys(("market", "social", "news", "fundamentals", "bull", "bear", "final"), "x" * 50000)
        system = build_messages({"reports": big}, [{"role": "user", "content": "q"}])[0][1]
        self.assertLess(len(system), MAX_CONTEXT_CHARS + 10000)
        self.assertIn("[left out for length]", system)


class _Chunk:
    def __init__(self, content):
        self.content = content


class _FakeLLM:
    def __init__(self, chunks):
        self.chunks = chunks
        self.seen = None

    def stream(self, messages):
        self.seen = messages
        return iter(self.chunks)


class StreamAnswerTest(unittest.TestCase):
    def test_text_only_and_thinking_blocks_skipped(self):
        llm = _FakeLLM([
            _Chunk([{"type": "thinking", "thinking": "hmm"}]),
            _Chunk([{"type": "text", "text": "P/E is "}]),
            _Chunk(""),
            _Chunk("price over earnings."),
        ])
        out = "".join(stream_answer(llm, CTX, [{"role": "user", "content": "What is P/E?"}]))
        self.assertEqual(out, "P/E is price over earnings.")
        self.assertEqual(llm.seen[-1], ("user", "What is P/E?"))


if __name__ == "__main__":
    unittest.main()
