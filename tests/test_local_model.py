import contextlib
import io
import json
import math
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from array import array
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import dialogue  # noqa: E402
import facts  # noqa: E402
import fit  # noqa: E402
import local_model as m  # noqa: E402
import meaning  # noqa: E402

BANK = facts.load()
COPILOT = "import sys, local_model, copilot; local_model.PORT = {}; copilot.main()"
SOON = lambda: m.until(5)  # noqa: E731


def run(script, *options, input=""):
    start = ["-c", script] if script.startswith("import") else [script]
    return subprocess.run([sys.executable, *start, *options], input=input, capture_output=True, text=True, encoding="utf-8", cwd=ROOT)


def unused_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeOllama:
    """A server on this computer that answers like Ollama, or fails in one chosen way when it is asked for vectors or a text."""

    def __init__(self, problem=None, show=None, **entry):
        self.seen, self.problem, self.location, self.cut_off, fake = [], problem, "", threading.Event(), self
        self.show = {"details": {"family": "f"}} if show is None else show
        self.entry = {"name": "m:latest", "digest": "d1", **entry}

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.answer({})

            def do_POST(self):
                self.answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))

            def answer(self, body):
                path = self.path.removeprefix("/api/")
                fake.seen.append((path, body))
                now = fake.problem if path in ("embed", "generate") else None
                if now == "hangs up":
                    return
                if now == "slow":
                    time.sleep(.6)
                reply = {"show": fake.show, "tags": {"models": [fake.entry]}}.get(path) or {"response": "hello", "embeddings": [[1, 0]] * len(body.get("input", []))}
                text = {"missing": '{"error": "out of memory"}', "no model": "{\"error\": \"model 'm' not found\"}", "not json": "<html>", "a list": "[]", "deep": "[" * 200_000}.get(now) or json.dumps(reply)
                try:
                    self.send_response({"missing": 404, "no model": 404, "cut error": 500, "redirect": 302}.get(now, 200))
                    self.send_header("Content-Length", str(len(text) + (9 if now in ("cut short", "cut error") else 0)))
                    self.send_header("Location", fake.location)
                    self.end_headers()
                    for part in text if now == "trickles" else [text]:
                        self.wfile.write(part.encode())
                        time.sleep(.1 if now == "trickles" else 0)
                except OSError:
                    fake.cut_off.set()  # the client closed the connection

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": .01}, daemon=True).start()
        self.real, m.PORT = m.PORT, self.server.server_port
        return self

    def __exit__(self, *a):
        m.PORT = self.real
        self.server.shutdown()
        self.server.server_close()

    def paths(self):
        return [path for path, _ in self.seen]


class LocalModel(unittest.TestCase):
    def test_requests_to_ollama(self):
        with FakeOllama() as fake:
            self.assertEqual(m.ollama("m", "hi", num_predict=12), "hello")
            self.assertEqual(m.embed("m", ["hi"], SOON()), ([[1, 0]], "d1"))
        self.assertEqual(fake.paths(), ["show", "tags", "generate", "show", "tags", "embed"])
        self.assertEqual(fake.seen[2][1], {"model": "m", "stream": False, "keep_alive": "1h", "options": {"temperature": 0, "num_predict": 12}, "prompt": "hi"})
        self.assertEqual(fake.seen[5][1], {"model": "m", "input": ["hi"], "keep_alive": "1h"})

    def test_every_failure_of_ollama_is_explained(self):
        for problem, expected in (("missing", "out of memory"), ("no model", "Run: ollama pull m$"), ("hangs up", "connection to Ollama broke"), ("cut short", "connection to Ollama broke"),
                                  ("cut error", "connection to Ollama broke"), ("not json", "not JSON"), ("deep", "not JSON"), ("a list", "expected fields"),
                                  ("slow", "did not finish within 0.4 seconds"), ("trickles", "did not finish within 0.4 seconds")):
            with self.subTest(problem), FakeOllama(problem), self.assertRaisesRegex(m.ModelError, expected):
                m.embed("m", ["hi"], m.until(.4 if problem in ("slow", "trickles") else 5))
        with mock.patch.object(m, "PORT", unused_port()), self.assertRaisesRegex(m.ModelError, "not running"):
            m.embed("m", ["hi"], SOON())

    def test_a_time_limit_ends_the_request_and_leaves_nothing_behind(self):
        with FakeOllama("trickles") as fake:
            before, start = threading.active_count(), time.monotonic()
            for _ in range(3):
                with self.assertRaisesRegex(m.ModelError, "did not finish"):
                    m.embed("m", ["hi"], m.until(.3))
            self.assertLess(time.monotonic() - start, 2)
            self.assertTrue(fake.cut_off.wait(2))  # the server sees it too
            for _ in range(100):  # the server's own threads need a moment
                if threading.active_count() <= before:
                    break
                time.sleep(.02)
            self.assertLessEqual(threading.active_count(), before)
            asked = len(fake.seen)
            with self.assertRaisesRegex(m.ModelError, "did not finish"):
                m.embed("m", ["hi"], (time.monotonic() - 1, 5))
            self.assertEqual(len(fake.seen), asked)  # too late already: no request at all

    def test_unusable_vectors_are_refused(self):
        def reply(vectors):
            return lambda path, body, end: {"embeddings": vectors}
        with mock.patch.object(m, "installed", lambda *a: "d1"):
            for name, vectors in {"none": None, "too few": [[1, 0]], "too many": [[1, 0]] * 3, "empty": [[], []], "one empty": [[1, 0], []],
                                  "zero": [[1, 0], [0, 0]], "nan": [[1, 0], [math.nan, 1]], "infinite": [[1, 0], [math.inf, 1]],
                                  "overflow": [[1, 0], [1.7e308, 1.7e308]], "sizes differ": [[1, 0], [1, 0, 0]], "text": [[1, 0], ["1", 0]],
                                  "true": [[1, 0], [True, 0]], "huge": [[1, 0], [10 ** 400, 1]], "tiny": [[1, 0], [5e-324, 5e-324]], "null": [[1, 0], None], "numbers only": [1, 2]}.items():
                with self.subTest(name), mock.patch.object(m, "request", reply(vectors)), self.assertRaisesRegex(m.ModelError, "vector"):
                    m.embed("m", ["a", "b"], SOON())
            with mock.patch.object(m, "request", reply([[3, 4]])):
                self.assertEqual(m.embed("m", ["a"], SOON())[0], [[.6, .8]])
                with self.assertRaisesRegex(m.ModelError, "vector"):
                    m.embed("m", ["a"], SOON(), size=3)  # the question must have as many numbers as the examples

    def test_a_proxy_setting_does_not_send_anything_away(self):
        with FakeOllama() as proxy, FakeOllama() as fake:
            url = f"http://127.0.0.1:{proxy.server.server_port}"
            with mock.patch.dict(os.environ, {"http_proxy": url, "HTTP_PROXY": url, "all_proxy": url, "no_proxy": ""}):
                m.embed("m", ["hi"], SOON())
        self.assertEqual((len(fake.seen), proxy.seen), (3, []))

    def test_a_reply_that_is_far_too_long_is_not_read_to_the_end(self):
        with FakeOllama(), mock.patch.object(m, "LARGEST", 20), self.assertRaisesRegex(m.ModelError, "far too long"):
            m.request("show", {"model": "m" * 30}, SOON())

    def test_reading_the_reply_counts_too(self):
        real, here = json.loads, threading.current_thread()  # the stand-in for Ollama reads JSON too, but in its own thread
        with FakeOllama(), mock.patch.object(m.json, "loads", lambda text: (here is threading.current_thread() and time.sleep(.3), real(text))[1]), self.assertRaisesRegex(m.ModelError, "did not finish"):
            m.request("show", {"model": "m"}, m.until(.2))

    def test_a_redirect_is_not_followed(self):
        with FakeOllama() as other, FakeOllama("redirect") as fake:
            fake.location = f"http://127.0.0.1:{other.server.server_port}/api/embed"
            with self.assertRaisesRegex(m.ModelError, "302"):
                m.embed("m", ["hi"], SOON())
        self.assertEqual(other.seen, [])

    def test_a_model_in_the_cloud_never_gets_a_question(self):
        local, cloud = {"details": {"family": "f"}}, "in the cloud"
        for show, entry, name, why in (({"remote_host": "https://ollama.com"}, {}, "m", cloud), ({**local, "remote_model": "big"}, {}, "m", cloud), (local, {"remote_host": "x"}, "m", cloud),
                                       (local, {"remote_model": "x"}, "m", cloud), (local, {}, "big:cloud", cloud), (local, {}, "big:120b-cloud", cloud), (local, {}, "big:120B-Cloud ", cloud),
                                       ({"x": 1}, {}, "m", "did not say where"), ({"details": []}, {}, "m", "did not say where"), (local, {"digest": ""}, "m", "did not say which version"),
                                       (local, {"name": "other:latest"}, "m", "ollama pull m")):
            for call in (lambda: m.embed(name, ["hi"], SOON()), lambda: m.ollama(name, "hi")):
                with self.subTest((show, entry, name)), FakeOllama(show=show, **entry) as fake:
                    with self.assertRaisesRegex(m.UnusableModel, why):
                        call()
                    self.assertLessEqual(set(fake.paths()), set() if "loud" in name else {"show", "tags"})

    def test_a_model_that_moves_to_the_cloud_later_gets_no_question(self):
        with FakeOllama() as fake:
            m.embed("m", ["the first question"], SOON())
            fake.show = {**fake.show, "remote_host": "https://ollama.com", "remote_model": "m"}
            for call in (lambda: m.embed("m", ["a private question"], SOON()), lambda: m.ollama("m", "a private question")):
                with self.assertRaisesRegex(m.UnusableModel, "in the cloud"):
                    call()
        self.assertNotIn("private", json.dumps(fake.seen))


class Meaning(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "v"
        self.texts = [q for q, _ in meaning.examples(BANK)]

    @mock.patch.multiple(meaning, CLOSE_ENOUGH=.5, LEAD=.04, WORDS=.05, POINTED=.03, SAME=.01, SHORT_LEAD=.04, TOGETHER=.2, ELSEWHERE=.04)
    def test_a_fact_must_lead_the_questions_that_no_fact_answers(self):  # the rule, with round numbers; the chosen ones are in meaning.py
        x = object.__new__(meaning.Meaning)
        x.card = {"a.1": "a", "a.2": "a", "b.1": "b"}
        for near, words, fact in (({"a.1": .8, "a.2": .7, "b.1": .79, None: .7}, (), "a.1"), ({"a.1": .8, None: .74}, (), "a.1"), ({"a.1": .8, None: .765}, (), None),
                                  ({"a.1": .8, None: .75}, ("a", .5), "a.1"), ({"a.1": .8, None: .74}, ("b", .5), None), ({"a.1": .8, None: .9}, ("a", 1), None),
                                  ({"a.1": .8, "b.1": .77, None: .7}, ("b", .5), "b.1"), ({"a.1": .8, "b.1": .7, None: .7}, ("b", .5), "a.1"),
                                  ({"a.1": .49, None: .1}, ("a", 1), None), ({"a.1": .5, None: .1}, (), "a.1"), ({None: .9}, (), None)):
            with self.subTest((near, words)):
                self.assertEqual(x.choose(near, *words), fact)
        for card, none, lead, strange in (("a", .84, (), False), ("a", .86, (), True), ("b", .74, (), False), ("b", .76, (), True), ("a", .79, (0,), False), ("a", .81, (0,), True)):
            x.near = lambda q, none=none: {"a.1": .8, "a.2": .5, "b.1": .7, None: none}
            self.assertEqual(x.strange("?", card, *lead), strange)
        # a, b: how close the facts are; none: how close the closest question without an answer is
        for a, b, none, card, here, fact in ((.8, .7, .74, None, "c", "a.1"), (.8, .7, .765, None, "c", None), (.8, .7, .77, "a", "c", "a.1"), (.8, .7, .755, None, "a", "a.1"),
                                             (.8, .7, .775, None, "a", None), (.8, .77, .7, "b", "b", "b.1"), (.49, .1, .1, "a", "a", None), (.8, .7, .785, "a", "a", "a.1")):
            x.near = lambda q, near={"a.1": a, "b.1": b, None: none}: near
            with self.subTest((a, b, none, card, here)):
                self.assertEqual(x.short("?", card, here), fact)
        x.near = lambda q: {None: .5}
        self.assertIsNone(x.short("?", None, "a"))
        # a question that leans on the one before: the topics count double, 20% comes from the two together, and another topic counts less
        for alone, both, card, here, fact in ((.7, .7, "a", "a", "a.1"), (.74, .7, "a", "a", "a.1"), (.76, .7, "a", "a", None), (.68, .7, None, "a", None),
                                              (.65, .7, None, "a", "a.1"), (.65, .7, None, "c", None), (.62, .6, None, "c", "a.1")):
            x.near = lambda q, alone=alone, both=both: {"a.1": .7, "b.1": .3, None: both if q == "Before? And?" else alone}
            with self.subTest((alone, both, card, here)):
                self.assertEqual(x.short("And?", card, here, "Before?"), fact)
        self.assertEqual(x.topics({"a.1": .8, "b.1": .7, None: .75}), {"a"})
        self.assertEqual(x.topics({"a.1": .4, "b.1": .45, None: .1}), set())

    def test_three_close_examples_count_more_than_one(self):
        x = object.__new__(meaning.Meaning)
        x.end, x.last, x.loaded, x.vector = None, (None, None), True, lambda text, seconds: [1., 0.]
        x.middle, x.doubt, x.middle_doubt, x.last_doubt = [0., 0.], [0., 0.], 0, 0
        x.ids, x.rows = ["a.1"] * 4 + [None] * 4, [[.7, 0], [.7, 0], [.7, 0], [0, 1], [.9, 0], [.3, 0], [.3, 0], [0, 1]]
        x.place = [(0, 1)] * 8  # measured from zero, and taken as they are
        with mock.patch.object(meaning, "ALL", 0):
            self.assertEqual({i: round(s, 6) for i, s in x.near("?").items()}, {"a.1": .7, None: .5})
        x.last, x.last_doubt = (None, None), 99  # what was learned about questions without an answer counts, up to a limit
        with mock.patch.multiple(meaning, ALL=.4, DOUBT=.02, MOST=4):
            self.assertEqual({i: round(s, 6) for i, s in x.near("?").items()}, {"a.1": .91, None: .73})

    def test_questions_without_an_answer_are_learned(self):
        rows = [[math.cos(a), math.sin(a)] for a in (.1, .2, .3, 1.2, 1.3, 1.4)]
        ids, center = ["a.1", "a.1", "b.1", None, None, None], meaning.middle(rows)
        self.assertEqual([round(c, 3) for c in center], [round(sum(r[n] for r in rows) / 6, 3) for n in (0, 1)])
        *weights, last = meaning.doubt(rows, ids, center)
        for row, i in zip(rows, ids):
            far = math.dist(row, center)
            self.assertEqual(sum(w * (a - c) / far for w, a, c in zip(weights, row, center)) + last > 0, i is None)
        self.assertEqual(meaning.doubt(rows, ids, center), [*weights, last])  # the same every time

    def test_the_file_of_vectors(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            self.assertEqual(sum(len(b["input"]) for p, b in fake.seen if p == "embed"), len(set(self.texts)))
            self.assertEqual(meaning.Meaning(BANK, "m", self.path).near("hi").keys(), {None, *(f["id"] for f in BANK["facts"])})
            whole = self.path.read_bytes()
            for name, data in {"another model": None, "cut short": whole[:-4], "not a multiple": whole[:-3], "empty": b"", "not JSON": b"x\n", "a list": b"[]\n",
                               "too deep": b"[" * 200_000 + b"\n", "other numbers": whole[:-4] + b"\0\0\0@", "no size": b"{}\n", "no digest": whole.replace(b'"digest": "d1"', b'"digest": null')}.items():
                other = Path(self.folder.name) / "other"
                other.write_bytes(whole if data is None else data)
                with self.subTest(name), self.assertRaisesRegex(m.UnusableModel, "Run: python meaning.py"):
                    meaning.Meaning(BANK, "m2" if data is None else "m", other)
            changed = {**BANK, "facts": [{**BANK["facts"][0], "en": {**BANK["facts"][0]["en"], "ask": ["new"]}}, *BANK["facts"][1:]]}
            with self.assertRaisesRegex(m.ModelError, "does not fit"):
                meaning.Meaning(changed, "m", self.path)
            with self.assertRaisesRegex(m.ModelError, "not been read"):
                meaning.Meaning(BANK, "m", self.path.with_name("missing"))
        self.assertEqual([p.name for p in self.path.parent.glob("*.part")], [])

    def test_a_changed_head_is_noticed_and_nothing_is_taken_from_it(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            whole = self.path.read_bytes()
            head, _, body = whole.partition(b"\n")
            head = json.loads(head)
            head["texts"][:2] = head["texts"][1::-1]  # two examples trade their vectors
            self.path.write_bytes(json.dumps(head).encode() + b"\n" + body)
            with self.assertRaisesRegex(m.UnusableModel, "damaged"):
                meaning.Meaning(BANK, "m", self.path)
            fake.seen = []
            meaning.learn(BANK, "m", self.path)
            self.assertEqual(sum(len(b["input"]) for p, b in fake.seen if p == "embed"), len(set(self.texts)))
            self.assertEqual(self.path.read_bytes(), whole)

    def test_the_same_question_in_a_new_message_checks_the_model_again(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            x = meaning.Meaning(BANK, "m", self.path)
            x.start()
            x.near("hi")
            fake.seen = []
            x.near("hi")
            self.assertEqual(fake.seen, [])  # within one message once is enough
            fake.entry["digest"] = "d2"
            x.start()
            with self.assertRaisesRegex(m.UnusableModel, "not the same model"):
                x.near("hi")

    def test_numbers_that_are_no_vectors_are_refused_even_with_a_matching_checksum(self):
        for wrong in ([math.nan, 1], [math.inf, 0], [2, 0], [0, 0]):
            rows = array("f", [1, 0] * (len(self.texts) - 1) + wrong)
            if sys.byteorder == "big":
                rows.byteswap()
            head = {"made_from": meaning.fingerprint(BANK, "m"), "digest": "d1", "size": 2, "texts": []}
            head["sha256"] = meaning.checksum(head, rows.tobytes())
            self.path.write_bytes(json.dumps(head).encode() + b"\n" + rows.tobytes())
            with self.subTest(wrong), self.assertRaisesRegex(m.UnusableModel, "damaged"):
                meaning.Meaning(BANK, "m", self.path)

    def test_the_tag_latest_means_the_same_model(self):
        self.assertEqual(meaning.file_for("m:latest"), meaning.file_for("m"))
        self.assertEqual(meaning.fingerprint(BANK, "m:latest"), meaning.fingerprint(BANK, "m"))
        self.assertNotEqual(meaning.fingerprint(BANK, "m:567m"), meaning.fingerprint(BANK, "m"))

    def test_two_runs_at_once_do_not_disturb_each_other(self):
        errors = []

        def work():
            try:
                meaning.learn(BANK, "m", self.path)
            except Exception as e:
                errors.append(e)
        with FakeOllama():
            runs = [threading.Thread(target=work) for _ in range(4)]
            [r.start() for r in runs]
            [r.join() for r in runs]
            if os.name == "nt":  # Windows may refuse to replace a file at the very same moment, but one run always gets through
                self.assertTrue(len(errors) < 4 and all(isinstance(e, PermissionError) for e in errors), errors)
            else:
                self.assertEqual(errors, [])
            self.assertEqual(meaning.Meaning(BANK, "m", self.path).near("hi").keys(), {None, *(f["id"] for f in BANK["facts"])})
        self.assertEqual([p.name for p in self.path.parent.iterdir()], ["v"])

    def test_only_new_examples_are_read_again(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            for change, wanted in (("nothing", []), ("a question", ["new one"]), ("the model", None)):
                fake.seen = []
                bank = BANK
                if change == "a question":
                    bank = {**BANK, "facts": [{**BANK["facts"][0], "en": {**BANK["facts"][0]["en"], "ask": [*BANK["facts"][0]["en"]["ask"], "new one"]}}, *BANK["facts"][1:]]}
                if change == "the model":
                    fake.entry["digest"] = "d2"
                meaning.learn(bank, "m", self.path)
                read = [q for p, b in fake.seen if p == "embed" for q in b["input"]]
                with self.subTest(change):
                    self.assertEqual(sorted(read), sorted(set(self.texts) if wanted is None else wanted))
                    meaning.Meaning(bank, "m", self.path)

    def test_a_run_that_fails_keeps_the_old_file(self):
        self.path.write_text("old")
        with FakeOllama("missing"), self.assertRaises(m.ModelError):
            meaning.learn(BANK, "m", self.path)
        self.assertEqual(([p.name for p in self.path.parent.iterdir()], self.path.read_text()), (["v"], "old"))

    def test_a_model_that_changed_is_noticed_at_any_time(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            x = meaning.Meaning(BANK, "m", self.path)
            self.assertEqual(x.near("hi").keys(), {None, *(f["id"] for f in BANK["facts"])})
            fake.entry["digest"], fake.seen = "d2", []
            with self.assertRaisesRegex(m.UnusableModel, "not the same model as before. Run: python meaning.py m"):
                x.near("a question")
            self.assertNotIn("embed", fake.paths())

    def test_the_model_is_loaded_once_and_only_when_needed(self):
        with FakeOllama() as fake:
            meaning.learn(BANK, "m", self.path)
            fake.seen.clear()
            x = meaning.Meaning(BANK, "m", self.path)
            self.assertEqual(fake.seen, [])
            x.near("hi"), x.near("bye")
            self.assertEqual([b["input"] for p, b in fake.seen if p == "embed"], [["Hello"], ["hi"], ["bye"]])

    def test_a_folder_that_cannot_be_written_is_noticed_before_the_work(self):
        self.path.write_text("a file, not a folder")
        with FakeOllama() as fake, self.assertRaises(OSError):
            meaning.learn(BANK, "m", self.path / "v")
        self.assertEqual(fake.seen, [])

    def test_the_additional_examples(self):
        more = meaning.more_examples()
        self.assertEqual(set(more["ask"]), {f["id"] for f in BANK["facts"]})
        by_words = {}  # an example must not be there twice, least of all with two answers; facts.json alone is from version 2.0
        bare = lambda q: re.sub(r"[\W_]+", "", q.lower())  # noqa: E731
        for q, fact in meaning.examples(BANK):
            by_words.setdefault(bare(q), []).append(fact)
        self.assertEqual({q: ids for q, ids in by_words.items() if len(set(ids)) > 1}, {})
        self.assertEqual([q for qs in [*more["ask"].values(), more["not_ours"]] for q in qs if len(by_words[bare(q)]) > 1], [])
        mine = {facts.plain(q).rstrip("?？") for q in [*more["not_ours"], *(q for qs in more["ask"].values() for q in qs)]}
        for path in (ROOT / "examples").glob("meetings*.json"):
            said = {facts.plain(text).rstrip("?？") for x in json.loads(path.read_text(encoding="utf-8"))["meetings"] for text, _ in x["turns"]}
            self.assertEqual(said & mine, set(), path.name)
        for path in (ROOT / "examples").glob("questions*.json"):
            tests = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(tests, dict):
                asked = {facts.plain(q).rstrip("?？") for q in [*(x["q"] for k in ("answerable", "follow_ups", "follow_ups_unanswerable") for x in tests.get(k, [])), *tests["unanswerable"]]}
                self.assertEqual(asked & mine, set(), path.name)


class Asking(unittest.TestCase):
    q = "Which improvement will customers see first in the upcoming version of the software?"
    two = "How much is the pilot, and do you sponsor local events?"

    def talk(self, answer, close=(), strange=False, short=None):
        asked, notes = [], []

        def find(text, card=None, p=0):
            asked.append((text, card, p))
            if isinstance(answer, Exception):
                raise answer
            return answer(text) if callable(answer) else answer, set(close)
        find.strange = lambda text, card, *lead: asked.append((text, "strange", card, *lead)) or strange
        find.start = lambda: None
        find.short = lambda text, card, here, before: asked.append((text, "short", card, here, *([before] if before else []))) or (answer(text) if callable(answer) else short)
        return dialogue.Dialogue(BANK, meaning=find, note=notes.append), asked, notes

    @staticmethod
    def each(**facts_of):
        """Meaning that knows each question by a word in it: each(setup="price.setup")."""
        return lambda text: next((fact.replace("_", "-") for word, fact in facts_of.items() if word in text), None)

    def words(self, d, **share):
        """Make the words point to these topics; the rest of the probability goes to no answer."""
        first = {f["card"]: f["id"] for f in reversed(BANK["facts"])}
        found = {first[card]: p for card, p in share.items()}
        found[None] = 1 - sum(found.values())
        return mock.patch.object(d, "finder", mock.Mock(return_value=found, cards=d.finder.cards, card=d.finder.card))

    def test_each_new_question_is_asked_and_small_talk_is_not(self):
        d, asked, _ = self.talk("price.monthly")
        self.assertEqual(d.reply("How much is the pilot?")["cards"], ["price"])
        self.assertEqual(d.reply("Nice to meet you.")["action"], "silent")
        self.assertEqual([a[:2] for a in asked], [("How much is the pilot?", "price")])
        self.assertGreater(asked[0][2], .9)

    def test_a_question_is_decided_by_meaning(self):
        self.assertEqual(dialogue.Dialogue(BANK).reply(self.q)["action"], "fallback")
        d, asked, _ = self.talk("roadmap.next")
        r = d.reply(self.q)
        self.assertEqual((r["facts"][0], r["cards"], len(asked)), ("roadmap.next", ["roadmap"], 1))
        self.assertTrue(facts.Check(BANK)(r["text"])["ok"])

    def test_meaning_can_decline_what_the_words_would_answer(self):
        self.assertEqual(dialogue.Dialogue(BANK).reply("How much is the pilot?")["action"], "answer")
        self.assertEqual(self.talk(None)[0].reply("How much is the pilot?")["action"], "fallback")

    def test_two_topics_are_offered_only_when_both_are_close(self):
        for close, action in (((), "fallback"), (("price",), "fallback"), (("price", "contract"), "clarify")):
            d, _, _ = self.talk(None, close)
            with self.subTest(close), self.words(d, price=.4, contract=.35):
                self.assertEqual(d.reply(self.q)["action"], action)

    def test_words_that_are_sure_choose_the_fact_in_the_topic(self):
        for p, fact in ((.66, "price.monthly"), (.64, "price.setup")):
            d, _, _ = self.talk("price.setup")
            with self.subTest(p), self.words(d, price=p):
                self.assertEqual(d.find(self.q), (fact, None))

    def test_a_fact_that_may_not_be_said_is_not_said(self):
        bank = {**BANK, "facts": [{**f, "status": "never"} if f["card"] == "roadmap" else f for f in BANK["facts"]]}
        d = dialogue.Dialogue(bank, meaning=mock.Mock(return_value=("roadmap.next", set()), strange=lambda *a: False))
        self.assertEqual(d.reply(self.q)["action"], "fallback")

    def test_a_follow_up_is_not_sent_without_its_context(self):
        d, asked, _ = self.talk("contract.notice")
        with self.words(d, security=.3, price=.25):
            d.find("Would they?")
            self.assertEqual(len(asked), 1)  # nothing came before it
            d.before = {"question": "Is it safe?", "card": "security"}
            d.find("Would they?")
            self.assertEqual(asked[1:], [("Would they?", "short", "security", "security", "Is it safe?")])

    def test_a_short_question_with_its_own_meaning_does_not_follow_the_topic_before(self):
        d, _, _ = self.talk("price.monthly", short="weather.cancel")
        d.reply("How much is the pilot?")
        self.assertEqual(d.reply("And could we pay less?")["facts"][0], "weather.cancel")

    def test_really_after_let_me_check_does_not_confirm_an_older_answer(self):
        d, _, _ = self.talk("price.monthly")
        d.reply("How much is the pilot?")
        self.assertEqual(d.reply("Really?")["action"], "answer")
        d.meaning = self.talk(None, strange=True)[0].meaning
        for text in ("Do you like jazz?", "Really?", "Can you say that again?"):
            self.assertEqual(d.reply(text)["action"], "fallback", text)

    def test_one_question_of_two_is_answered_and_the_other_is_not_forgotten(self):
        for q in ("Can we cancel whenever we like, and do you also sell insurance?", "Do you sell insurance to guests, and can we cancel the contract whenever we like?"):
            d, _, _ = self.talk(self.each(cancel="contract.notice"))
            r = d.reply(q)
            self.assertEqual((r["action"], r["cards"]), ("answer", ["contract"]))
            self.assertTrue(r["text"].endswith(BANK["frames"]["en"]["rest"]))
            self.assertEqual(facts.Check(BANK)(r["text"])["removed"], [])

    def test_a_second_question_about_an_unanswered_first_one_is_declined(self):
        d, _, _ = self.talk(self.each(much="price.monthly", 多少="price.monthly", long="onboarding.time"))
        for q in ("Do you sell training sessions, and how much do they cost?", "Could you build a custom report, and how long would it take?", "有上门培训吗？多少钱？"):
            d.start_over()
            self.assertEqual(d.reply(q)["action"], "fallback", q)

    def test_meaning_corrects_the_words_in_each_question_of_a_message(self):
        q = "How hefty is the recurring bill? Does getting started incur a one-time charge?"  # the words alone take the second one for the time of the setup
        for text in (q, q.replace("? D", ", and d")):
            d, _, _ = self.talk(self.each(hefty="price.monthly", getting="price.setup"))
            for _ in range(2):
                self.assertEqual(d.reply(text)["facts"], ["price.monthly", "price.setup"])

    def test_each_question_of_a_message_follows_the_one_before_it(self):
        d, asked, _ = self.talk(self.each(pilot="price.monthly", setup="price.setup"))
        d.reply("How much is the pilot? And for the setup?")
        self.assertEqual(asked[1], ("And for the setup?", "short", "onboarding", "price", "How much is the pilot?"))

    def test_a_short_question_after_one_without_an_answer(self):
        known = self.each(price="price.monthly", much="price.monthly", setup="price.setup")
        for strange, q, ids in ((False, "Do you sell boats? How much is it?", []), (False, "Do you sell boats? Is there a setup fee?", ["price.setup"]),
                                (True, "Do you sell boats? Is there a setup fee?", []), (True, "Do you sell boats? Could you tell me whether there is a setup fee for new customers?", ["price.setup"])):
            d, asked, _ = self.talk(known, strange=strange)
            with self.subTest((strange, q)):
                r = d.reply(q)
                self.assertEqual(r["facts"][:1], ids)
                self.assertTrue(r["text"].endswith("let me check and come back to you today."))
        d, asked, _ = self.talk(known)
        d.reply("Do you sell boats? Is there a setup fee?")
        self.assertEqual(asked[-1], ("Do you sell boats? Is there a setup fee?", "strange", "price", dialogue.OF_LOST))

    def test_and_at_the_start_does_not_keep_a_clear_question_open(self):
        d, _, _ = self.talk(self.each(setup="price.setup", contract="contract.none", 合同="contract.none"))
        for q, ids in (("Do you sell boats? And is there a setup fee?", ["price.setup"]), ("你们卖船吗？对了，要签长合同吗？", ["contract.none"]), ("Do you sell boats? And that contract?", [])):
            with self.subTest(q):
                d.start_over()
                self.assertEqual(d.reply(q)["facts"][:1], ids)

    def test_commas_between_questions(self):
        for text, parts in (("How much is the pilot, is there a setup fee, can we cancel?", 3), ("试用多久，多少钱，能取消吗？", 3), ("When it rains, can we cancel?", 1), ("If it rains, can we cancel?", 1),
                            ("Can you tell me, is there a setup fee?", 1), ("How do guides, guests and owners log in?", 1), ("What we need to know is, who owns the company?", 1)):
            with self.subTest(text):
                self.assertEqual(len(dialogue.listed(text)), parts)
        d, _, _ = self.talk(self.each(pilot="price.monthly", setup="price.setup", cancel="contract.notice"))
        self.assertEqual(d.reply("How much is the pilot, is there a setup fee, can we cancel?")["facts"], ["price.monthly", "price.setup", "contract.notice"])

    def test_really_is_about_the_last_answer_also_when_the_model_failed(self):
        d, _, _ = self.talk(m.ModelError("Ollama is gone."))
        d.reply("How much is the pilot? Can we cancel the contract?")
        self.assertEqual(d.reply("Really?")["cards"], ["contract"])

    def test_the_words_decide_when_the_model_fails_between_two_questions(self):
        def gone(text):
            if "contract" in text:
                raise m.ModelError("Ollama is gone.")
            return "price.monthly"
        d, _, notes = self.talk(gone)
        r = d.reply("How much is the pilot? Can we cancel the contract?")
        self.assertEqual((r["cards"], r["search"], len(notes)), (["price", "contract"], "words only", 1))

    def test_a_reply_says_whether_search_by_meaning_worked(self):
        d, _, _ = self.talk("price.monthly")
        self.assertEqual([d.reply(t)["search"] for t in ("How much is the pilot?", "Nice to meet you.")], ["words and meaning"] * 2)
        d, _, _ = self.talk(m.ModelError("Ollama is gone."))
        self.assertEqual(d.reply("How much is the pilot?")["search"], "words only")
        self.assertNotIn("search", dialogue.Dialogue(BANK).reply("How much is the pilot?"))

    def test_a_polite_opening_is_not_a_question_that_stays_open(self):
        d, asked, _ = self.talk(self.each(setup="price.setup", 设置="price.setup"))
        for q, rest in (("Good morning, how are you? Is there a setup fee?", "Is there a setup fee?"), ("Is this a good time? Is there a setup fee?", "Is there a setup fee?"), ("今天忙吗？有设置费吗？", "有设置费吗？"),
                        ("How's the weather over there? Is there a setup fee?", "Is there a setup fee?"), ("你们好，最近忙不忙？有设置费吗？", "有设置费吗？"),
                        ("Is there a setup fee? Is this a good time?", "Is there a setup fee?"),
                        ("Does that make sense? Is there a setup fee?", "Is there a setup fee?"), ("Quick question, okay? Is there a setup fee?", "Is there a setup fee?"), ("请问，有设置费吗？", "有设置费吗？")):
            asked.clear()
            d.start_over()
            r = d.reply(q)
            self.assertEqual((asked[0][0], r["cards"]), (rest, ["price"]))
            self.assertFalse(r["text"].endswith((BANK["frames"]["en"]["rest"], BANK["frames"]["zh"]["rest"])), q)
        for q in ("How are things going with the integrations?", "你们的客服怎么样？", "Is this a good time to cancel?", "你们周末有空吗？", "你们周末方便吗？", "How is the weather handled?"):
            self.assertIsNone(dialogue.POLITE.fullmatch(q), q)

    many = staticmethod(lambda text: Asking.each(pilot="price.monthly", setup="price.setup", contract="contract.notice", people="team.size", weekend="support.weekend", encrypted="security.encryption",
                                                 audit="security.audit", big="team.size", 试用="price.monthly", 设置="price.setup")(text))

    def test_an_open_question_is_named_beside_two_answers_and_a_repeat(self):
        d, _, _ = self.talk(self.many)
        r = d.reply("How much is the pilot? Can we cancel the contract? Do you sell insurance?")
        self.assertEqual((r["cards"], r["text"].endswith(BANK["frames"]["en"]["rest"])), (["price", "contract"], True))
        d.start_over()
        d.reply("How much is the pilot?")
        r = d.reply("How much is the pilot, and do you sell insurance?")
        self.assertTrue(r["text"].startswith("As I said") and r["text"].endswith(BANK["frames"]["en"]["rest"]), r["text"])

    def test_no_question_is_dropped_without_a_word(self):
        d, _, _ = self.talk(self.many)
        q = "How much is the pilot? Can we cancel the contract? How many people are there?"
        r = d.reply(q)
        self.assertEqual((len(r["cards"]), r["text"].endswith(BANK["frames"]["en"]["rest"])), (3, False))
        d.start_over()
        r = d.reply(q + " Do you offer weekend support?")
        self.assertEqual((len(r["cards"]), r["text"].endswith(BANK["frames"]["en"]["rest"])), (3, True))
        d.start_over()
        r = d.reply("How much is the pilot? Can we cancel the contract? Is there a setup fee?")
        self.assertEqual(r["facts"], ["price.monthly", "contract.notice", "price.setup"])

    def test_two_questions_on_one_topic_are_both_answered_also_the_second_time(self):
        for q, both in (("How much is the pilot? Is there a setup fee?", ["price.monthly", "price.setup"]), ("试用多少钱？有设置费吗？", ["price.monthly", "price.setup"]),
                        ("Is there a setup fee, and how much is the pilot?", ["price.setup", "price.monthly"])):
            d, _, _ = self.talk(self.many)
            for before in ("", "How much is the pilot?", q):
                if before:
                    d.reply(before)
                with self.subTest((q, before)):
                    self.assertEqual(d.reply(q)["facts"], both)

    def test_a_follow_up_is_about_the_last_question_that_got_an_answer(self):
        for q, last, card in (("How much is the pilot? Can we cancel the contract?", "Can we cancel the contract?", "contract"), ("Can we cancel the contract? How much is the pilot?", "How much is the pilot?", "price"),
                              ("How much is the pilot? Can we cancel the contract? Do you sell insurance?", "Can we cancel the contract?", "contract")):
            d, asked, _ = self.talk(self.many)
            d.reply(q)
            asked.clear()
            with self.subTest(q):
                d.reply("And after that?")
                self.assertEqual((asked[0][1], *asked[0][3:]), ("short", card, last))
                d.reply(q)
                for again in ("Can you say that again?", "Really?"):  # the topic stays with its question
                    r = d.reply(again)
                    self.assertEqual((d.before["question"], d.before["card"]), (last, card), again)
                self.assertEqual(r["cards"], [card])

    def test_really_repeats_the_last_answer(self):
        for q, last in (("Is the data encrypted? Have you had an outside audit?", "security.audit"), ("Is there a setup fee? How big is your team?", "team.size"), ("Is there a setup fee?", "price.setup")):
            d, _, _ = self.talk(self.many)
            d.reply(q)
            with self.subTest(q):
                self.assertEqual(d.reply("Really?")["facts"], [last])
                self.assertEqual(d.reply("Really?")["facts"], [last])

    def test_the_tool_for_the_limits_has_time_for_every_question(self):
        started = []
        with mock.patch.object(fit, "SETS", ("two",)), mock.patch.object(meaning, "WORDS", 0), mock.patch.object(meaning, "LEAD", 0), \
                mock.patch.object(meaning, "Meaning") as made, contextlib.redirect_stdout(io.StringIO()):
            made.return_value = mock.Mock(card={}, start=lambda: started.append(1), near=lambda q: {None: len(started)}, choose=lambda *a: None)
            fit.main("m")
        self.assertEqual(len(started), len(json.loads((ROOT / "examples/questions_two.json").read_text(encoding="utf-8"))["unanswerable"]))

    def test_all_questions_of_a_message_share_one_time_limit(self):
        with FakeOllama() as fake, tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "v"
            meaning.learn(BANK, "m", path)
            d = dialogue.Dialogue(BANK, meaning=meaning.Meaning(BANK, "m", path))
            d.meaning.wake()
            fake.problem, start = "slow", time.monotonic()
            with mock.patch.object(meaning, "until", lambda seconds: m.until(1)):
                d.reply("Is there a setup fee? Do you have refunds? Is there weekend support? How big is the team? Can we add a logo?")
            self.assertLess(time.monotonic() - start, 1.6)

    def test_a_short_question_is_decided_by_meaning_too(self):
        for q, card in (("And could we pay less?", "price"), ("What about refunds?", "payments")):
            for short, action in (("price.setup", "answer"), (None, "fallback")):
                d, asked, _ = self.talk("price.monthly", short=short)
                d.reply("How much is the pilot?")
                with self.subTest((q, short)):
                    self.assertEqual(d.reply(q)["action"], action)
                    self.assertEqual(asked[1:], [(q, "short", card, "price", *(["How much is the pilot?"] if q.startswith("And") else []))])

    def test_which_short_questions_lean_on_the_one_before(self):
        for q in ("And for a year?", "Would they?", "So who pays?", "Is that extra?", "那之后呢？", "还有吗？", "具体几天？", "它安全吗？", "多久？", "包含这些吗？"):
            self.assertTrue(dialogue.leans(q), q)
        for q in ("Any setup fee?", "Which languages?", "Sort by land?", "有年付折扣吗？", "支持几种语言？"):
            self.assertFalse(dialogue.leans(q), q)

    def test_a_remark_or_a_second_question_does_not_pass_unchecked(self):
        for strange, action in ((False, "answer"), (True, "fallback")):
            d, _, _ = self.talk(None, strange=strange)
            d.reply("Our canyon has no signal at all.")
            self.assertEqual(d.reply("Could it run there?")["action"], action)
        self.assertEqual(self.talk(None)[0].reply("What does it cost, and how do we get out if we don't like it?")["action"], "fallback")

    def test_when_the_model_fails_the_words_decide_and_it_gets_a_pause(self):
        now = [1000.]
        for error, waits in ((m.ModelError("Ollama is not running on this computer."), ((0, 1), (30, 1), (31, 2))), (m.UnusableModel("m runs in the cloud."), ((0, 1), (30, 1), (9999, 1)))):
            d, asked, notes = self.talk(error)
            with mock.patch.object(dialogue.time, "monotonic", lambda: now[0]):
                for wait, calls in waits:
                    now[0] += wait
                    self.assertEqual(d.reply(self.q)["action"], "fallback")
                    self.assertEqual((len(asked), len(notes)), (calls, calls))
            self.assertIn("from now on" if isinstance(error, m.UnusableModel) else "for the next minute", notes[0])

    def test_a_model_that_fails_at_the_start_is_tried_again(self):
        with FakeOllama() as fake, tempfile.TemporaryDirectory() as folder:
            path, notes, now = Path(folder) / "v", [], [1000.]
            meaning.learn(BANK, "m", path)
            fake.problem = "missing"
            d = dialogue.Dialogue(BANK, meaning=meaning.Meaning(BANK, "m", path, notes.append), note=notes.append)
            with mock.patch.object(dialogue.time, "monotonic", lambda: now[0]):
                d.ask_model(d.meaning.wake)
                fake.problem = None
                now[0] += 61
                self.assertEqual(d.ask_model(lambda: None in d.meaning.near("hi")), (True, True))
        self.assertEqual([n.split()[0] for n in notes], ["Loading", "Ollama"])

    def test_the_program_goes_on_without_the_model(self):
        nobody = COPILOT.format(unused_port())
        r = run(nobody, "How much is the pilot?", "--embed", "never-prepared")
        said = json.loads(r.stdout)
        self.assertEqual((r.returncode, said["cards"], said["search"]), (0, ["price"], "words only"))
        self.assertIn("Run: python meaning.py never-prepared Searching by words only.", r.stderr)
        r = run(nobody, "Do you own any patents?", "--model", "x")
        self.assertEqual((r.returncode, "Traceback" in r.stderr), (0, False))

    def test_wrong_options_are_explained_without_a_traceback(self):
        for program, options, expected in (("copilot", ("Why?", "--embed", ""), "name of the model is empty"), ("copilot", ("Why?", "--embed", "m", "--model", "m"), "not allowed with"),
                                           ("copilot", ("--v1",), "needs a question"), ("copilot", ("Why?", "--v1", "--embed", "m"), "for version 2"),
                                           ("evaluate", ("--set", "dev", "--embed", "m"), "needs --v2 or --meetings"), ("evaluate", ("--v2", "--embed"), "expected one argument"),
                                           ("evaluate", ("--v2", "--set", "nothing"), "invalid choice"), ("evaluate", ("--meetings", "--set", "dev"), "does not use"),
                                           ("evaluate", ("--save", "x"), "needs --v2")):
            r = run(str(ROOT / f"{program}.py"), *options)
            with self.subTest(options):
                self.assertEqual((r.returncode, "Traceback" in r.stderr), (2, False))
                self.assertIn(expected, r.stderr)
        for program, options, expected in (("evaluate", ("--v2", "--embed", "never-prepared"), "Run: python meaning.py never-prepared$"), ("fit", ("never-prepared",), "Run: python meaning.py never-prepared$"),
                                           ("meaning", (), "^Usage"), ("fit", (" ",), "^Usage"),
                                           ("evaluate", ("--v2", "--save", "no/such/folder"), "^The answers cannot be saved")):
            r = run(str(ROOT / f"{program}.py"), *options)
            with self.subTest(options):
                self.assertEqual((r.returncode, bool(re.search(expected, r.stderr.strip()))), (1, True), r.stderr)


if __name__ == "__main__":
    unittest.main()
