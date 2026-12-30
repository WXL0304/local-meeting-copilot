"""Measure the copilot on the synthetic question set.

  python evaluate.py                       retrieval, silence and refusals; no model needed
  python evaluate.py --model qwen2.5:7b    also measure a local Ollama model: right card, refusals, time and removed sentences
  python evaluate.py --set dev             one of the larger sets, with or without --model: dev is for adjusting the program,
  python evaluate.py --set heldout         heldout is for the final measurement only
  python evaluate.py --set dev --embed bge-m3    compare three ways to rank the cards: by words, by embeddings, and both together
"""
import argparse
import json
import math
import statistics
import sys
import time
import urllib.error
from pathlib import Path

from copilot import Retriever, choose_card, embed, is_question, suggest

HERE = Path(__file__).parent / "examples"


def run():
    data = json.loads((HERE / "cards.json").read_text(encoding="utf-8"))
    tests = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    r, first, third, misses, start = Retriever(data["cards"]), 0, 0, [], time.perf_counter()
    for q in tests["answerable"]:
        ids = [c["id"] for _, c in r.search(q["q"])]
        first += ids[:1] == [q["card"]]
        third += q["card"] in ids
        if ids[:1] != [q["card"]]:
            misses.append((q["q"], q["card"], ids))
    ms = (time.perf_counter() - start) * 1000 / len(tests["answerable"])
    n = len(tests["answerable"])
    quiet = sum(suggest(s, data)["action"] == "silent" for s in tests["statements"])
    refused = sum(suggest(s, data)["action"] == "fallback" for s in tests["unanswerable"])
    return {"questions": n, "top1": first, "top3": third, "statements": len(tests["statements"]), "stayed_silent": quiet,
            "unanswerable": len(tests["unanswerable"]), "refused": refused, "ms_per_question": round(ms, 2), "misses": misses}


def by_meaning(model):
    """The right card, chosen by a local model, on the written questions and on questions made by a model."""
    cards = json.loads((HERE / "cards.json").read_text(encoding="utf-8"))["cards"]
    tests = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    r, out = Retriever(cards), {}
    pick = lambda q: (choose_card(model, q, cards, r.search(q)) or {}).get("id")  # noqa: E731
    for name, qs in (("written", tests["answerable"]), ("generated", json.loads((HERE / "questions_unseen.json").read_text(encoding="utf-8")))):
        wrong = [(q["q"], q["card"], got) for q in qs if (got := pick(q["q"])) != q["card"]]
        words = sum([c["id"] for _, c in r.search(q["q"])][:1] == [q["card"]] for q in qs)
        out[name] = {"questions": len(qs), "by_meaning": len(qs) - len(wrong), "by_words": words, "misses": wrong}
    out["refused"] = sum(pick(q) is None for q in tests["unanswerable"])
    return out


def by_set(name, model=None):
    """Right card, declined questions and the question gate, on examples/questions_<name>.json."""
    cards = json.loads((HERE / "cards.json").read_text(encoding="utf-8"))["cards"]
    tests = json.loads((HERE / f"questions_{name}.json").read_text(encoding="utf-8"))
    r = Retriever(cards)

    def pick(q):
        hits = r.search(q)
        best = choose_card(model, q, cards, hits) if model else (hits[0][1] if hits and hits[0][0] >= 2 else None)
        return (best or {}).get("id")

    wrong = [(q["q"], q["card"], got) for q in tests["answerable"] if (got := pick(q["q"])) != q["card"]]
    wrongly_answered = [(q, got) for q in tests["unanswerable"] if (got := pick(q))]
    asked = [q["q"] for q in tests["answerable"]] + tests["unanswerable"]
    return {"set": name, "search": model or "words only",
            "right_card": f"{len(tests['answerable']) - len(wrong)} of {len(tests['answerable'])}",
            "gave_no_card": f"{sum(got is None for _, _, got in wrong)} of {len(tests['answerable'])}",
            "declined": f"{len(tests['unanswerable']) - len(wrongly_answered)} of {len(tests['unanswerable'])}",
            "heard_as_question": f"{sum(map(is_question, asked))} of {len(asked)}",
            "heard_as_question_without_the_mark": f"{sum(is_question(q.rstrip('?')) for q in asked)} of {len(asked)}",
            "silent_on_statements": f"{sum(not is_question(s) for s in tests['statements'])} of {len(tests['statements'])}",
            "misses": wrong, "wrongly_answered": wrongly_answered}


def fuse(rankings, k=60):
    """Reciprocal rank fusion: a card scores 1 / (k + place) in each ranking, and the sums decide."""
    score = {}
    for ranking in rankings:
        for place, card in enumerate(ranking, 1):
            score[card] = score.get(card, 0) + 1 / (k + place)
    return sorted(score, key=lambda card: (-score[card], card))


def by_embedding(name, model):
    """Right card first, and right card in the first three, for each way to rank.

    Refusals are not measured. No query prefix is added, so a model that expects one scores lower than it could.
    """
    cards = json.loads((HERE / "cards.json").read_text(encoding="utf-8"))["cards"]
    asked = json.loads((HERE / f"questions_{name}.json").read_text(encoding="utf-8"))["answerable"]
    unit = lambda v: [x / (math.hypot(*v) or 1) for x in v]  # noqa: E731
    facts = [unit(v) for v in embed(model, [f"{', '.join(c['ask'])}. {c['answer']}" for c in cards])]
    r, places = Retriever(cards), {"words": [], "embeddings": [], "both": []}
    start = time.perf_counter()
    vectors = embed(model, [q["q"] for q in asked])
    ms = (time.perf_counter() - start) * 1000 / len(asked)
    for q, v in zip(asked, map(unit, vectors), strict=True):
        near = {c["id"]: sum(a * b for a, b in zip(v, f, strict=True)) for c, f in zip(cards, facts, strict=True)}
        words = [c["id"] for _, c in r.search(q["q"], len(cards))]
        meaning = sorted(near, key=lambda card: (-near[card], card))
        for way, ranking in (("words", words), ("embeddings", meaning), ("both", fuse([words, meaning]))):
            places[way].append(ranking.index(q["card"]) + 1 if q["card"] in ranking else None)
    return {"set": name, "embedding_model": model, "questions": len(asked), "embedding_ms_per_question_in_one_batch": round(ms, 1),
            **{way: {"first": p.count(1), "in_first_three": sum(x is not None and x <= 3 for x in p)} for way, p in places.items()}}


def run_model(model):
    data = json.loads((HERE / "cards.json").read_text(encoding="utf-8"))
    tests = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))["answerable"]
    suggest(tests[0]["q"], data, model)  # load the model before timing
    seconds, removed, answered = [], [], 0
    for q in tests:
        start = time.perf_counter()
        r = suggest(q["q"], data, model)
        if r["cards"]:
            seconds.append(time.perf_counter() - start)
            removed += r["removed"]
            answered += r["action"] == "answer"
    return {"model": model, "model_calls": len(seconds), "answered": answered, "median_seconds": round(statistics.median(seconds), 2),
            "slowest_seconds": round(max(seconds), 2), "sentences_removed_by_guard": removed}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for flag in ("--model", "--set", "--embed"):
        ap.add_argument(flag)
    given = vars(ap.parse_args())
    option = lambda flag: given[flag[2:]]  # noqa: E731
    name = option("--model")
    if option("--embed"):
        if name:
            sys.exit("Use --embed or --model, not both.")
        try:
            print(json.dumps(by_embedding(option("--set") or "dev", option("--embed")), indent=2))
        except urllib.error.HTTPError as e:
            sys.exit(f"Ollama refused the request ({e}): {e.read().decode(errors='replace')[:300]}")
        except (urllib.error.URLError, TimeoutError) as e:
            sys.exit(f"Ollama did not answer ({getattr(e, 'reason', e)}). Is it running?")
        sys.exit()
    if option("--set"):
        print(json.dumps(by_set(option("--set"), name), indent=2))
        sys.exit()
    if name:
        print(json.dumps({"search": by_meaning(name), "answers": run_model(name)}, indent=2))
    for k, v in run().items():
        if k != "misses":
            print(f"{k}: {v}")
        else:
            for m in v:
                print("miss:", *m)
