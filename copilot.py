"""Suggest an approved answer during a meeting, and refuse to say what the cards do not support.

  python copilot.py "How much is the pilot?"     answer from approved facts, in English or Chinese; no language model
  python copilot.py                              a whole conversation: follow-ups, two questions at once, questions back
  python copilot.py --embed bge-m3                                 also search by meaning, and decline more questions without an answer
  python copilot.py "How much is the pilot?" --model qwen2.5:7b    a local Ollama model helps to find the fact, never to word it
  python copilot.py "How much is the pilot?" --v1                  version 1, kept for comparison

Standard library only. The only network address used is the local Ollama server.
"""
import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

from local_model import ModelError, ollama

CARDS = Path(__file__).parent / "examples" / "cards.json"
STOP = set("a an and are as at be by can could do does for from have how i if in is it me my of on or our please "
           "so tell that the their them there they this to us was we what when which who will with would you your".split())
AUX = r"(?:do|does|did|is|are|was|were|can|could|will|would|should|have|has)"
SUBJECT = r"(?:you|we|i|it|they|he|she|there|the|your|our|my|that|this|these|those|any|anyone|people|guests|a|an)"
ASKED = re.compile(  # questions that arrive without a question mark, as speech recognition often writes them
    rf"^(?:so |and |but |well |okay |then )*(?:{AUX} {SUBJECT}\b(?!,)"
    rf"|(?:who|what|when|where|why|how|which)(?:'s)? (?!(?:we|i|you|they|it|he|she|a|an)\b)(?:\w+ ){{0,3}}?{AUX} {SUBJECT}\b"
    r"|(?:what|how) (?:about|if)\b|what happens\b|what's (?:the|your|our)\b|how (?:much|many|long|soon|big)\b)"
    r"|\b(?:tell me|(?:talk|walk) (?:me|us) through|wondering|curious|let me know)\b"
    r"|\bi(?:'d| would) (?:like|love|need|want) to (?:know|understand|hear|see)\b|\bi need (?:a|an|to know)\b")


def tokens(text):
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w not in STOP:
            out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def is_question(text):
    """Gate: the copilot stays silent unless someone asked something."""
    text = text.strip().lower()
    return text.endswith("?") or bool(ASKED.search(text))


class Retriever:
    """BM25 over short answer cards. Words in a card's "ask" list count three times."""

    def __init__(self, cards, k1=1.5, b=.75):
        self.cards, self.k1, self.b = cards, k1, b
        self.docs = [Counter(tokens(c["answer"]) + 3 * tokens(" ".join(c["ask"]))) for c in cards]
        self.avg = sum(sum(d.values()) for d in self.docs) / len(self.docs)
        seen = Counter(w for d in self.docs for w in d)
        self.idf = {w: math.log(1 + (len(cards) - n + .5) / (n + .5)) for w, n in seen.items()}

    def search(self, question, top=3):
        q, scored = tokens(question), []
        for card, d in zip(self.cards, self.docs):
            size = self.k1 * (1 - self.b + self.b * sum(d.values()) / self.avg)
            s = sum(self.idf[w] * d[w] * (self.k1 + 1) / (d[w] + size) for w in q if w in d)
            scored.append((s, card))
        scored.sort(key=lambda x: (-x[0], x[1]["id"]))
        return [(round(s, 2), c) for s, c in scored[:top] if s > 0]


def read_cards(path):
    """The file of cards, or a ValueError that names what is wrong with it."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    text = lambda x: isinstance(x, str) and bool(x.strip())  # noqa: E731
    if not isinstance(data, dict) or not text(data.get("fallback")):
        raise ValueError('"fallback" must be a sentence')
    banned = data.setdefault("banned", [])
    if not isinstance(banned, list) or not all(map(text, banned)):
        raise ValueError('"banned" must be a list of phrases')
    if not isinstance(data.get("cards"), list) or not data["cards"]:
        raise ValueError('"cards" must be a list with at least one card')
    seen = {"none"}  # the word a model uses for "no card"
    for n, card in enumerate(data["cards"], 1):
        if not isinstance(card, dict) or not isinstance(card.get("id"), str) or not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", card["id"]):
            raise ValueError(f'card {n}: "id" must be small letters, digits and single hyphens')
        if card["id"] in seen:
            raise ValueError(f'card {n}: the id "{card["id"]}" is already used')
        seen.add(card["id"])
        if not isinstance(card.get("ask"), list) or not card["ask"] or not all(map(text, card["ask"])):
            raise ValueError(f'card {n} ({card["id"]}): "ask" must be a list of words or phrases')
        if not text(card.get("answer")) or not re.search(r"\w", card["answer"]):
            raise ValueError(f'card {n} ({card["id"]}): "answer" must be a sentence')
        if found := [b for b in banned if b.lower() in card["answer"].lower()]:
            raise ValueError(f'card {n} ({card["id"]}): the answer has the banned phrase "{found[0]}"')
    return data


def choose_card(model, question, cards, seconds=120):
    """A local language model names the card. Anything but the label of exactly one card means that no card fits."""
    facts = "\n".join(f"[{c['id']}] ({', '.join(c['ask'])}) {c['answer']}" for c in cards)
    said = ollama(model, f"Facts:\n{facts}\n\nQuestion on a call: \"{question}\"\n\nWhich fact answers the question? "
                         "Reply with the label in brackets only. Reply [none] if no fact is about that topic.", seconds=seconds, num_predict=12)
    label = re.fullmatch(r"\W*\[([a-z0-9-]+)\]\W*", said.lower())  # "**[price]**." names one card, "[none] not [price]" does not
    return next((c for c in cards if label and c["id"] == label[1]), None)


def suggest(question, data, model=None, min_score=2.0):
    """Version 1: the text of one approved card, word for word. A model only names the card."""
    if not is_question(question):
        return {"action": "silent", "text": "", "cards": [], "removed": []}
    if model:
        best = choose_card(model, question, data["cards"])
        cards = [best] if best else []
    else:
        hits = Retriever(data["cards"]).search(question)
        cards = [c for _, c in hits] if hits and hits[0][0] >= min_score else []
    if not cards:
        return {"action": "fallback", "text": data["fallback"], "cards": [], "removed": []}
    return {"action": "answer", "text": cards[0]["answer"], "cards": [c["id"] for c in cards], "removed": []}  # nothing is removed any more; kept for programs that read it


def show(reply):
    return json.dumps(reply, indent=2, ensure_ascii=False)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question", nargs="?")
    way = ap.add_mutually_exclusive_group()
    way.add_argument("--embed", metavar="MODEL", help="a local Ollama embedding model, asked for each new question; run meaning.py first")
    way.add_argument("--model", help="a local Ollama language model, asked to name the card only when the finder is not sure")
    ap.add_argument("--v1", action="store_true", help="version 1: fixed card answers")
    ap.add_argument("--cards", help="your own cards, version 1 only")
    a = ap.parse_args()
    old = a.v1 or a.cards is not None
    if any(name is not None and not name.strip() for name in (a.embed, a.model)):
        ap.error("the name of the model is empty")
    if a.cards == "":
        ap.error("the name of the file of cards is empty")
    if old and not a.question:
        ap.error("version 1 needs a question")
    if old and a.embed:
        ap.error("--embed is for version 2")
    try:
        data = read_cards(a.cards or CARDS)
    except (OSError, ValueError, RecursionError) as e:
        sys.exit(f"{a.cards or CARDS} is not a usable file of cards: {e}. See examples/cards.json.")
    note = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    if old:
        try:
            print(show(suggest(a.question, data, a.model)))
        except ModelError as e:
            sys.exit(f"{e} Run without --model to search by words.")
        return
    from dialogue import Dialogue
    talk = Dialogue(model=a.model, cards=data["cards"], note=note)
    if a.embed:
        talk.by_meaning = True
        from meaning import Meaning
        try:
            talk.meaning = Meaning(talk.bank, a.embed, note=note)
        except ModelError as e:
            note(f"{e} Searching by words only.")
        if talk.meaning and not a.question:  # a single question loads the model only if it needs it
            talk.ask_model(talk.meaning.wake)
    if a.question:
        print(show(talk.reply(a.question)))
        return
    print("Type what the other side says. An empty line ends the conversation.")
    try:
        while line := input("> ").strip():
            print(talk.reply(line)["text"] or "(silent)")
    except EOFError:
        pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped.")
