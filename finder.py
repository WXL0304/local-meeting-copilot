"""Find the fact that answers a question, without a language model.

A small table of word weights is learned in advance from the example questions in the fact bank. It gives each fact
a probability, and one more to "not about us". Learn it again after changing the example questions or concepts:

  python finder.py

Standard library only. Learning takes a minute or two; finding an answer takes about a millisecond.
"""
import hashlib
import json
import math
import random
import re
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).parent / "examples"
CONCEPTS = HERE / "concepts.json"
LEARNED = HERE / "learned.json"
SKIP = set("a an the and so um well ok okay just please".split())


def stem(w):
    return re.sub(r"(ing|ed|es|s|e)$", "", w) if len(w) > 4 else w


class Features:
    """Words, word pairs, pieces of words, Chinese characters, and the concepts a question touches."""

    def __init__(self, concepts):
        self.words, self.chinese = defaultdict(set), []
        for name, members in concepts.items():
            for w in members:
                if w.isascii():
                    self.words[stem(w)].add(name)
                else:
                    self.chinese.append((w, name))

    def __call__(self, text):
        t = text.lower().replace("\u2019", "'")
        for short, full in ((r"'s\b", " is"), (r"'re\b", " are"), (r"n't\b", " not"), (r"'(?:ll|d|ve|m)\b", "")):
            t = re.sub(short, full, t)
        out = Counter()
        words = [w for w in re.findall(r"[a-z0-9]+", t) if w not in SKIP]
        stems = [stem(w) for w in words]
        for w in stems:
            out["w:" + w] += 1
        for a, b in zip(stems, stems[1:]):
            out[f"b:{a}_{b}"] += .7
        for w in words:
            if len(w) > 3:
                for i in range(len(w) - 1):
                    out["c:" + f"<{w}>"[i:i + 4]] += .35
        for run in re.findall("[\u4e00-\u9fff]+", t):
            for size, weight in ((1, .6), (2, 1), (3, .5)):
                for i in range(len(run) - size + 1):
                    out[f"z:{run[i:i + size]}"] += weight
        about = {c for w in stems for c in self.words.get(w, ())} | {c for w, c in self.chinese if w in t}
        for c in about:
            out["k:" + c] = 1.2
        return out


def fingerprint(bank, concepts):
    """Changes when the table has to be learned again."""
    used = [[f["id"], [f[lang][k] for lang in ("en", "zh") for k in ("ask", "key", "say")]] for f in bank["facts"]] + [bank["not_ours"], concepts]
    return hashlib.sha256(json.dumps(used, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def learn(bank, concepts, rounds=14, seed=1):
    """Logistic regression, one example at a time, in plain Python. The same input always gives the same table."""
    from facts import forms
    features, ids = Features(concepts), [f["id"] for f in bank["facts"]]
    examples = [(q, i, 1.) for i, f in enumerate(bank["facts"]) for lang in ("en", "zh") for q in f[lang]["ask"] + forms(f, lang)[:1]]
    examples += [(q, len(ids), .42) for lang in ("en", "zh") for q in bank["not_ours"][lang]]
    counted = [features(q) for q, _, _ in examples]
    seen = Counter(k for c in counted for k in c)
    keep = {k for k, n in seen.items() if n > 1 or k[0] in "wk"}
    idf = {k: math.log((len(examples) + 1) / (seen[k] + .5)) for k in keep}
    rows = []
    for c, (_, y, weight) in zip(counted, examples, strict=True):
        v = {k: n * idf[k] for k, n in c.items() if k in keep}
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        rows.append(([(k, x / size) for k, x in v.items()], y, weight))
    classes, w, rng = len(ids) + 1, {}, random.Random(seed)
    for k in sorted(keep):
        w[k] = [0.] * classes
    for r in range(rounds):
        rng.shuffle(rows)
        rate = 6 / (1 + r / 3)
        for v, y, weight in rows:
            total = [0.] * classes
            for k, x in v:
                total = [t + x * a for t, a in zip(total, w[k])]
            top = max(total)
            p = [math.exp(t - top) for t in total]
            s = sum(p)
            step = [-rate * weight * a / s for a in p]
            step[y] += rate * weight
            for k, x in v:
                w[k] = [a + x * g for a, g in zip(w[k], step)]
    table = {k: [round(idf[k], 2), *(round(a * 20) for a in w[k])] for k in sorted(keep)}
    return {"note": "Made by finder.py from facts.json and concepts.json. Do not edit.", "made_from": fingerprint(bank, concepts),
            "facts": ids, "weights": table}


class Finder:
    def __init__(self, bank, path=LEARNED):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        concepts = json.loads(CONCEPTS.read_text(encoding="utf-8"))
        if data["made_from"] != fingerprint(bank, concepts):
            raise ValueError("The fact bank or the concepts changed. Run: python finder.py")
        self.features, self.weights, self.ids = Features(concepts), data["weights"], data["facts"]
        self.card = {f["id"]: f["card"] for f in bank["facts"]}

    def __call__(self, question):
        """A probability for each fact id, and for None: a question that no fact answers."""
        v = {k: n * self.weights[k][0] for k, n in self.features(question).items() if k in self.weights}
        size = math.sqrt(sum(x * x for x in v.values()))
        if not size:
            return {None: 1.}
        total = [0.] * (len(self.ids) + 1)
        for k, x in v.items():
            x /= size * 20
            total = [t + x * a for t, a in zip(total, self.weights[k][1:])]
        top = max(total)
        p = [math.exp(t - top) for t in total]
        s = sum(p)
        return {i: a / s for i, a in zip([*self.ids, None], p)}

    def cards(self, found):
        """The same probabilities, added up for each card, highest first."""
        out = Counter()
        for i, p in found.items():
            out[self.card.get(i)] += p
        return out.most_common()


if __name__ == "__main__":
    from facts import load
    bank_, concepts_ = load(), json.loads(CONCEPTS.read_text(encoding="utf-8"))
    table_ = learn(bank_, concepts_)
    head = {k: v for k, v in table_.items() if k != "weights"}
    lines = ",\n".join(json.dumps(k, ensure_ascii=False) + ":" + json.dumps(v, separators=(",", ":")) for k, v in table_["weights"].items())
    LEARNED.write_text(json.dumps(head, ensure_ascii=False)[:-1] + ', "weights": {\n' + lines + "\n}}\n", encoding="utf-8")
    print(f"{len(table_['weights'])} features, {LEARNED.stat().st_size // 1024} KB")
