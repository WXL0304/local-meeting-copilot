"""Measure the copilot on the synthetic question set.

  python evaluate.py                       retrieval, silence and refusals; no model needed
  python evaluate.py --model qwen2.5:7b    also measure a local Ollama model: right card, refusals and time
  python evaluate.py --set dev             one of the larger sets, with or without --model: dev is for adjusting the program,
  python evaluate.py --set heldout         heldout is for the final measurement only
  python evaluate.py --meetings            six simulated meetings, version 1 and version 2; add --transcript to read them
  python evaluate.py --meetings --more     three more meetings, where the exact fact counts
  python evaluate.py --v2 --set sealed_v2  version 2, on one set. Sealed sets print totals only, so that nobody tunes on them
  python evaluate.py --v2 --set gpt_5 --embed bge-m3    the same, with search by meaning; --save FILE keeps every answer
"""
import argparse
import json
import os
import platform
import re
import statistics
import sys
import time
from pathlib import Path

from copilot import Retriever, choose_card, is_question, suggest
from local_model import ModelError, request, until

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
    pick = lambda q: (choose_card(model, q, cards) or {}).get("id")  # noqa: E731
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
        best = choose_card(model, q, cards) if model else (hits[0][1] if hits and hits[0][0] >= 2 else None)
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


def stop(why):
    """A measurement must not go on without its model."""
    sys.exit(re.sub(r" Searching by words only [a-z ]+\.$", "", why))


def ready(bank, embed):
    """Search by meaning with its model loaded, so that loading does not count as answering."""
    from meaning import Meaning
    try:
        meaning = Meaning(bank, embed)
        meaning.wake()
    except ModelError as e:
        stop(str(e))
    return meaning


def version_2(name, model=None, embed=None, save=None):
    """Totals for version 2. Every outcome is counted by itself; save writes each answer to a file."""
    from dialogue import Dialogue
    from facts import load
    if save:
        try:
            Path(save).open("a").close()
        except OSError as e:  # before the work, not after it
            sys.exit(f"The answers cannot be saved: {e}")
    tests = json.loads((HERE / f"questions_{name}.json").read_text(encoding="utf-8"))
    bank, cards = load(), json.loads((HERE / "cards.json").read_text(encoding="utf-8"))["cards"]
    answers, d = [], Dialogue(bank, model, cards, note=stop)
    asked = []
    if embed:
        meaning = d.meaning = ready(bank, embed)
        near = meaning.near
        meaning.near = lambda q: (asked.append(q), near(q))[1]

    def ask(kind, wanted, *turns):
        d.start_over()
        for q in turns[:-1]:
            d.reply(q)
        asked.clear()
        start = time.perf_counter()
        r = d.reply(turns[-1])
        answers.append({"kind": kind, "turns": turns, "wanted": wanted, "action": r["action"], "cards": r["cards"], "facts": r["facts"], "text": r["text"],
                        "model_asked": bool(asked), "milliseconds": round((time.perf_counter() - start) * 1000, 1)})
        return answers[-1]

    def count(kind, ok, need="cards"):
        """Of the questions of this kind; with need="facts" only of those that name the right fact."""
        those = [a for a in answers if a["kind"] == kind and (need != "facts" or "facts" in a["wanted"])]
        return f"{sum(map(ok, those))} of {len(those)}"

    def about(kind, action):
        return count(kind, lambda a: a["action"] == action)

    for q in tests["answerable"]:
        ask("answerable", {"cards": [q["card"], *q.get("or", [])], **({"facts": q["facts"]} if "facts" in q else {})}, q["q"])
    for q in tests.get("two_questions", []):
        ask("two_questions", {"cards": q["cards"]}, q["q"])
    for q in tests.get("one_of_two", []):
        ask("one_of_two", {"cards": [q["card"]]}, q["q"])
    for q in tests.get("messages", []):  # two or three questions: facts has the right ones for each that has an answer, open is true when another has none
        ask("messages", {"each": q["facts"], "open": q["open"]}, q["q"])
    for q in tests.get("follow_ups", []):
        ask("follow_ups", {"cards": [q["card"], *q.get("or", [])], **({"facts": q["facts"]} if "facts" in q else {})}, q["before"], q["q"])
    for q in tests.get("follow_ups_unanswerable", []):
        ask("follow_ups_unanswerable", "no answer", q["before"], q["q"])
    for kind, wanted in (("unclear", "a question back"), ("unanswerable", "no answer"), ("statements", "silence")):
        for q in tests.get(kind, []):
            ask(kind, wanted, q)

    topic = lambda a: a["action"] == "answer" and a["cards"][0] in a["wanted"]["cards"]  # noqa: E731
    card, rest = {f["id"]: f["card"] for f in bank["facts"]}, tuple(f["rest"] for f in bank["frames"].values())
    every = lambda a: all(not set(a["facts"]).isdisjoint(ids) for ids in a["wanted"]["each"])  # noqa: E731
    out = {"set": name, "version": 2, "finding": f"words and meaning ({embed})" if embed else model or "no language model",
           "right_topic": count("answerable", topic)}
    if any("facts" in q for q in tests["answerable"]):
        out["right_fact_said"] = count("answerable", lambda a: a["action"] == "answer" and not set(a["facts"]).isdisjoint(a["wanted"]["facts"]), "facts")
        out["right_fact_said_first"] = count("answerable", lambda a: a["action"] == "answer" and a["facts"][0] in a["wanted"]["facts"], "facts")
    out |= {"wrong_topic": count("answerable", lambda a: a["action"] == "answer" and not topic(a)),
            "answerable_but_declined": about("answerable", "fallback"), "answerable_but_asked_back": about("answerable", "clarify"),
            "answerable_but_silent": about("answerable", "silent"),
            "no_answer_and_declined": about("unanswerable", "fallback"), "no_answer_but_asked_back": about("unanswerable", "clarify"),
            "no_answer_and_silent": about("unanswerable", "silent"), "no_answer_but_answered": about("unanswerable", "answer"),
            "two_questions_both_answered": count("two_questions", lambda a: a["action"] == "answer" and set(a["cards"]) == set(a["wanted"]["cards"])),
            **({"one_of_two_right_topic": count("one_of_two", topic),
                "one_of_two_and_the_other_stays_open": count("one_of_two", lambda a: topic(a) and a["text"].endswith(rest))}
               if "one_of_two" in tests else {}),
            **({"messages_every_right_fact_said": count("messages", every),
                "messages_another_topic_said": count("messages", lambda a: not set(a["cards"]) <= {card[i] for ids in a["wanted"]["each"] for i in ids}),
                "messages_something_left_out_without_a_word": count("messages", lambda a: (a["wanted"]["open"] or not every(a)) and a["action"] == "answer" and not a["text"].endswith(rest))}
               if "messages" in tests else {}),
            "follow_ups": count("follow_ups", topic),
            **({"follow_ups_right_fact_said_first": count("follow_ups", lambda a: a["action"] == "answer" and a["facts"][0] in a["wanted"]["facts"], "facts")}
               if any("facts" in q for q in tests.get("follow_ups", [])) else {}),
            "follow_ups_wrong_topic": count("follow_ups", lambda a: a["action"] == "answer" and not topic(a)),
            "follow_ups_no_answer_but_answered": about("follow_ups_unanswerable", "answer"),
            "asked_back_when_unclear": about("unclear", "clarify"),
            "silent_on_statements": about("statements", "silent")}
    for key, those in (("milliseconds", answers), ("milliseconds_when_the_model_was_asked", [a for a in answers if a["model_asked"]])):
        if times := sorted(a["milliseconds"] for a in those):
            out[key] = {"questions": len(times), "half_within": times[len(times) // 2], "95_percent_within": times[int(len(times) * .95)], "longest": times[-1]}
    if save:
        around = {"python": platform.python_version(), "system": platform.platform(), "processors": os.cpu_count()}
        if embed:
            around |= {"model": embed, "digest": meaning.digest, "ollama": request("version", None, until(10)).get("version")}
        Path(save).write_text(json.dumps({"measured_with": around, "result": out, "answers": answers}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    good = {"answerable": topic, "two_questions": lambda a: a["action"] == "answer" and set(a["cards"]) == set(a["wanted"]["cards"]), "one_of_two": topic, "follow_ups": topic, "messages": every,
            "unclear": lambda a: a["action"] == "clarify", "unanswerable": lambda a: a["action"] != "answer", "follow_ups_unanswerable": lambda a: a["action"] != "answer",
            "statements": lambda a: a["action"] == "silent"}
    return out if name.startswith("sealed") else {**out, "misses": [(a["kind"], a["turns"][-1], a["action"], a["cards"]) for a in answers if not good[a["kind"]](a)]}


def meetings(transcript=False, name="meetings", embed=None):
    """The same meetings for both versions, turn by turn, each as one conversation."""
    from dialogue import Dialogue
    from facts import Check, load
    data, bank = json.loads((HERE / "cards.json").read_text(encoding="utf-8")), load()
    script = json.loads((HERE / f"{name}.json").read_text(encoding="utf-8"))["meetings"]
    check, talk, out, lines = Check(bank), Dialogue(bank, note=stop), {}, []
    if embed:
        talk.meaning = ready(bank, embed)
    for version in (1, 2):
        count = {k: 0 for k in ("questions", "right", "only_part", "off_topic", "no_direct_answer", "no_answer_exists", "declined", "asked_back_instead", "silent_instead",
                                "statements", "silent", "unclear_or_repeat", "handled", "unsupported_sentences")}
        for m in script:
            talk.start_over()
            last = []
            for text, right in m["turns"]:
                r = talk.reply(text) if version == 2 else suggest(text, data)
                cards = r["cards"] if version == 2 else r["cards"][:1]
                answered = r["action"] == "answer"
                if version == 2 and answered:
                    count["unsupported_sentences"] += len(check(r["text"])["removed"])
                if right == "silent":
                    kind, good = "statements", r["action"] == "silent"
                    count["silent"] += good
                elif right == "none":
                    kind, good = "no_answer_exists", r["action"] == "fallback"
                    count["declined"] += good
                    count["asked_back_instead"] += r["action"] == "clarify"
                    count["silent_instead"] += r["action"] == "silent"
                elif right in ("unclear", "repeat"):
                    kind, good = "unclear_or_repeat", r["action"] == "clarify" if right == "unclear" else answered and cards == last
                    count["handled"] += good
                else:
                    need = right.split("+")
                    said = {*cards, *r.get("facts", [])}  # "price" is a topic, "price.setup" one fact of it; version 1 has topics only
                    hit = [any(c in said or version == 1 and c.split(".")[0] in said for c in n.split("|")) for n in need]
                    kind, good = "questions", answered and all(hit)
                    count["right" if good else "no_direct_answer" if not answered else "only_part" if any(hit) else "off_topic"] += 1
                count[kind] += 1
                last = cards if answered else last
                lines.append({"version": version, "meeting": m["name"], "said": text, "right": right, "good": good, "action": r["action"], "cards": cards, "text": r["text"]})
        if version == 1:
            del count["unsupported_sentences"]
        out[f"version_{version}"] = count
    return {**out, "transcript": lines} if transcript else out


def run_model(model):
    data = json.loads((HERE / "cards.json").read_text(encoding="utf-8"))
    tests = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))["answerable"]
    suggest(tests[0]["q"], data, model)  # load the model before timing
    seconds, answered = [], 0
    for q in tests:
        start = time.perf_counter()
        r = suggest(q["q"], data, model)
        if r["cards"]:
            seconds.append(time.perf_counter() - start)
            answered += r["action"] == "answer"
    return {"model": model, "model_calls": len(seconds), "answered": answered, "median_seconds": round(statistics.median(seconds), 2),
            "slowest_seconds": round(max(seconds), 2)}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--meetings", action="store_true", help="the simulated meetings, for both versions")
    what.add_argument("--v2", action="store_true", help="version 2 on one set")
    ap.add_argument("--set", metavar="NAME", choices=sorted(p.stem[10:] for p in HERE.glob("questions_*.json") if p.stem != "questions_unseen"), help="one of: %(choices)s")
    ap.add_argument("--more", action="store_true", help="with --meetings: the same as --script meetings_2")
    ap.add_argument("--script", choices=sorted(p.stem for p in HERE.glob("meetings*.json")), help="with --meetings: one of %(choices)s")
    ap.add_argument("--transcript", action="store_true", help="with --meetings: every answer")
    way = ap.add_mutually_exclusive_group()
    way.add_argument("--model", help="a local Ollama language model")
    way.add_argument("--embed", metavar="MODEL", help="a local Ollama embedding model, for version 2")
    ap.add_argument("--save", metavar="FILE", help="with --v2: also write every answer to this file")
    a = ap.parse_args()
    if any(name is not None and not name.strip() for name in (a.model, a.embed)):
        ap.error("the name of the model is empty")
    if a.embed and not (a.v2 or a.meetings):
        ap.error("--embed needs --v2 or --meetings, because version 1 does not use it")
    if a.save and not a.v2:
        ap.error("--save needs --v2")
    if a.meetings and (a.model or a.set):
        ap.error("--meetings does not use --model or --set")
    if (a.more or a.script or a.transcript) and not a.meetings:
        ap.error("--more, --script and --transcript need --meetings")
    if a.more and a.script:
        ap.error("--more and --script are two ways to choose the meetings")
    try:
        if a.meetings:
            print(json.dumps(meetings(a.transcript, a.script or ("meetings_2" if a.more else "meetings"), a.embed), indent=2, ensure_ascii=False))
        elif a.v2:
            print(json.dumps(version_2(a.set or "dev", a.model, a.embed, a.save), indent=2, ensure_ascii=False))
        elif a.set:
            print(json.dumps(by_set(a.set, a.model), indent=2))
        else:
            if a.model:
                print(json.dumps({"search": by_meaning(a.model), "answers": run_model(a.model)}, indent=2))
            for k, v in run().items():
                for line in ([f"{k}: {v}"] if k != "misses" else [" ".join(map(str, ("miss:", *m))) for m in v]):
                    print(line)
    except ModelError as e:
        stop(str(e))


if __name__ == "__main__":
    main()
