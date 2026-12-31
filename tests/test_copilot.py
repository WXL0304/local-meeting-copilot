import subprocess
import sys
import tempfile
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
        sets = {n: json.loads((ROOT / "examples" / f"questions_{n}.json").read_text(encoding="utf-8")) for n in ("dev", "gpt_1", "heldout")}
        ids = {card["id"] for card in DATA["cards"]}
        texts = [q["q"].lower() for s in sets.values() for q in s["answerable"]]
        for s in sets.values():
            self.assertEqual({q["card"] for q in s["answerable"]}, ids)
        self.assertEqual(len(texts), len(set(texts)))

    def test_a_set_may_name_the_right_fact_only_here_and_there(self):
        import evaluate
        with tempfile.TemporaryDirectory() as folder:
            tests = {"answerable": [{"q": "How much is the pilot?", "card": "price", "facts": ["price.monthly"]}, {"q": "Can we cancel?", "card": "contract"}], "unanswerable": [], "statements": []}
            (Path(folder) / "questions_mixed.json").write_text(json.dumps(tests), encoding="utf-8")
            for name in ("facts.json", "cards.json"):
                (Path(folder) / name).write_bytes((ROOT / "examples" / name).read_bytes())
            real, evaluate.HERE = evaluate.HERE, Path(folder)
            try:
                r = evaluate.version_2("mixed")
            finally:
                evaluate.HERE = real
        self.assertEqual((r["right_topic"], r["right_fact_said"]), ("2 of 2", "1 of 1"))

    def test_answer_comes_from_the_card(self):
        r = c.suggest("How much is the pilot per month?", DATA)
        self.assertIn("450 dollars", r["text"])

    def test_unknown_topic_falls_back(self):
        self.assertEqual(c.suggest("What is the weather tomorrow?", DATA)["text"], DATA["fallback"])

    def test_model_only_chooses_an_approved_card(self):
        cards, real = DATA["cards"], c.ollama
        try:
            for said, card in (("[price]", "price"), ("price", None), (" [Price]\n", "price"), ("[price", None), ("price]", None), ("[double-booking]", "double-booking"),
                               ("**[price]**.", "price"), ("[none].", None), ("[price] It is 450 dollars.", None), ("[none]", None), ("[none] not [price]", None), ("[price] [contract]", None), ("This is not price", None),
                               ("[prices]", None), ("There is weekend support.", None), ("", None)):
                c.ollama = lambda *a, said=said, **k: said
                with self.subTest(said):
                    self.assertEqual((c.choose_card("m", "Is there a setup fee?", cards) or {}).get("id"), card)
                    r = c.suggest("Is there a setup fee?", DATA, "m")
                    self.assertEqual(r["text"], DATA["fallback"] if card is None else next(k["answer"] for k in cards if k["id"] == card))
        finally:
            c.ollama = real

    def test_answers_may_be_in_any_language(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cards.json"
            path.write_text(json.dumps({"fallback": "我确认一下。", "cards": [{"id": "price", "ask": ["price", "cost"], "answer": "每月四百五十美元。"}, {"id": "team", "ask": ["team"], "answer": "八个人。"}]}), encoding="utf-8")
            self.assertEqual(c.suggest("What is the price and the cost?", c.read_cards(path))["text"], "每月四百五十美元。")

    def test_a_bad_file_of_cards_is_explained(self):
        for name in ("missing.json", "README.md", "examples/questions_dev.json"):
            r = subprocess.run([sys.executable, str(ROOT / "copilot.py"), "Why?", "--cards", name], capture_output=True, text=True, cwd=ROOT)
            self.assertIn("not a usable file of cards", r.stderr)
            self.assertNotIn("Traceback", r.stderr)
        good = {"id": "a", "ask": ["b"], "answer": "It is blue."}
        bad = {"no fallback": {"cards": [good]}, "no cards": {"fallback": "x", "cards": []}, "a list": [good], "banned phrase": {"fallback": "x", "banned": ["is blue"], "cards": [good]},
               "same id": {"fallback": "x", "cards": [good, good]}, "banned is text": {"fallback": "x", "banned": "no", "cards": [good]},
               **{f"{k} is {v!r}": {"fallback": "x", "cards": [{**good, k: v}]} for k, v in
                  (("id", None), ("id", "none"), ("id", "A b"), ("ask", []), ("ask", "b"), ("ask", [" "]), ("answer", 5), ("answer", ""), ("answer", "?!"))}}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cards.json"
            for name, data in bad.items():
                path.write_text(json.dumps(data), encoding="utf-8")
                with self.subTest(name), self.assertRaises(ValueError):
                    c.read_cards(path)
            path.write_text(json.dumps({"fallback": "x", "cards": [good]}), encoding="utf-8")
            self.assertEqual(c.read_cards(path)["cards"], [good])

    def test_measured_result_has_not_dropped(self):
        r = evaluate.run()
        self.assertGreaterEqual(r["top1"], 38)
        self.assertEqual(r["stayed_silent"], r["statements"])


if __name__ == "__main__":
    unittest.main()
