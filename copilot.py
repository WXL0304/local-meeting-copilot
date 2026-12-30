"""Suggest an approved answer during a meeting, and refuse to say what the cards do not support.

  python copilot.py "How much is the pilot?"            answer from the cards, no model needed
  python copilot.py "How much is the pilot?" --model qwen2.5:7b    let a local Ollama model find the card and word it

Standard library only. The only network address used is the local Ollama server.
"""
import argparse
import json
import math
import re
import sys
import urllib.request
from collections import Counter
from pathlib import Path

OLLAMA = "http://127.0.0.1:11434/api"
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


def guard(draft, cards, banned=()):
    """Keep only sentences whose numbers appear in the cards and that use no banned phrase."""
    allowed = set(re.findall(r"\d+(?:\.\d+)?", " ".join(c["answer"] for c in cards).replace(",", "")))
    kept, removed = [], []
    for s in re.split(r"(?<=[.!?])\s+", draft.strip()):
        numbers = set(re.findall(r"\d+(?:\.\d+)?", s.replace(",", "")))
        bad = not numbers <= allowed or any(b.lower() in s.lower() for b in banned)
        (removed if bad else kept).append(s)
    return " ".join(kept), removed


def post(path, body):
    req = urllib.request.Request(f"{OLLAMA}/{path}", json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read())


def ollama(model, prompt, **options):
    body = {"model": model, "stream": False, "options": {"temperature": 0, **options}, "prompt": prompt}
    return post("generate", body)["response"]


def embed(model, texts):
    """One vector for each text, from a local Ollama embedding model."""
    return post("embed", {"model": model, "input": texts})["embeddings"]


def choose_card(model, question, cards, hits, sure=5.0):
    """Search by meaning: a local model names the card. If it finds none, only a strong word match counts."""
    facts = "\n".join(f"[{c['id']}] ({', '.join(c['ask'])}) {c['answer']}" for c in cards)
    said = ollama(model, f"Facts:\n{facts}\n\nQuestion on a call: \"{question}\"\n\nWhich fact answers the question? "
                         "Reply with the label in brackets only. Reply [none] if no fact is about that topic.", num_predict=12).lower()
    for c in sorted(cards, key=lambda c: -len(c["id"])):
        if re.search(rf"(?<![a-z-]){re.escape(c['id'])}(?![a-z-])", said):
            return c
    return hits[0][1] if hits and hits[0][0] >= sure else None


def ask_model(model, question, cards):
    facts = "\n".join(f"- {c['answer']}" for c in cards)
    return ollama(model, f"Answer in at most two spoken sentences. Use only these facts; if they do not answer, say you will check.\n{facts}\n\nQuestion: {question}\nAnswer:")


def suggest(question, data, model=None, min_score=2.0):
    if not is_question(question):
        return {"action": "silent", "text": "", "cards": [], "removed": []}
    hits = Retriever(data["cards"]).search(question)
    if model:
        best = choose_card(model, question, data["cards"], hits)
        cards = [best] + [c for _, c in hits if c is not best][:2] if best else []
    else:
        cards = [c for _, c in hits] if hits and hits[0][0] >= min_score else []
    if not cards:
        return {"action": "fallback", "text": data["fallback"], "cards": [], "removed": []}
    draft = ask_model(model, question, cards) if model else cards[0]["answer"]
    text, removed = guard(draft, cards, data["banned"])
    return {"action": "answer" if text else "fallback", "text": text or data["fallback"], "cards": [c["id"] for c in cards], "removed": removed}


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question")
    ap.add_argument("--cards", default=CARDS)
    ap.add_argument("--model")
    a = ap.parse_args()
    data = json.loads(Path(a.cards).read_text(encoding="utf-8"))
    try:
        print(json.dumps(suggest(a.question, data, a.model), indent=2, ensure_ascii=False))
    except OSError as e:
        sys.exit(f"The local model did not answer ({e}). Is Ollama running? Run without --model to use the cards only.")


if __name__ == "__main__":
    main()
