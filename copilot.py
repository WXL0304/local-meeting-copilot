"""Suggest an approved answer during a meeting, and refuse to say what the cards do not support.

  python copilot.py "How much is the pilot?"            answer from the cards, no model needed
  python copilot.py "How much is the pilot?" --embed bge-m3        find the card by meaning, with a local Ollama embedding model
  python copilot.py "How much is the pilot?" --model qwen2.5:7b    let a local Ollama language model name the card
  python copilot.py --embed bge-m3                                 no question: read one on each line, until the input ends

The answer is always the text of an approved card, word for word. A model only chooses the card.

Standard library only. The only network address used is the local Ollama server. Ollama models that run in the cloud are refused.
"""
import argparse
import http.client
import json
import math
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434/api"
LOCAL = set()  # models that check_local() has found on this computer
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


class ModelError(Exception):
    """The local model could not be used. The message says why, for the person at the keyboard."""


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

    def answers(self, question, hits):
        """Is the first card good enough to show? Limits chosen on questions_dev.json: a high score, or half of the words found."""
        if not hits or hits[0][0] < 2:
            return False
        asked, found = set(tokens(question)), self.docs[self.cards.index(hits[0][1])]
        return hits[0][0] >= 5 or 2 * sum(w in found for w in asked) >= len(asked)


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
        if not text(card.get("answer")) or not tokens(card["answer"]):
            raise ValueError(f'card {n} ({card["id"]}): "answer" must be a sentence')
        if found := [b for b in banned if b.lower() in card["answer"].lower()]:
            raise ValueError(f'card {n} ({card["id"]}): the answer has the banned phrase "{found[0]}"')
    return data


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None  # a redirect becomes an error, so no request goes on to another address


def post(path, body, timeout=120):
    """One request to Ollama on this computer: no proxy, no redirects. Every failure becomes a ModelError."""
    req = urllib.request.Request(f"{OLLAMA}/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect).open(req, timeout=timeout) as r:
                reply = json.loads(r.read())
        except urllib.error.HTTPError as e:
            with e:
                raise ModelError(f"Ollama refused the request ({e.code}): {e.read().decode(errors='replace')[:300]}") from e
    except (OSError, http.client.HTTPException) as e:
        why = getattr(e, "reason", e)
        if isinstance(why, TimeoutError):
            raise ModelError(f"Ollama did not finish within {timeout} seconds.") from e
        if isinstance(why, ConnectionRefusedError):
            raise ModelError("Ollama is not running on this computer.") from e
        raise ModelError(f"The connection to Ollama broke ({why or type(e).__name__}).") from e
    except (ValueError, RecursionError) as e:
        raise ModelError("Ollama sent a reply that is not JSON.") from e
    if not isinstance(reply, dict):
        raise ModelError("Ollama sent a reply without the expected fields.")
    return reply


def check_local(model):
    """Ollama can also pass a request on to a model in the cloud. Such a model is refused before it gets a card or a question."""
    if (OLLAMA, model) in LOCAL:
        return
    about = post("show", {"model": model}, timeout=10)
    if about.get("remote_host") or about.get("remote_model") or re.search(r"[:-]cloud$", model):
        raise ModelError(f"{model} runs in the cloud, not on this computer, so it is not used.")
    if not isinstance(about.get("details"), dict) or not about["details"]:
        raise ModelError(f"Ollama did not say where {model} runs, so it is not used.")
    LOCAL.add((OLLAMA, model))


def ollama(model, prompt, timeout=30, **options):
    check_local(model)
    body = {"model": model, "stream": False, "keep_alive": "1h", "options": {"temperature": 0, **options}, "prompt": prompt}
    text = post("generate", body, timeout).get("response")
    if not isinstance(text, str):
        raise ModelError("Ollama sent a reply without a text.")
    return text


def embed(model, texts, size=None, timeout=120):
    """One vector of length 1 for each text, from a local Ollama embedding model. Unusable vectors are an error, not a result."""
    check_local(model)
    vectors = post("embed", {"model": model, "input": texts, "keep_alive": "1h"}, timeout).get("embeddings")
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise ModelError(f"{model} did not return one vector for each text.")
    out = []
    for v in vectors:
        if not isinstance(v, list) or not v or len(v) != (size := size or len(v)):
            raise ModelError(f"{model} returned vectors of different or zero size.")
        try:
            length = math.hypot(*v) if all(type(x) in (int, float) for x in v) else 0
        except OverflowError:  # a whole number too large for a float
            length = 0
        if not 1e-100 < length < math.inf:  # false for nan too; smaller numbers lose their digits
            raise ModelError(f"{model} returned a vector that is not usable numbers.")
        out.append([x / length for x in v])
    return out


class ByMeaning:
    """Ranks the cards by cosine similarity to the question. Same use as Retriever; the cards are read once."""

    def __init__(self, cards, model):
        self.cards, self.model = cards, model
        self.facts = embed(model, [f"{', '.join(c['ask'])}. {c['answer']}" for c in cards])

    def search(self, question, top=3):
        v = embed(self.model, [question], len(self.facts[0]), timeout=10)[0]  # in a meeting, words now are better than meaning later
        scored = [(sum(a * b for a, b in zip(v, f)), c) for f, c in zip(self.facts, self.cards)]
        scored.sort(key=lambda x: (-x[0], x[1]["id"]))
        return [(round(s, 3), c) for s, c in scored[:top]]

    def answers(self, question, hits):
        """Close enough, and clearly closer than the next card. Limits chosen on questions_dev.json and questions_dev2.json
        with bge-m3; another model needs its own."""
        return hits[0][0] >= .5 and (len(hits) < 2 or round(hits[0][0] - hits[1][0], 3) >= .03)


def choose_card(model, question, cards, timeout=30):
    """A local language model names the card. Anything but the label of exactly one card means that no card fits."""
    facts = "\n".join(f"[{c['id']}] ({', '.join(c['ask'])}) {c['answer']}" for c in cards)
    said = ollama(model, f"Facts:\n{facts}\n\nQuestion on a call: \"{question}\"\n\nWhich fact answers the question? "
                         "Reply with the label in brackets only. Reply [none] if no fact is about that topic.", timeout=timeout, num_predict=12)
    label = re.fullmatch(r"\[([a-z0-9-]+)\]", said.strip().lower())
    return next((c for c in cards if label and c["id"] == label[1]), None)


def prepare(model, cards):
    """Before the first question, because loading the model can take minutes."""
    choose_card(model, "Are you there?", cards, timeout=300)


def suggest(question, data, model=None, search=None):
    """search ranks the cards: a Retriever (the default) or a ByMeaning. With a model, the model names the card instead."""
    if not is_question(question):
        return {"action": "silent", "text": "", "cards": []}
    if model:
        best = choose_card(model, question, data["cards"])
        cards = [best] if best else []
    else:
        search = search or Retriever(data["cards"])
        hits = search.search(question)
        cards = [c for _, c in hits] if search.answers(question, hits) else []
    if not cards:
        return {"action": "fallback", "text": data["fallback"], "cards": []}
    return {"action": "answer", "text": cards[0]["answer"], "cards": [c["id"] for c in cards]}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question", nargs="?")
    ap.add_argument("--cards", default=CARDS)
    way = ap.add_mutually_exclusive_group()
    way.add_argument("--embed", metavar="MODEL")
    way.add_argument("--model")
    a = ap.parse_args()
    if "" in (a.embed, a.model):
        ap.error("the name of the model is empty")
    try:
        data = read_cards(a.cards)
    except (OSError, ValueError, RecursionError) as e:
        sys.exit(f"{a.cards} is not a usable file of cards: {e}. See examples/cards.json.")
    note = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    words, state = Retriever(data["cards"]), {"ready": False, "meaning": None, "again_at": 0, "thread": None}

    def get_ready():
        """Can take minutes, so after the start it runs beside the meeting."""
        try:
            if a.embed:
                state["meaning"] = ByMeaning(data["cards"], a.embed)
            else:
                prepare(a.model, data["cards"])
            state["ready"] = True
            if state["thread"]:
                note("The model is back.")
        except ModelError as e:
            failed(e)

    def failed(why):
        state.update(ready=False, again_at=time.monotonic() + 10)
        note(f"{why} Searching by words until the model is back, which finds fewer right cards.")

    def answer(question):
        if state["ready"]:
            try:
                return {**suggest(question, data, a.model, state["meaning"]), "search": "meaning" if a.embed else "model"}
            except ModelError as e:
                failed(e)
        elif (a.embed or a.model) and time.monotonic() >= state["again_at"] and not (state["thread"] and state["thread"].is_alive()):
            state["thread"] = threading.Thread(target=get_ready, daemon=True)
            state["thread"].start()
        return {**suggest(question, data, search=words), "search": "words"}

    if a.embed or a.model:
        note("Getting the model ready...")
        get_ready()
    if a.question is not None:
        print(json.dumps(answer(a.question), indent=2, ensure_ascii=False))
        return
    note("Ready. Type a question on each line.")
    for line in sys.stdin:
        print(json.dumps(answer(line.strip()), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
