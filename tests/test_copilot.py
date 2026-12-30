import math
import os
import socket
import subprocess
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import json  # noqa: E402

import copilot as c  # noqa: E402
import evaluate  # noqa: E402

DATA = json.loads((ROOT / "examples" / "cards.json").read_text(encoding="utf-8"))


COPILOT = "import sys, copilot as c; c.OLLAMA = '{}'; c.main()"


def run(script, *options, input=""):
    start = ["-c", script] if script.startswith("import") else [script]
    return subprocess.run([sys.executable, *start, *options], input=input, capture_output=True, text=True, encoding="utf-8", cwd=ROOT)


def unused_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeOllama:
    """A server on this computer that answers like Ollama, or fails in one chosen way after some good replies."""

    def __init__(self, problem=None, good=0):
        self.seen, fake = [], self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.seen.append((self.path, body))
                now = problem if len(fake.seen) > good else None
                if now == "hangs up":
                    return
                if now == "slow":
                    time.sleep(1)
                reply = {"response": "hello", "embeddings": [[1, 0]] * len(body.get("input", []))}
                text = {"missing": '{"error": "no such model"}', "not json": "<html>", "a list": "[]", "deep": "[" * 200_000}.get(now) or json.dumps(reply)
                try:
                    self.send_response({"missing": 404, "cut error": 500}.get(now, 200))
                    self.send_header("Content-Length", str(len(text) + (9 if now in ("cut short", "cut error") else 0)))
                    self.end_headers()
                    self.wfile.write(text.encode())
                except OSError:
                    pass  # the client stopped waiting

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.real, c.OLLAMA = c.OLLAMA, self.url
        return self

    def __exit__(self, *a):
        c.OLLAMA = self.real
        self.server.shutdown()
        self.server.server_close()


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
        sets = {n: json.loads((ROOT / "examples" / f"questions_{n}.json").read_text(encoding="utf-8")) for n in ("dev", "heldout", "final")}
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

    def test_requests_to_ollama(self):
        with FakeOllama() as fake:
            self.assertEqual(c.ollama("m", "hi", num_predict=12), "hello")
            self.assertEqual(c.embed("m", ["hi"]), [[1, 0]])
        self.assertEqual(fake.seen[0], ("/api/generate", {"model": "m", "stream": False, "options": {"temperature": 0, "num_predict": 12}, "prompt": "hi"}))
        self.assertEqual(fake.seen[1], ("/api/embed", {"model": "m", "input": ["hi"], "keep_alive": "1h"}))

    def test_every_failure_of_ollama_has_its_own_message(self):
        for problem, expected in (("missing", "no such model"), ("hangs up", "connection to Ollama broke"), ("cut short", "connection to Ollama broke"), ("cut error", "connection to Ollama broke"),
                                  ("not json", "not JSON"), ("deep", "not JSON"), ("a list", "expected fields"), ("slow", "did not finish within")):
            with self.subTest(problem), FakeOllama(problem), self.assertRaisesRegex(c.ModelError, expected):
                c.post("embed", {"model": "m", "input": ["hi"]}, timeout=.3 if problem == "slow" else 5)
        real, c.OLLAMA = c.OLLAMA, f"http://127.0.0.1:{unused_port()}/api"
        try:
            with self.assertRaisesRegex(c.ModelError, "not running"):
                c.embed("m", ["hi"])
        finally:
            c.OLLAMA = real

    def test_unusable_vectors_are_refused(self):
        real = c.post
        try:
            for name, vectors in {"none": None, "too few": [[1, 0]], "too many": [[1, 0]] * 3, "empty": [[], []], "one empty": [[1, 0], []],
                                  "zero": [[1, 0], [0, 0]], "nan": [[1, 0], [math.nan, 1]], "infinite": [[1, 0], [math.inf, 1]],
                                  "overflow": [[1, 0], [1.7e308, 1.7e308]], "sizes differ": [[1, 0], [1, 0, 0]], "text": [[1, 0], ["1", 0]],
                                  "true": [[1, 0], [True, 0]], "huge": [[1, 0], [10 ** 400, 1]], "null": [[1, 0], None], "numbers only": [1, 2]}.items():
                c.post = lambda *a, vectors=vectors, **k: {"embeddings": vectors}
                with self.subTest(name), self.assertRaises(c.ModelError):
                    c.embed("m", ["a", "b"])
            c.post = lambda *a, **k: {"embeddings": [[3, 4]]}
            self.assertEqual(c.embed("m", ["a"]), [[.6, .8]])
            with self.assertRaises(c.ModelError):
                c.embed("m", ["a"], size=3)  # the question must have as many numbers as the cards
        finally:
            c.post = real

    def test_search_by_meaning_answers_with_the_card_or_not_at_all(self):
        cards, real = DATA["cards"], c.embed
        near = {"What if we want to stop?": "contract", "Who is behind the product?": "team"}
        axis = lambda i: [float(i == j) for j in range(len(cards) + 1)]  # noqa: E731
        try:  # a perfect embedding model: a known question points at its card, any other points away from every card
            c.embed = lambda m, texts, size=None, timeout=0: [axis(i) for i in range(len(cards))] if size is None else [
                axis([k["id"] for k in cards].index(near[t]) if t in near else len(cards)) for t in texts]
            search = c.ByMeaning(cards, "m")
            for q, card in near.items():
                r = c.suggest(q, DATA, search=search)
                self.assertEqual((r["cards"][0], r["text"]), (card, next(k["answer"] for k in cards if k["id"] == card)))
            self.assertEqual(c.suggest("Who won the match last night?", DATA, search=search)["text"], DATA["fallback"])
            self.assertEqual(c.suggest("Nice to meet you.", DATA, search=search)["action"], "silent")
        finally:
            c.embed = real

    def test_program_falls_back_to_words_and_says_so(self):
        for problem, broken_from in (("missing", 0), ("missing", 1), ("cut error", 1)):  # at the start, or after the cards were read
            with self.subTest((problem, broken_from)), FakeOllama(problem, broken_from) as fake:
                for way in ("--embed", "--model") if broken_from == 0 else ("--embed",):
                    r = run(COPILOT.format(fake.url), "How much is the pilot?", way, "m")
                    self.assertEqual((r.returncode, json.loads(r.stdout)["cards"][0]), (0, "price"))
                    self.assertIn("Searching by words instead", r.stderr)
                    self.assertNotIn("Traceback", r.stderr)

    def test_a_proxy_setting_does_not_send_anything_away(self):
        with FakeOllama() as fake, FakeOllama() as proxy, mock.patch.dict(os.environ, {"http_proxy": proxy.url, "HTTP_PROXY": proxy.url, "no_proxy": ""}):
            c.OLLAMA = fake.url
            c.embed("m", ["hi"])
        self.assertEqual((len(fake.seen), proxy.seen), (1, []))

    def test_a_bad_file_of_cards_is_explained(self):
        for name in ("missing.json", "README.md", "examples/questions_dev.json"):
            r = run(str(ROOT / "copilot.py"), "Why?", "--cards", name)
            self.assertIn("not a usable file of cards", r.stderr)
            self.assertNotIn("Traceback", r.stderr)

    def test_reads_one_question_on_each_line(self):
        r = run(str(ROOT / "copilot.py"), input="How much is the pilot?\nNice view.\n")
        self.assertEqual([json.loads(line)["action"] for line in r.stdout.splitlines()], ["answer", "silent"])

    def test_wrong_options_are_explained_without_a_traceback(self):
        for script, options, expected in (("evaluate.py", ("--embed", "m", "--model", "m"), "not allowed with"), ("evaluate.py", ("--embed",), "expected one argument"),
                                          ("evaluate.py", ("--embed", "m", "--set", "typo"), "choose from"), ("copilot.py", ("Why?", "--reword"), "needs --model")):
            with self.subTest(options):
                r = run(str(ROOT / script), *options)
                self.assertEqual(r.returncode, 2)
                self.assertIn(expected, r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_model_wording_is_used_only_on_request_and_only_with_the_words_of_the_cards(self):
        price, real = next(k["answer"] for k in DATA["cards"] if k["id"] == "price"), c.ollama
        try:
            for draft, shown in (("The pilot costs 450 dollars.", "The pilot costs 450 dollars."), ("Installation is free.", price), ("The pilot costs 450 dollars. 试用完全免费。", price),
                                 ("The pilot costs 450 dollars a month. We will also visit you for free.", price), ("", price)):
                c.ollama = lambda m, prompt, draft=draft, **k: "[price]" if "label" in prompt else draft
                self.assertEqual(c.suggest("How much is it?", DATA, "m", reword=True)["text"], shown)
                self.assertEqual(c.suggest("How much is it?", DATA, "m")["text"], price)
        finally:
            c.ollama = real

    def test_fusion_rewards_agreement(self):
        self.assertEqual(evaluate.fuse([["a", "b", "c"], ["b", "d", "a"]])[0], "b")
        self.assertEqual(evaluate.fuse([[], ["x", "y"]]), ["x", "y"])

    def test_comparison_of_words_and_meaning(self):
        cards, real = DATA["cards"], c.embed
        tests = json.loads((ROOT / "examples" / "questions_dev.json").read_text(encoding="utf-8"))
        place = {q["q"]: [k["id"] for k in cards].index(q["card"]) for q in tests["answerable"]}
        try:  # a perfect embedding model, as above
            c.embed = lambda m, texts, size=None, timeout=0: [[float(j == (i if size is None else place.get(t, len(cards)))) for j in range(len(cards) + 1)]
                                                   for i, t in enumerate(texts)]
            r = evaluate.by_embedding("dev", "m")
        finally:
            c.embed = real
        self.assertEqual(r["ranking"]["meaning"], {"first": 60, "in_first_three": 60})
        self.assertLess(r["ranking"]["words"]["first"], r["ranking"]["both"]["first"])
        words, meaning = r["answers"]
        self.assertEqual((meaning["right_card"], meaning["wrong_card"], meaning["declined"]), ("60 of 60", "0 of 60", "12 of 12"))
        self.assertGreaterEqual(int(words["declined"].split()[0]), 7)

    def test_measured_result_has_not_dropped(self):
        r = evaluate.run()
        self.assertGreaterEqual(r["top1"], 38)
        self.assertEqual(r["stayed_silent"], r["statements"])
        self.assertEqual(r["refused"], r["unanswerable"])


if __name__ == "__main__":
    unittest.main()
