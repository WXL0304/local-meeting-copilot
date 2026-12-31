import json
import math
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dialogue  # noqa: E402
import facts  # noqa: E402
import local_model as m  # noqa: E402
import meaning  # noqa: E402

BANK = facts.load()
COPILOT = "import sys, local_model, copilot; local_model.OLLAMA = '{}'; copilot.main()"


def run(script, *options, input=""):
    start = ["-c", script] if script.startswith("import") else [script]
    return subprocess.run([sys.executable, *start, *options], input=input, capture_output=True, text=True, encoding="utf-8", cwd=ROOT)


def unused_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeOllama:
    """A server on this computer that answers like Ollama, or fails in one chosen way after some good replies."""

    def __init__(self, problem=None, good=0, about=None):
        self.seen, self.location, self.plan, fake = [], "", [], self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fake.seen.append((self.path, body))
                now = fake.plan.pop(0) if fake.plan else problem if len(fake.seen) > good else None
                if now == "hangs up":
                    return
                if now == "slow":
                    time.sleep(1)
                reply = ({"details": {"family": "f"}} if about is None else about) if self.path == "/api/show" else {"response": "hello", "embeddings": [[1, 0]] * len(body.get("input", []))}
                text = {"missing": '{"error": "no such model"}', "no model": '{"error": "model \'m\' not found"}', "not json": "<html>", "a list": "[]", "deep": "[" * 200_000}.get(now) or json.dumps(reply)
                try:
                    self.send_response({"missing": 404, "no model": 404, "cut error": 500, "redirect": 302}.get(now, 200))
                    self.send_header("Content-Length", str(len(text) + (9 if now in ("cut short", "cut error") else 0)))
                    self.send_header("Location", fake.location)
                    self.end_headers()
                    for part in text if now == "trickles" else [text]:
                        self.wfile.write(part.encode())
                        time.sleep(.1 if now == "trickles" else 0)
                except OSError:
                    pass  # the client stopped waiting

            def log_message(self, *a):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/api"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.real, m.OLLAMA = m.OLLAMA, self.url
        return self

    def __exit__(self, *a):
        m.OLLAMA = self.real
        self.server.shutdown()
        self.server.server_close()


class LocalModel(unittest.TestCase):
    def test_requests_to_ollama(self):
        with FakeOllama() as fake:
            self.assertEqual(m.ollama("m", "hi", num_predict=12), "hello")
            self.assertEqual(m.embed("m", ["hi"]), [[1, 0]])
        self.assertEqual(fake.seen[1], ("/api/generate", {"model": "m", "stream": False, "keep_alive": "4h", "options": {"temperature": 0, "num_predict": 12}, "prompt": "hi"}))
        self.assertEqual(fake.seen[2], ("/api/embed", {"model": "m", "input": ["hi"], "keep_alive": "4h"}))

    def test_every_failure_of_ollama_is_explained(self):
        for problem, expected in (("missing", "no such model"), ("hangs up", "connection to Ollama broke"), ("cut short", "connection to Ollama broke"), ("cut error", "connection to Ollama broke"),
                                  ("no model", "Run: ollama pull m$"), ("trickles", "did not finish within"), ("not json", "not JSON"), ("deep", "not JSON"), ("a list", "expected fields"), ("slow", "did not finish within")):
            with self.subTest(problem), FakeOllama(problem), self.assertRaisesRegex(m.ModelError, expected):
                m.post("embed", {"model": "m", "input": ["hi"]}, timeout=.3 if problem in ("slow", "trickles") else 5)
        real, m.OLLAMA = m.OLLAMA, f"http://127.0.0.1:{unused_port()}/api"
        try:
            with self.assertRaisesRegex(m.ModelError, "not running"):
                m.embed("m", ["hi"])
        finally:
            m.OLLAMA = real

    def test_one_limit_covers_several_requests(self):
        with self.assertRaisesRegex(m.ModelError, "within 0.2 seconds"):
            m.within(.2, lambda: [time.sleep(.15) for _ in range(3)])
        with self.assertRaises(KeyError):  # other errors stay what they are
            m.within(5, lambda: {}["x"])

    def test_unusable_vectors_are_refused(self):
        real, check = m.post, m.check_local
        m.check_local = lambda m: None
        try:
            for name, vectors in {"none": None, "too few": [[1, 0]], "too many": [[1, 0]] * 3, "empty": [[], []], "one empty": [[1, 0], []],
                                  "zero": [[1, 0], [0, 0]], "nan": [[1, 0], [math.nan, 1]], "infinite": [[1, 0], [math.inf, 1]],
                                  "overflow": [[1, 0], [1.7e308, 1.7e308]], "sizes differ": [[1, 0], [1, 0, 0]], "text": [[1, 0], ["1", 0]],
                                  "true": [[1, 0], [True, 0]], "huge": [[1, 0], [10 ** 400, 1]], "tiny": [[1, 0], [5e-324, 5e-324]], "null": [[1, 0], None], "numbers only": [1, 2]}.items():
                m.post = lambda *a, vectors=vectors, **k: {"embeddings": vectors}
                with self.subTest(name), self.assertRaisesRegex(m.ModelError, "vector"):
                    m.embed("m", ["a", "b"])
            m.post = lambda *a, **k: {"embeddings": [[3, 4]]}
            self.assertEqual(m.embed("m", ["a"]), [[.6, .8]])
            with self.assertRaisesRegex(m.ModelError, "vector"):
                m.embed("m", ["a"], size=3)  # the question must have as many numbers as the cards
        finally:
            m.post, m.check_local = real, check

    def test_a_proxy_setting_does_not_send_anything_away(self):
        with FakeOllama() as fake, FakeOllama() as proxy, mock.patch.dict(os.environ, {"http_proxy": proxy.url, "HTTP_PROXY": proxy.url, "no_proxy": ""}):
            m.OLLAMA = fake.url
            m.embed("m", ["hi"])
        self.assertEqual((len(fake.seen), proxy.seen), (2, []))

    def test_a_redirect_is_not_followed(self):
        with FakeOllama() as other, FakeOllama("redirect") as fake:
            fake.location = other.url + "/embed"
            with self.assertRaisesRegex(m.ModelError, "302"):
                m.post("embed", {"model": "m", "input": ["hi"]})
        self.assertEqual(other.seen, [])

    def test_a_model_in_the_cloud_is_refused_before_it_gets_a_question(self):
        for about, name, why in (({"remote_host": "https://ollama.com"}, "m", "in the cloud"), ({"remote_model": "big"}, "m", "in the cloud"), ({}, "big:cloud", "in the cloud"),
                                 ({"details": {"family": "f"}}, "big:120b-cloud", "in the cloud"), ({"details": {"family": "f"}}, "big:120B-Cloud ", "in the cloud"), ({}, "m", "did not say where"), ({"details": []}, "m", "did not say where")):
            for call in (lambda: m.embed(name, ["hi"]), lambda: m.ollama(name, "hi")):
                with self.subTest(name), FakeOllama(about=about) as fake:
                    with self.assertRaisesRegex(m.ModelError, why):
                        call()
                    self.assertEqual([path for path, _ in fake.seen], [] if "loud" in name else ["/api/show"])


class Meaning(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "v"
        self.texts = [q for q, _ in meaning.examples(BANK)]

    def small(self, near):
        """A Meaning without a model, for the rule alone."""
        x = object.__new__(meaning.Meaning)
        x.card = {f["id"]: f["card"] for f in BANK["facts"]}
        return x.choose(near)

    def test_one_topic_must_be_close_and_clearly_closer(self):
        for near, fact in (({"price.monthly": .70, "contract.notice": .66}, "price.monthly"), ({"price.monthly": .70, "contract.notice": .661}, None),
                           ({"price.monthly": .70, "price.setup": .69, "contract.notice": .5}, "price.monthly"),  # two facts of one topic do not compete
                           ({"price.monthly": .599, "contract.notice": .1}, None), ({"price.monthly": .60, "contract.notice": .1}, "price.monthly"),
                           ({"price.monthly": .70, None: .71}, None), ({"price.monthly": .70, None: .70}, "price.monthly"), ({None: .9}, None)):
            near = {k if k is None or k in {f["id"] for f in BANK["facts"]} else next(f["id"] for f in BANK["facts"] if f["card"] == k.split(".")[0]): v for k, v in near.items()}
            with self.subTest(near):
                self.assertEqual(self.small(near), fact)

    def test_the_topic_the_words_point_to_needs_no_lead(self):
        x = object.__new__(meaning.Meaning)
        x.card = {"a.1": "a", "b.1": "b"}
        self.assertEqual(x.choose({"a.1": .7, "b.1": .69}, "a"), "a.1")
        self.assertIsNone(x.choose({"a.1": .7, "b.1": .69}, "b"))
        self.assertIsNone(x.choose({"a.1": .59, "b.1": .1}, "a"))

    def test_the_file_of_vectors(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            self.assertEqual(sum(len(b["input"]) for p, b in fake.seen if p == "/api/embed"), len(self.texts))
            self.assertEqual(meaning.Meaning(BANK, "m", self.path).near("hi")[None], 1)
            for name, data in {"another model": None, "cut short": self.path.read_bytes()[:-4], "not a multiple": self.path.read_bytes()[:-3], "empty": b"", "not JSON": b"x\n", "a list": b"[]\n", "too deep": b"[" * 200_000 + b"\n", "other numbers": self.path.read_bytes()[:-4] + b"\0\0\0@", "no size": b"{}\n"}.items():
                other = Path(self.folder.name) / "other"
                other.write_bytes(self.path.read_bytes() if data is None else data)
                with self.subTest(name), self.assertRaisesRegex(m.ModelError, "Run: python meaning.py"):
                    meaning.Meaning(BANK, "m2" if data is None else "m", other)
            changed = {**BANK, "facts": [{**BANK["facts"][0], "en": {**BANK["facts"][0]["en"], "ask": ["new"]}}, *BANK["facts"][1:]]}
            with self.assertRaisesRegex(m.ModelError, "does not fit"):
                meaning.Meaning(changed, "m", self.path)
            with self.assertRaisesRegex(m.ModelError, "not been read"):
                meaning.Meaning(BANK, "m", self.path.with_name("missing"))
        self.assertEqual([p.name for p in self.path.parent.glob("*.part")], [])

    def test_a_model_that_changed_is_noticed(self):
        with FakeOllama():
            meaning.learn(BANK, "m", self.path)
        with mock.patch.object(meaning, "embed", lambda *a, **k: [[0, 1]]), self.assertRaisesRegex(m.ModelError, "not the same model"):
            meaning.Meaning(BANK, "m", self.path).near("hi")

    def test_the_model_is_loaded_once_and_only_when_needed(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            fake.seen.clear()
            x = meaning.Meaning(BANK, "m", self.path)
            self.assertEqual(fake.seen, [])
            x.near("hi"), x.near("hello")
            self.assertEqual([b["input"] for p, b in fake.seen if p == "/api/embed"], [[self.texts[0]], ["hi"], ["hello"]])

    def test_a_folder_that_cannot_be_written_is_noticed_before_the_work(self):
        self.path.write_text("a file, not a folder")
        with FakeOllama() as fake, self.assertRaises(OSError):
            meaning.learn(BANK, "m", self.path / "v")
        self.assertEqual(fake.seen, [])


class Asking(unittest.TestCase):
    def talk(self, answer):
        asked, notes = [], []

        def find(text, expected=None):
            asked.append((text, expected))
            if isinstance(answer, Exception):
                raise answer
            return answer
        return dialogue.Dialogue(BANK, meaning=find, note=notes.append), asked, notes

    def test_asked_only_when_the_words_are_not_sure(self):
        d, asked, _ = self.talk(None)
        self.assertEqual(d.reply("How much is the pilot?")["cards"], ["price"])
        self.assertEqual(d.reply("Nice to meet you.")["action"], "silent")
        self.assertEqual(asked, [])

    def test_an_unsure_question_is_decided_by_meaning(self):
        q = "Which improvement will customers see first in the upcoming version of the software?"
        self.assertEqual(dialogue.Dialogue(BANK).reply(q)["action"], "fallback")
        fact = next(f["id"] for f in BANK["facts"] if f["card"] == "roadmap")
        d, asked, _ = self.talk(fact)
        r = d.reply(q)
        self.assertEqual((r["facts"][0], r["cards"], len(asked)), (fact, ["roadmap"], 1))
        self.assertTrue(facts.Check(BANK)(r["text"])["ok"])
        self.assertEqual(self.talk(None)[0].reply(q)["action"], "fallback")

    def test_meaning_can_also_decline_what_the_words_would_answer(self):
        q = "When someone reserves a Thursday outing, at what stages before departure does the system contact them?"
        self.assertEqual(dialogue.Dialogue(BANK).reply(q)["action"], "answer")
        d, asked, _ = self.talk(None)
        self.assertNotEqual(d.reply(q)["action"], "answer")
        self.assertEqual(asked[0][1], "support")  # it hears which topic the words point to

    def test_a_fact_that_may_not_be_said_is_not_said(self):
        bank = {**BANK, "facts": [{**f, "status": "never"} if f["card"] == "roadmap" else f for f in BANK["facts"]]}
        hidden = next(f["id"] for f in BANK["facts"] if f["card"] == "roadmap")
        d = dialogue.Dialogue(bank, meaning=lambda *a: hidden)
        self.assertEqual(d.reply("Which improvement will customers see first in the upcoming version of the software?")["action"], "fallback")

    def test_the_limits_for_asking(self):
        price, other = (next(f["id"] for f in BANK["facts"] if f["card"] == c) for c in ("price", "contract"))
        for sure, not_ours, expected in ((.64, .1, [price]), (.65, .1, []), (.2, .69, [None]), (.2, .70, []), (.33, .1, [None]), (.34, .1, [price])):
            d, asked, _ = self.talk(None)
            rest = 1 - sure - not_ours
            with self.subTest((sure, not_ours)), mock.patch.object(d, "finder", mock.Mock(return_value={price: sure, None: not_ours, other: rest}, cards=d.finder.cards, card=d.finder.card)):
                if rest > sure:  # keep the price on top: spread the rest over other topics
                    ids = [f["id"] for f in BANK["facts"] if f["card"] != "price"]
                    d.finder.return_value = {price: sure, None: not_ours, **{i: rest / len(ids) for i in ids}}
                d.find("What does a long question about something look like today?")
                self.assertEqual([None if e is None else price for _, e in asked], expected)

    def test_a_follow_up_is_not_sent_without_its_context(self):
        d, asked, _ = self.talk("contract.notice")
        ids = [f["id"] for f in BANK["facts"]]
        with mock.patch.object(d, "finder", mock.Mock(return_value={None: .1, **{i: .9 / len(ids) for i in ids}}, cards=d.finder.cards, card=d.finder.card)):
            d.find("Would they?")
            self.assertEqual(len(asked), 1)  # nothing came before it
            d.before = {"question": "Is it safe?", "card": "security"}
            d.find("Would they?")
            self.assertEqual(len(asked), 1)

    def test_a_model_that_fails_at_the_start_is_tried_again(self):
        with FakeOllama() as fake, tempfile.TemporaryDirectory() as folder:
            path, notes, now = Path(folder) / "v", [], [1000.]
            meaning.learn(BANK, "m", path)
            fake.plan = ["missing"]
            d = dialogue.Dialogue(BANK, meaning=meaning.Meaning(BANK, "m", path, notes.append), note=notes.append)
            with mock.patch.object(dialogue.time, "monotonic", lambda: now[0]):
                d.ask_model(d.meaning.wake)
                now[0] += 61
                self.assertEqual(d.ask_model(lambda: d.meaning.near("hi")[None]), (True, 1))
        self.assertEqual([n.split()[0] for n in notes], ["Loading", "Ollama"])

    def test_when_the_model_fails_the_words_decide_and_it_gets_a_pause(self):
        q, now = "Which improvement will customers see first in the upcoming version of the software?", [1000.]
        d, asked, notes = self.talk(m.ModelError("Ollama is not running on this computer."))
        with mock.patch.object(dialogue.time, "monotonic", lambda: now[0]):
            for wait, calls in ((0, 1), (30, 1), (31, 2)):
                now[0] += wait
                self.assertEqual(d.reply(q)["action"], "fallback")
                self.assertEqual((len(asked), len(notes)), (calls, calls))
        self.assertIn("Searching by words", notes[0])

    def test_the_program_goes_on_without_the_model(self):
        r = run(COPILOT.format(f"http://127.0.0.1:{unused_port()}/api"), "How much is the pilot?", "--embed", "never-prepared")
        self.assertEqual((r.returncode, json.loads(r.stdout)["cards"]), (0, ["price"]))
        self.assertRegex(r.stderr, "Run: python meaning.py never-prepared Searching by words only|Run: python meaning.py")
        r = run(COPILOT.format(f"http://127.0.0.1:{unused_port()}/api"), "Do you own any patents?", "--model", "x")
        self.assertEqual((r.returncode, "Traceback" in r.stderr), (0, False))

    def test_wrong_options_are_explained_without_a_traceback(self):
        for options, expected in ((("Why?", "--embed", ""), "name of the model is empty"), (("Why?", "--embed", "m", "--model", "m"), "not allowed with"),
                                  (("--v1",), "needs a question"), (("Why?", "--v1", "--embed", "m"), "for version 2")):
            r = run(str(ROOT / "copilot.py"), *options)
            self.assertEqual((r.returncode, "Traceback" in r.stderr), (2, False))
            self.assertIn(expected, r.stderr)
        for options, expected in ((("--set", "dev", "--embed", "m"), "needs --v2 or --meetings"), (("--v2", "--embed"), "expected one argument"),
                                  (("--v2", "--set", "nothing"), "invalid choice"), (("--meetings", "--set", "dev"), "does not use")):
            r = run(str(ROOT / "evaluate.py"), *options)
            self.assertEqual((r.returncode, "Traceback" in r.stderr), (2, False))
            self.assertIn(expected, r.stderr)
        r = run(str(ROOT / "evaluate.py"), "--v2", "--embed", "never-prepared")
        self.assertEqual((r.returncode, r.stderr.strip()), (1, "The examples have not been read by never-prepared yet. Run: python meaning.py never-prepared"))


if __name__ == "__main__":
    unittest.main()
