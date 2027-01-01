"""Find a fact by meaning, with a local Ollama embedding model, and notice questions that no fact answers.

The example questions in facts.json and in meaning.json are turned into vectors once, and again after the examples or
the model change:

  ollama pull bge-m3
  python meaning.py bge-m3

This takes seven to ten minutes the first time and writes about 34 MB to local/, which is not part of the repository. After
that, a question needs one to three vectors from Ollama on this computer. It is compared with all examples, in both languages.
"""
import hashlib
import heapq
import json
import math
import os
import random
import re
import signal
import statistics
import sys
import tempfile
from array import array
from operator import mul
from pathlib import Path

from local_model import ModelError, UnusableModel, embed, installed, until

HERE = Path(__file__).parent
FOLDER = HERE / "local"
EXAMPLES = 3  # one example alone can be close by accident
ALL = .3  # the average of all examples of a fact counts for this much
DOUBT, MOST = .02, 4  # how much the learned doubt counts, which goes from -MOST, a fact fits, to MOST, no fact does
CLOSE_ENOUGH = .35  # less than this is not about the same thing
LEAD, WORDS = .13, .06  # chosen for bge-m3 with fit.py; another model needs its own
POINTED, SAME, SHORT_LEAD = .03, .01, .12  # for a short question after another one, chosen on questions_dev4, _check to _check_4 and _gpt_4 to _gpt_9
TOGETHER, ELSEWHERE = .35, .05  # the same, for one that leans on the question before
STRANGE = .05  # chosen on meetings.json, questions_dev2.json and questions_dev4.json

times = getattr(math, "sumprod", None) or (lambda a, b: sum(map(mul, a, b)))  # sumprod is faster and needs Python 3.12


def more_examples():
    return json.loads((HERE / "examples" / "meaning.json").read_text(encoding="utf-8"))


def examples(bank):
    """(question, fact id), or None as the id when no fact answers the question."""
    more, ids = more_examples(), {f["id"] for f in bank["facts"]}
    out = [(q, f["id"]) for f in bank["facts"] for lang in ("en", "zh") for q in f[lang]["ask"]]
    out += [(q, i) for i, qs in more["ask"].items() if i in ids for q in qs]
    return out + [(q, None) for lang in ("en", "zh") for q in bank["not_ours"][lang]] + [(q, None) for q in more["not_ours"]]


def fingerprint(bank, model):
    return hashlib.sha256(json.dumps([model.removesuffix(":latest"), examples(bank)], ensure_ascii=False).encode()).hexdigest()[:16]


def mark(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def file_for(model):
    return FOLDER / f"meaning-{re.sub('[^A-Za-z0-9._-]', '_', model.removesuffix(':latest'))}.vectors"


def learn(bank, model, path=None, batch=64, progress=lambda done, total: None):
    """The vectors, after one line of JSON that says what they were made from. Examples that the old file has already are
    not read again. Written whole or not at all: each run writes its own file and puts it in place at the end, so two
    runs at once do not disturb each other."""
    path, texts, rows = Path(path or file_for(model)), [q for q, _ in examples(bank)], array("f")
    try:
        head, old = read(path)
        known = dict(zip(head["texts"], old, strict=True))
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        head, known = {}, {}
    path.parent.mkdir(parents=True, exist_ok=True)
    number, half = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".part")  # first, because the rest takes minutes
    try:
        digest = installed(model, until(10))
        if head.get("digest") != digest:
            known = {}
        new = [q for q in dict.fromkeys(texts) if mark(q) not in known]
        for n in range(0, len(new), batch):
            vectors, _ = embed(model, new[n:n + batch], until(120), digest, len(next(iter(known.values()), [])) or None)
            known.update((mark(q), v) for q, v in zip(new[n:n + batch], vectors, strict=True))
            progress(min(n + batch, len(new)), len(new))
        for q in texts:
            rows.extend(known[mark(q)])
        vectors = [known[mark(q)] for q in texts]
        center = middle(vectors)
        if sys.byteorder == "big":
            rows.byteswap()
        body = rows.tobytes()
        head = {"made_from": fingerprint(bank, model), "digest": digest, "size": len(rows) // len(texts), "texts": [mark(q) for q in texts],
                "middle": center, "doubt": doubt(vectors, [i for _, i in examples(bank)], center)}
        head["sha256"] = checksum(head, body)
        with open(number, "wb", closefd=False) as f:
            f.write(json.dumps(head).encode() + b"\n" + body)
        os.close(number)
        number = None
        os.replace(half, path)
    except BaseException:
        if number is not None:
            os.close(number)
        os.unlink(half)
        raise
    return path


def middle(rows):
    return [math.fsum(column) / len(rows) for column in zip(*rows)]


def doubt(rows, ids, center, rounds=10, rate=1):
    """One weight for each number of a vector, and a last one: together they tell the questions that no fact answers from the
    others. Logistic regression, one example after the other. The result is the average over the second half, because the
    weights after the last example depend too much on that example."""
    far = [math.dist(row, center) or 1 for row in rows]
    data = [([(a - b) / d for a, b in zip(row, center)], i is None) for row, d, i in zip(rows, far, ids)]
    weights, last, total, taken, mixed = [0.] * len(center), 0., [0.] * (len(center) + 1), 0, random.Random(0)
    for n in range(rounds):
        mixed.shuffle(data)
        for k, (x, none) in enumerate(data):
            step = rate * (1 / (1 + math.exp(-max(-50, min(50, times(x, weights) + last)))) - none)
            weights, last = [w - step * a for w, a in zip(weights, x)], last - step
            if n >= rounds // 2 and k % 50 == 0:
                total, taken = [t + w for t, w in zip(total, [*weights, last])], taken + 1
    return [t / taken for t in total]


def checksum(head, body):
    """Covers the vectors and everything that is said about them: model, size, and which vector belongs to which example."""
    return hashlib.sha256(json.dumps({k: v for k, v in head.items() if k != "sha256"}, sort_keys=True).encode() + b"\n" + body).hexdigest()


def read(path):
    """(What the vectors were made from, the vectors), or an error if anything in the file is not as it was written."""
    head, _, body = path.read_bytes().partition(b"\n")
    head, rows = json.loads(head), array("f")
    rows.frombytes(body)
    size = head["size"]
    if type(size) is not int or size < 1 or len(rows) % size or head["sha256"] != checksum(head, body):
        raise ValueError
    if sys.byteorder == "big":
        rows.byteswap()
    rows = [rows[n:n + size] for n in range(0, len(rows), size)]
    if not all(abs(math.hypot(*row) - 1) < .001 for row in rows):  # false for nan too
        raise ValueError
    return head, rows


class Meaning:
    def __init__(self, bank, model, path=None, note=None):
        path, self.again = Path(path or file_for(model)), f"Run: python meaning.py {model}"
        self.end = None
        self.note, self.loaded, self.last = note or (lambda text: None), False, (None, None)
        self.model, self.ids = model, [i for _, i in examples(bank)]
        self.card = {f["id"]: f["card"] for f in bank["facts"]}
        try:
            head, self.rows = read(path)
            self.size, self.digest = head["size"], head["digest"]
            if not isinstance(self.digest, str) or not self.digest or head["made_from"] != fingerprint(bank, model) or len(self.rows) != len(self.ids):
                raise ValueError
            # All sentences are a little alike for the model. Measured from the middle of the examples, the differences show better.
            self.middle, (*self.doubt, last) = head["middle"], head["doubt"]
            if not len(self.middle) == len(self.doubt) == self.size:
                raise ValueError
            size, self.last_doubt = times(self.middle, self.middle), last
            self.middle_doubt = times(self.middle, self.doubt)
            self.place = [(times(row, self.middle) - size, math.dist(row, self.middle) or 1) for row in self.rows]
        except FileNotFoundError:
            raise UnusableModel(f"The examples have not been read by {model} yet. {self.again}") from None
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            raise UnusableModel(f"{path.name} is damaged or does not fit the fact bank any more. {self.again}") from None

    def start(self):
        """What the other side says now has 5 seconds in all, however many questions are in it."""
        self.end, self.last = until(5), (None, None)  # nothing is kept from the message before, so the model is checked again

    def vector(self, text, end):
        try:
            return embed(self.model, [text], end, self.digest, self.size)[0][0]
        except UnusableModel as e:
            raise UnusableModel(f"{e} {self.again}" if "not the same" in str(e) else str(e)) from e

    def wake(self):
        """Load the model, which takes longer than a question."""
        self.note(f"Loading {self.model}, at most 40 seconds.")
        self.loaded = True  # tried once: later, a conversation is waiting
        self.vector("Hello", until(40))

    def near(self, question):
        """How close the question is to each fact, and to None: {fact id: the average similarity of its closest examples}."""
        if question == self.last[0]:  # a follow-up can be compared twice in one turn
            return self.last[1]
        if not self.loaded:
            self.wake()
            self.start()
        v, all_of = self.vector(question, self.end or until(5)), {}
        m, far = times(v, self.middle), math.dist(v, self.middle) or 1
        for i, row, (to_middle, distance) in zip(self.ids, self.rows, self.place):
            all_of.setdefault(i, []).append((times(v, row) - m - to_middle) / far / distance)
        best = {i: statistics.fmean(heapq.nlargest(EXAMPLES, s)) + ALL * statistics.fmean(s) for i, s in all_of.items()}
        if None in best:
            unsure = (times(v, self.doubt) - self.middle_doubt) / far + self.last_doubt
            best[None] += DOUBT * max(-MOST, min(MOST, unsure))
        self.last = question, best
        return best

    def __call__(self, question, card=None, p=0):
        """(A fact id or None, the topics that are close). The card is the topic that the words point to, with the share p."""
        near = self.near(question)
        return self.choose(near, card, p), self.topics(near)

    def strange(self, question, card, lead=STRANGE):
        """Clearly closer to a question that no fact answers than to this topic. It stops an answer that the words chose
        with the help of what was said before, where the question alone does not show the whole meaning."""
        near = self.near(question)
        return near.get(None, -1) - max((s for i, s in near.items() if i and self.card[i] == card), default=-1) >= lead

    def short(self, question, card, here, before=None):
        """The fact for a short question after another one, or None. The topic that the words point to and the topic of the
        question before count a little more, because "And for a year?" does not show its whole meaning. For a question
        that leans on the one before, given as before, both count double, what the two mean together counts for a part, and a
        fact of another topic than before needs a little more."""
        both = self.near(f"{before} {question}") if before else {}
        near = self.near(question)
        if before:
            near = {i: (1 - TOGETHER) * s + TOGETHER * both[i] for i, s in near.items()}
        extra, less = (2, ELSEWHERE) if before else (1, 0)
        scores = {i: s + extra * POINTED * (self.card[i] == card) + (extra * SAME if self.card[i] == here else -less)
                  for i, s in near.items() if i and s >= CLOSE_ENOUGH}
        fact = max(scores, key=scores.get, default=None)
        return fact if fact and scores[fact] - near.get(None, -1) >= SHORT_LEAD else None

    def topics(self, near):
        """The topics closer than every question that no fact answers."""
        return {self.card[i] for i, s in near.items() if i and s >= CLOSE_ENOUGH and s > near.get(None, -1)}

    def choose(self, near, card=None, p=0):
        """The closest fact, if it leads the closest question that no fact answers. The words count too: a fact of the topic
        that they point to gets a little more, every other fact a little less."""
        scores = {i: s + WORDS * (p if self.card[i] == card else -p) for i, s in near.items() if i and s >= CLOSE_ENOUGH}
        fact = max(scores, key=scores.get, default=None)
        return fact if fact and scores[fact] - near.get(None, -1) >= LEAD else None


if __name__ == "__main__":
    from facts import load
    if len(sys.argv) != 2 or not sys.argv[1].strip() or sys.argv[1].startswith("-"):
        sys.exit("Usage: python meaning.py bge-m3")
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # ended from outside: clean up as after Ctrl-C
    try:
        made = learn(load(), sys.argv[1], progress=lambda done, total: print(f"\r{done} of {total}", end="", file=sys.stderr, flush=True))
    except ModelError as e:
        sys.exit(f"\n{e}")
    except KeyboardInterrupt:
        sys.exit("\nStopped. Nothing was saved.")
    except OSError as e:
        sys.exit(f"\nThe vectors could not be saved: {e}")
    print(f"\n{made}, {made.stat().st_size / 1e6:.0f} MB", file=sys.stderr)
