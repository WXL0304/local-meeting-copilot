"""Measure the copilot on the synthetic question set.

  python evaluate.py                       retrieval, silence and refusals; no model needed
  python evaluate.py --model qwen2.5:7b    also measure a local Ollama model: right card, refusals, time and removed sentences
"""
import json
import statistics
import sys
import time
from pathlib import Path

from copilot import Retriever, choose_card, suggest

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
    if "--model" in sys.argv:
        name = sys.argv[sys.argv.index("--model") + 1]
        print(json.dumps({"search": by_meaning(name), "answers": run_model(name)}, indent=2))
    for k, v in run().items():
        if k != "misses":
            print(f"{k}: {v}")
        else:
            for m in v:
                print("miss:", *m)
