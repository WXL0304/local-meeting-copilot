"""The fact bank: what may be said, the phrase blocks to say it with, and the check that every sentence must pass.

Each fact has a "key" for each language: the number, unit, condition or "not" that is never split or changed. Around
it, "say" lists sentence patterns such as "[The pilot|Our pilot] [costs|is] {key}". The combinations are finite, so
they are all listed, and a sentence passes only if it is one of them.
"""
import itertools
import json
import re
from datetime import date
from pathlib import Path

FACTS = Path(__file__).parent / "examples" / "facts.json"
SAYABLE = ("approved", "if_asked")
LANGUAGES = ("en", "zh")
REST = {"en": "On the rest, let me check and come back to you today.", "zh": "其余的请让我确认一下，今天回复您。"}


def load(path=FACTS):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    for lang, text in REST.items():  # a file made for version 2.0 does not have it
        data["frames"][lang].setdefault("rest", text)
    return {**data, "facts": [{"checked": data["checked"], "needs": [], **f} for f in data["facts"]]}


def sayable(fact, today=None):
    """Not marked "never", and not past its valid_days. Demo facts have no valid_days, so they do not expire."""
    if fact["status"] not in SAYABLE:
        return False
    age = ((today or date.today()) - date.fromisoformat(fact["checked"])).days
    return "valid_days" not in fact or age <= fact["valid_days"]


def expand(pattern):
    """Every combination of a pattern: "[a|b] c" gives "a c" and "b c"."""
    parts = [p[1:-1].split("|") if p.startswith("[") else [p] for p in re.findall(r"\[[^\]]*\]|[^\[]+", pattern)]
    return ["".join(p) for p in itertools.product(*parts)]


def forms(fact, lang):
    """Every sentence that says this fact, without its full stop."""
    out = []
    for pattern in fact[lang]["say"]:
        for text in expand(pattern):
            for key in fact[lang]["key"]:
                s = re.sub(r"\s+", " ", text.replace("{key}", key)).strip()
                out.append(s[0].upper() + s[1:])
    return list(dict.fromkeys(out))


def plain(text):
    return re.sub(r"[\s.!。！]+$", "", re.sub(r"\s+", " ", text.replace("\u2019", "'")).strip()).lower()


class Check:
    """Compare a text with the fact bank, sentence by sentence."""

    def __init__(self, bank, today=None):
        self.known = {plain(s): f for f in bank["facts"] if sayable(f, today) for lang in LANGUAGES for s in forms(f, lang)}
        self.frames = sorted({plain(x) for kind in ("open", "join", "again") for lang in LANGUAGES
                              for x in [*bank["frames"][lang][kind], bank["frames"][lang]["rest"]] if x}, key=len, reverse=True)

    def __call__(self, text):
        said, removed = [], []
        for s in re.findall(r"[^.!。！]+(?:\.(?=\d)[^.!。！]+)*[.!。！]?", text):
            s = plain(s)
            if not s or s in self.frames:
                continue
            for frame in self.frames:
                if s not in self.known and s.startswith(frame):
                    s = s[len(frame):].strip()
            if s in self.known:
                said.append(self.known[s])
            else:
                removed.append(s)
        ids = [f["id"] for f in said]
        missing = [n for f in said for n in f["needs"] if n not in ids]
        return {"ok": bool(ids) and not removed and not missing, "facts": ids, "removed": removed, "missing": missing}
