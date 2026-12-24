"""Tests for the strategy library. Run: python -m unittest discover tests -v"""

import tempfile
import unittest
from pathlib import Path

from tradingagents.teaching.strategies import (
    BUILTIN,
    CATEGORIES,
    DIFFICULTIES,
    builtin_strategies,
    clean_strategy,
    delete_user_strategy,
    load_user_strategies,
    save_user_strategy,
)
from tradingagents.teaching.tutor import build_messages

GOOD = {
    "name": "  Dip buyer ", "category": "Mean reversion", "timeframe": "Days",
    "summary": "Buy sharp drops in strong stocks.",
    "entry": ["- RSI below 30", "", "2) Price above 200 SMA"],
    "exit": "RSI above 50\nDown 8% from entry",
    "risk": [], "notes": "",
}


class BuiltinTest(unittest.TestCase):
    def test_lessons_are_complete(self):
        ids = [s["id"] for s in BUILTIN]
        self.assertEqual(len(ids), len(set(ids)))
        for s in builtin_strategies():
            self.assertTrue(s["builtin"])
            self.assertIn(s["category"], CATEGORIES)
            self.assertIn(s["difficulty"], DIFFICULTIES)
            for key in ("name", "timeframe", "summary", "how", "good_when", "bad_when", "example", "agents"):
                self.assertTrue(s[key].strip(), f"{s['id']} is missing {key}")
            for key in ("entry", "exit", "risk", "indicators"):
                self.assertTrue(s[key], f"{s['id']} is missing {key}")


class CleanTest(unittest.TestCase):
    def test_cleans_and_strips_bullets(self):
        out = clean_strategy(GOOD)
        self.assertEqual(out["name"], "Dip buyer")
        self.assertEqual(out["entry"], ["RSI below 30", "Price above 200 SMA"])
        self.assertEqual(out["exit"], ["RSI above 50", "Down 8% from entry"])
        self.assertEqual(out["risk"], [])

    def test_unknown_category_becomes_other(self):
        self.assertEqual(clean_strategy({**GOOD, "category": "Astrology"})["category"], "Other")

    def test_rejects_missing_or_bad_fields(self):
        for bad, msg in (
            ({**GOOD, "name": "  "}, "name"),
            ({**GOOD, "entry": []}, "entry rule"),
            ({**GOOD, "exit": ["", " "]}, "exit rule"),
            ({**GOOD, "name": "x" * 81}, "too long"),
            ({**GOOD, "entry": [1, 2]}, "list of rules"),
            ({**GOOD, "summary": 5}, "must be text"),
        ):
            with self.assertRaisesRegex(ValueError, msg):
                clean_strategy(bad)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "sub" / "strategies.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_create_update_delete(self):
        self.assertEqual(load_user_strategies(self.path), [])
        a = save_user_strategy(GOOD, path=self.path)
        b = save_user_strategy({**GOOD, "name": "Second"}, path=self.path)
        self.assertRegex(a["id"], r"^[a-f0-9]{10}$")
        self.assertEqual([s["name"] for s in load_user_strategies(self.path)], ["Dip buyer", "Second"])

        updated = save_user_strategy({**GOOD, "name": "Renamed"}, a["id"], path=self.path)
        self.assertEqual(updated["created"], a["created"])
        self.assertEqual([s["name"] for s in load_user_strategies(self.path)], ["Renamed", "Second"])

        self.assertTrue(delete_user_strategy(a["id"], path=self.path))
        self.assertFalse(delete_user_strategy(a["id"], path=self.path))
        self.assertEqual([s["id"] for s in load_user_strategies(self.path)], [b["id"]])

    def test_update_unknown_id(self):
        with self.assertRaises(KeyError):
            save_user_strategy(GOOD, "0123456789", path=self.path)

    def test_bad_input_does_not_touch_file(self):
        save_user_strategy(GOOD, path=self.path)
        before = self.path.read_text(encoding="utf-8")
        with self.assertRaises(ValueError):
            save_user_strategy({**GOOD, "name": ""}, path=self.path)
        self.assertEqual(self.path.read_text(encoding="utf-8"), before)

    def test_unreadable_file_is_set_aside_not_lost(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json", encoding="utf-8")
        save_user_strategy(GOOD, path=self.path)
        self.assertEqual(len(load_user_strategies(self.path)), 1)
        kept = list(self.path.parent.glob("strategies.unreadable-*.json"))
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].read_text(encoding="utf-8"), "{not json")

    def test_wrong_shape_file_is_set_aside(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_text('{"id": "x"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            load_user_strategies(self.path)
        save_user_strategy(GOOD, path=self.path)
        self.assertEqual(len(load_user_strategies(self.path)), 1)
        self.assertEqual(len(list(self.path.parent.glob("strategies.unreadable-*.json"))), 1)


class TutorStrategyContextTest(unittest.TestCase):
    def test_lesson_on_screen(self):
        lesson = builtin_strategies()[0]
        system = build_messages({"view": "strategies", "strategy": lesson}, [{"role": "user", "content": "q"}])[0][1]
        self.assertIn("View: Strategies page", system)
        self.assertIn(f"Name: {lesson['name']} (a built-in lesson", system)
        self.assertIn("Entry rules: " + "; ".join(lesson["entry"]), system)
        self.assertNotIn("Open tab:", system)

    def test_students_own_strategy(self):
        mine = {**clean_strategy(GOOD), "notes": "Not sure about the stop."}
        system = build_messages({"view": "strategies", "strategy": mine}, [{"role": "user", "content": "q"}])[0][1]
        self.assertIn("written by the student", system)
        self.assertIn("Student's notes: Not sure about the stop.", system)

    def test_glossary_hints_follow_the_strategy(self):
        lesson = next(s for s in builtin_strategies() if s["id"] == "rsi-mean-reversion")
        ctx = {"view": "strategies", "strategy": lesson, "tab": "fundamentals",
               "reports": {"fundamentals": "The P/E ratio is high."}}
        system = build_messages(ctx, [{"role": "user", "content": "q"}])[0][1]
        self.assertIn("RSI", system.split("# App glossary")[1].split("# The run's reports")[0])

    def test_list_only(self):
        system = build_messages({"view": "strategies"}, [{"role": "user", "content": "q"}])[0][1]
        self.assertIn("No strategy is open", system)


if __name__ == "__main__":
    unittest.main()
