"""Find a fact by meaning, with a local Ollama embedding model. Used only when finder.py is not sure.

Every example question in the fact bank is turned into a vector once, and again after the examples or the model change:

  ollama pull bge-m3
  python meaning.py bge-m3

This takes a few minutes and writes about 14 MB to local/, which is not part of the repository. After that, a question
needs one request to Ollama on this computer. A question is compared with the examples in both languages, and with
examples that no fact answers.
"""
import hashlib
import json
import re
import sys
from array import array
from operator import mul
from pathlib import Path

from local_model import ModelError, embed

FOLDER = Path(__file__).parent / "local"
CLOSE_ENOUGH, CLEARLY = .6, .04  # chosen for bge-m3 on questions_dev*.json, questions_gpt_1.json and meetings.json; another model needs its own


def examples(bank):
    """(question, fact id), or None as the id when the question is not about us."""
    return [(q, f["id"]) for f in bank["facts"] for lang in ("en", "zh") for q in f[lang]["ask"]] + [
        (q, None) for lang in ("en", "zh") for q in bank["not_ours"][lang]]


def fingerprint(bank, model):
    return hashlib.sha256(json.dumps([model, examples(bank)], ensure_ascii=False).encode()).hexdigest()[:16]


def file_for(model):
    return FOLDER / f"meaning-{re.sub('[^A-Za-z0-9._-]', '_', model)}.vectors"


def learn(bank, model, path=None, batch=64, progress=lambda done, total: None):
    """The vectors, after one line of JSON that says what they were made from. Written whole or not at all."""
    path, texts, rows = Path(path or file_for(model)), [q for q, _ in examples(bank)], array("f")
    size = None
    for n in range(0, len(texts), batch):
        for v in embed(model, texts[n:n + batch], size):
            size = len(v)
            rows.extend(v)
        progress(min(n + batch, len(texts)), len(texts))
    if sys.byteorder == "big":
        rows.byteswap()
    path.parent.mkdir(parents=True, exist_ok=True)
    half = path.with_suffix(".part")
    half.write_bytes(json.dumps({"made_from": fingerprint(bank, model), "size": size}).encode() + b"\n" + rows.tobytes())
    half.replace(path)
    return path


class Meaning:
    def __init__(self, bank, model, path=None):
        path, again = Path(path or file_for(model)), f"Run: python meaning.py {model}"
        self.model, self.ids = model, [i for _, i in examples(bank)]
        self.card = {f["id"]: f["card"] for f in bank["facts"]}
        try:
            head, _, body = path.read_bytes().partition(b"\n")
            head, rows = json.loads(head), array("f")
            rows.frombytes(body)
            size = head["size"]
            if head["made_from"] != fingerprint(bank, model) or type(size) is not int or size < 1 or len(rows) != size * len(self.ids):
                raise ValueError
        except FileNotFoundError:
            raise ModelError(f"The examples have not been read by {model} yet. {again}") from None
        except (OSError, ValueError, KeyError, TypeError):
            raise ModelError(f"{path.name} does not fit the fact bank any more. {again}") from None
        if sys.byteorder == "big":
            rows.byteswap()
        self.size, self.rows = size, [rows[n:n + size] for n in range(0, len(rows), size)]
        probe = embed(model, [examples(bank)[0][0]], size, timeout=120)[0]  # also loads the model before the first question
        if sum(map(mul, probe, self.rows[0])) < .99:
            raise ModelError(f"{model} is not the same model as before. {again}")

    def near(self, question):
        """The closest example of each fact, and of None: {fact id: similarity}."""
        v, best = embed(self.model, [question], self.size, timeout=10)[0], {}
        for i, row in zip(self.ids, self.rows):
            s = sum(map(mul, v, row))
            if s > best.get(i, -2):
                best[i] = s
        return best

    def __call__(self, question, expected=None):
        """A fact id, else None. One topic must be close enough, no farther than the examples that are not about us, and
        clearly closer than every other topic, or else be the topic that the words point to as well."""
        return self.choose(self.near(question), expected)

    def choose(self, near, expected=None):
        near = dict(near)
        ours_not = near.pop(None, -1)
        if not near:
            return None
        fact = max(near, key=near.get)
        others = [s for i, s in near.items() if self.card[i] != self.card[fact]]
        clear = self.card[fact] == expected or not others or round(near[fact] - max(others), 3) >= CLEARLY
        return fact if near[fact] >= CLOSE_ENOUGH and clear and near[fact] >= ours_not else None


if __name__ == "__main__":
    from facts import load
    if len(sys.argv) != 2 or sys.argv[1].startswith("-"):
        sys.exit("Usage: python meaning.py bge-m3")
    try:
        made = learn(load(), sys.argv[1], progress=lambda done, total: print(f"\r{done} of {total}", end="", file=sys.stderr, flush=True))
    except ModelError as e:
        sys.exit(f"\n{e}")
    print(f"\n{made}, {made.stat().st_size // 1_000_000} MB", file=sys.stderr)
