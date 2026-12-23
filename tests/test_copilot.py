import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import json  # noqa: E402

import copilot as c  # noqa: E402
import evaluate  # noqa: E402

DATA = json.loads((ROOT / "examples" / "cards.json").read_text(encoding="utf-8"))


class Copilot(unittest.TestCase):
    def test_silent_unless_asked(self):
        self.assertEqual(c.suggest("Nice to meet you.", DATA)["action"], "silent")
        self.assertEqual(c.suggest("Tell me about the pilot", DATA)["action"], "answer")

    def test_answer_comes_from_the_card(self):
        r = c.suggest("How much is the pilot per month?", DATA)
        self.assertIn("450 dollars", r["text"])

    def test_unknown_topic_falls_back(self):
        self.assertEqual(c.suggest("What is the weather tomorrow?", DATA)["text"], DATA["fallback"])

    def test_guard_removes_unsupported_numbers_and_banned_words(self):
        cards = [{"answer": "It costs 450 dollars."}]
        text, removed = c.guard("It costs 450 dollars. Most clients save 30 percent. We guarantee it.", cards, ["guarantee"])
        self.assertEqual(text, "It costs 450 dollars.")
        self.assertEqual(len(removed), 2)

    def test_search_by_meaning(self):
        cards, real = DATA["cards"], c.ollama
        try:
            c.ollama = lambda *a, **k: "[contract]"
            self.assertEqual(c.choose_card("m", "What if we want to stop?", cards, [])["id"], "contract")
            c.ollama = lambda *a, **k: "[none]"
            hits = c.Retriever(cards).search("Is there a setup fee?")
            self.assertEqual(c.choose_card("m", "Is there a setup fee?", cards, hits)["id"], "price")
            self.assertIsNone(c.choose_card("m", "Who won the match?", cards, []))
            self.assertEqual(c.suggest("Who won the match last night?", DATA, "m")["action"], "fallback")
        finally:
            c.ollama = real

    def test_measured_result_has_not_dropped(self):
        r = evaluate.run()
        self.assertGreaterEqual(r["top1"], 39)
        self.assertEqual(r["stayed_silent"], r["statements"])


if __name__ == "__main__":
    unittest.main()
