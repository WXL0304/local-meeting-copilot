"""Show how the two limits of search by meaning trade right answers against wrong ones, on the questions for adjusting.

  python fit.py bge-m3

Run this after a change of the model or of many examples, then set LEAD and WORDS in meaning.py. It takes about five
minutes. The limits for short questions, POINTED, SAME, SHORT_LEAD, TOGETHER and ELSEWHERE, were chosen on the follow-ups of
questions_dev4, _check to _check_4 and _gpt_4 to _gpt_9, STRANGE also on the older meetings, and OF_LOST in dialogue.py on
76 messages with two questions. Never use the held-out, sealed or final question sets here.
"""
import json
import sys
from pathlib import Path

import meaning
from facts import load
from finder import Finder
from local_model import ModelError

SETS = ("dev", "dev2", "dev3", "gpt_1", "gpt_2", "gpt_3", "gpt_4", "gpt_5", "gpt_6", "gpt_7", "gpt_8", "gpt_9", "check", "check_2", "check_3", "check_4")


def main(model):
    bank = load()
    finder, search, rows = Finder(bank), meaning.Meaning(bank, model, note=lambda text: print(text, file=sys.stderr)), []
    for name in SETS:
        tests = json.loads((Path(__file__).parent / "examples" / f"questions_{name}.json").read_text(encoding="utf-8"))
        for q, cards in [(x["q"], [x["card"], *x.get("or", [])]) for x in tests["answerable"]] + [(q, []) for q in tests["unanswerable"]]:
            search.start()
            rows.append((cards, search.near(q), *finder.cards(finder(q))[0]))
    ours = sum(bool(cards) for cards, *_ in rows)
    print(f"{ours} questions with an answer, {len(rows) - ours} without\nWORDS  LEAD  right  wrong  without an answer, not answered")
    for meaning.WORDS in (0, .03, .05, .07):
        for meaning.LEAD in (.02, .05, .08, .1, .12, .15, .2):
            said = [(cards, search.card.get(search.choose(near, card, p))) for cards, near, card, p in rows]
            print(f"{meaning.WORDS:5}  {meaning.LEAD:4}  {sum(c in cards for cards, c in said if c):5}  "
                  f"{sum(bool(cards) and c not in cards for cards, c in said if c):5}  {sum(not cards and c is None for cards, c in said):5}")


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].strip() or sys.argv[1].startswith("-"):
        sys.exit("Usage: python fit.py bge-m3")
    try:
        main(sys.argv[1])
    except ModelError as e:
        sys.exit(str(e))
