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

    def test_questions_without_a_question_mark(self):
        for q in ("I was wondering how long we would be tied in for", "how much is the pilot", "are you a big team"):
            self.assertTrue(c.is_question(q), q)
        for s in ("When we tried something like this before, the staff hated it.", "What a view you have there.", "Will do."):
            self.assertFalse(c.is_question(s), s)

    def test_question_sets_are_complete_and_do_not_overlap(self):
        sets = {n: json.loads((ROOT / "examples" / f"questions_{n}.json").read_text(encoding="utf-8")) for n in ("dev", "heldout")}
        ids = {card["id"] for card in DATA["cards"]}
        texts = [q["q"].lower() for s in sets.values() for q in s["answerable"]]
        for s in sets.values():
            self.assertEqual({q["card"] for q in s["answerable"]}, ids)
        self.assertEqual(len(texts), len(set(texts)))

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
        self.assertGreaterEqual(r["top1"], 38)
        self.assertEqual(r["stayed_silent"], r["statements"])


if __name__ == "__main__":
    unittest.main()
