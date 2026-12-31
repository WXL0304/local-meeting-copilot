"""Version 2: find the approved facts, put them into words from phrase blocks, and remember the conversation.

No language model writes any part of an answer. A local model can be used for one thing only: to find the fact, or to
notice that there is none. An embedding model compares meanings (meaning.py), a language model names the card.
"""
import random
import re
import time

import copilot
from facts import Check, forms, load, sayable
from finder import Finder
from local_model import ModelError, UnusableModel

SURE, UNSURE, CLOSE = .34, .2, .7
ALONE, NEAR = .75, 2.5
CLEAR = -.02  # a short question with sure words: its topic must lead the closest question without an answer by this much
SURE_BY_WORDS = .65  # as sure as this of the topic, the words also choose the fact in it
PAUSE = 60  # seconds without the local model after it failed
WHO = r"(?:is|are|do|does|did|can|could|will|would|should|has|have)"
ASKED_EN = re.compile(rf"^(?:{WHO} (?!(?:not|what|why|how|that and|this and)\b)\w+ \w+|(?:under|at|in|on|for|by|from|to|with) (?:what|which|whom)\b"
                      r"|what then|what else\b|who else\b|who (?:owns|do|pays|runs|decides)\b)"
                      r"|\b(?:i|we)(?:'d| would)? (?:need|want|like) (?:a|an|the|some|to have a|to get a) (?:\w+ )?(?:figure|number|idea|quote|price)\b"
                      r"|\b(?:any idea|do you know|can you say|not sure (?:if|how|what|whether)|remind me|explain|i wonder|we were wondering|i'm interested in)\b")
OPENS_EN = re.compile(r"^(?:(?:what|who|how|why|where|which)\b(?! (?:an?|we|i|you|they|it|he|she|reminds|means|matters|works|knows|time flies|nice|lovely|funny|great|is (?:what|why|fine|great|good))\b)"
                      r"|any(?:one|body|thing)? (?!day|time|questions|way|more)(?:\w+ ?){1,14}$|even (?:on|at|in|if|for|with)\b)")
FILLER = re.compile(r"^(?:(?:so|and|but|well|okay|ok|then|or|also|right|sorry|just|hey|hi)[, ]+)+")
NOT_EN = re.compile(r"\b(?:can you (?:hear|see) (?:me|my|it|us)\b.*|let me know (?:when|once|if)|love to see|is it \w+ already|who knows|tell you what)\b")
ASKED_ZH = re.compile(r"[吗呢么]$|什么|啥|怎么|怎样|如何|咋|多少|多久|多大|多长|多高|多快|(?:现在|你们|一共)有几|(?<![有好])几(?:个|家|天|周|位|条|种|次|点)|哪|谁|是否|为什么|为何|凭什么|请问|想知道|想了解|想问|"
                      r"介绍一下|说说|讲讲|说一下|讲一下|报个|([\u4e00-\u9fff])不\1|有没有|能否|可否|还是.+[呢吗]?$|行不|好不|便宜点|优惠点|呗$")
NOT_ZH = re.compile(r"(?:谁|哪.?|哪里|什么时候|怎么.?)都|多少有[点些]|我(?:也|都)?知道|怎么.{0,4}就怎么|(?:了|着)几|(?:听|看)得(?:到|见)(?:我|吗)|先这样|没什么|没有什么|不知道怎么|怎么说呢|不管怎么|无论|什么都")
LEAD_EN = re.compile(r"^(?:and|but|also|even|what about|how about|or)\b", re.I)
POINTS = re.compile(r"\b(?:it|that|this|those|these|they|them|one)\b", re.I)
EMPTY = set("a about again all and any anything be but can could did do does else explain for go how i is it just may me mean more of on one ones or "
            "bit catch didn exactly help included little now possible really somehow think two "
            "other please repeat say so sorry t tell that the them then there these they thing things this those to was what which who why will work would you".split())
EMPTY_ZH = re.compile(r"(?:[那这个呢怎么说什意思是啊吧吗一下再讲遍能可以请你您的了还有别另外呀么样些解释回事该如何真对行点多帮我弄做具体到底,，。？?！!\s]|为什么|哪个|哪一个|哪种|然后|包括|在内|包含)*")
SURPRISE = re.compile(r"^(?:oh )?really\b|^is that (?:so|right|true)\b|真的|是吗|确定", re.I)
AGAIN = re.compile(r"\b(?:again|repeat|say that|didn't catch|pardon)\b|再说|再讲|重复|没听清", re.I)

POLITE = re.compile(
    r"(?:(?:so|and|hi|hello|hey|thanks|thank you|good (?:morning|afternoon|evening)|nice to (?:meet|see) you(?: all| both| again)?|everyone|there)[ ,.!]+)*"
    r"(?:how (?:are|have) (?:you|things)(?: all| both)?(?: been| doing| going)?|how(?:'s| is) (?:it going|everything|everything going|your (?:day|week|morning|afternoon)(?: going| so far)?)"
    r"|how was your (?:\w+ )?(?:trip|weekend|flight|journey|day|week|morning|holiday|drive)|how(?:'s| is) the weather(?: over there| there| where you are)?"
    r"|(?:is (?:this|now|it)|did i catch you at) (?:still )?a (?:good|bad) (?:time|moment)(?: to (?:talk|chat|call|speak)| for you)?"
    r"|are you (?:busy|well|okay|free|there)|(?:do you have|have you got) a (?:minute|moment|second|few minutes)|did you have a (?:good|nice) (?:weekend|day|week|holiday|lunch)"
    r"|(?:can|could|may) i (?:just )?ask (?:you )?(?:something|a (?:quick )?question|a few (?:quick )?questions))(?: today| now| right now| this (?:morning|afternoon|week))?[ ?.!]*"
    r"|(?:(?:[你您]们?好|大家好|早上好|上午好|下午好|晚上好|嗨|谢谢)[，,。！! ]*)*(?:[你您]们?)?(?:最近|今天|现在|这会儿)?(?:[你您]们?)?(?:(?:周末)?过得|身体|工作)?"
    r"(?:吃(?:过)?饭?了[吗没]|还?好吗|好不好|怎么样|还?忙吗|忙不忙|方便吗|方便(?:说话|聊|聊聊|通话)吗|有空吗|有时间吗|(?:我)?(?:可以|能)(?:先)?(?:问|请教)(?:你|您)?(?:一个|个|几个)?(?:小)?(?:问题)?吗)[ ？?。！!]*", re.I)


CHECKING = re.compile(r"\bcan (?:you|everyone) (?:hear|see) (?:me|my screen|us)\b|(?:听|看)得(?:到|见)(?:我|吗)|能(?:听|看)(?:到|见)我", re.I)


def is_question(text):
    """A question mark, or a clause that asks something. Speech recognition often leaves the mark out."""
    text = text.strip().replace("\u2019", "'")
    if CHECKING.search(text):
        return False
    if re.search(r"[?？]", text):
        return True
    if re.search("[\u4e00-\u9fff]", text):
        clauses = [c for c in re.split(r"[，。,.；;！!\s]+", text) if c]
        return any(ASKED_ZH.search(c) and not NOT_ZH.search(c) for c in clauses)
    low = FILLER.sub("", NOT_EN.sub("", text.lower()).strip(" .!,"))
    if OPENS_EN.search(low):
        return True
    if copilot.is_question(low):
        return True
    clauses = [c.strip() for c in re.split(r"[,.;:]+|\s-+\s", low) if c.strip()]
    return any(ASKED_EN.search(FILLER.sub("", c)) or copilot.is_question(c) for c in clauses)


def split(text):
    """The parts of a message that may be separate questions."""
    parts = [p for p in re.split(r"(?<=[?？])\s*|[；;。]|(?<=[a-z])\.\s+", text) if p and p.strip()]
    out = []
    for p in parts:
        clauses = [c for c in re.split("[，,]", p) if c.strip()]
        if re.search("[\u4e00-\u9fff]", p) and len(clauses) == 2 and all(is_question(c) for c in clauses):
            out += clauses
            continue
        halves = re.split(rf",?\s+(?:and|plus|also)(?:,? also)?\s+(?=(?:{WHO}|what|how|when|where|who|which|why)\b)|[，,]\s*(?:还有|另外|以及|而且|顺便问一下|同时)[，,]?", p, flags=re.I)
        out += [h.strip(" ,，") for h in halves if h and h.strip(" ,，")]
    return out


def points(text):
    return bool(POINTS.search(text) or re.search("这些|那些|这种|那种|这样|那样|他们|它们", text))


BARE = EMPTY | set("afterwards begin did day days end exactly far fast happen happens hours large last later long longer many month months much often "
                   "old quick quickly soon start starts was week weeks were when where whom whose year years yet".split())


def leans(text):
    """A short question that hardly says what it is about: "And after that?", "How much exactly?", "那之后呢？"."""
    if re.search("[\u4e00-\u9fff]", text):
        return bool(re.match("那|还|也|它|这|具体|都", text) or re.search("这些|那些|它", text)) or len(re.sub("[？?呢吗]", "", text)) <= 4
    return points(text) or bool(re.match(r"(?:and|but|or|then|so)\b", text, re.I)) or set(re.findall(r"[a-z]+", text.lower())) <= BARE


class Dialogue:
    def __init__(self, bank=None, model=None, cards=None, seed=0, meaning=None, note=None):
        self.bank = bank or load()
        self.finder, self.check = Finder(self.bank), Check(self.bank)
        self.facts = {f["id"]: f for f in self.bank["facts"] if sayable(f)}
        self.model, self.cards, self.seed, self.warm = model, cards, seed, False  # the first question also loads the model
        self.meaning, self.note, self.back_at = meaning, note or (lambda text: None), 0
        self.queues = {}
        self.start_over()

    def start_over(self):
        """A new conversation. The wording used before is still remembered."""
        self.said, self.before, self.asking, self.heard, self.declined = [], None, None, "", False

    # Finding -------------------------------------------------------------------------------------------------------

    def best_fact(self, found, card, joined=None):
        """Within a topic the question itself decides. In a follow-up, facts already said count for less."""
        own = [i for i, f in self.facts.items() if f["card"] == card]
        share = lambda p, i: p.get(i, 0) / (sum(p.get(x, 0) for x in own) or 1)  # noqa: E731
        if joined is None:
            return max(own, key=lambda i: found.get(i, 0), default=None)
        return max(own, key=lambda i: (share(found, i) + .3 * share(joined, i)) * (.4 if i in self.said else 1), default=None)

    def ask_model(self, call):
        """(True, its answer), or (False, None) when the local model fails: the words then decide, and it gets a pause."""
        if time.monotonic() < self.back_at:
            return False, None
        try:
            return True, call()
        except UnusableModel as e:
            self.back_at = float("inf")
            self.note(f"{e} Searching by words only from now on.")
            return False, None
        except ModelError as e:
            self.back_at = time.monotonic() + PAUSE
            self.note(f"{e} Searching by words only for the next minute.")
            return False, None

    def strange(self, text, card, *lead):
        """True when search by meaning sees that this topic does not fit: "Do you like jazz?" after a question on prices."""
        return bool(self.meaning and card and self.ask_model(lambda: self.meaning.strange(text, card, *lead))[1])

    def empty(self, text):
        if re.search("[\u4e00-\u9fff]", text):
            return bool(EMPTY_ZH.fullmatch(text))
        return set(re.findall(r"[a-z]+", text.lower().replace("'s", ""))) <= EMPTY

    def follows(self, text):
        """Short, or pointing back at something: it may need the question before it."""
        if re.search("[\u4e00-\u9fff]", text):
            return len(text) <= 9 or bool(re.match("那|还有|另外|它|这", text))
        return bool(LEAD_EN.match(text)) or len(text.split()) <= 5 or (len(text.split()) <= 9 and bool(POINTS.search(text)))

    def find(self, text):
        """(fact id, None) when sure, (None, two cards) when it could be either, (None, None) when nothing fits."""
        alone = found = self.finder(text)
        ranked = self.finder.cards(found)
        (card, p), (second, p2) = ranked[0], ranked[1] if len(ranked) > 1 else (None, 0)
        clear = bool(card) and p >= ALONE
        short = bool(self.before) and self.follows(text)
        late = short and not clear  # its meaning may need the question before it
        if self.heard and points(text) and not clear:  # "How would you stop that?" after a remark
            joined = self.finder(f"{self.heard} {text}")
            best, share = self.finder.cards(joined)[0]
            if best and share >= SURE and not self.strange(f"{self.heard} {text}", best):
                return self.best_fact(alone, best, joined), None
        if late:
            joined = self.finder(f"{self.before['question']} {text}")
            here = self.before["card"]
            found = {i: (alone.get(i, 0) + joined.get(i, 0)) * (NEAR if i and self.finder.card[i] == here else 1) / 2 for i in joined}
            ranked = self.finder.cards(found)
            (card, p), (second, p2) = ranked[0], ranked[1]
        if short and self.meaning:  # the words point to a topic, together with the question before; the meaning decides
            pointed, before = card if p >= UNSURE + .05 else None, self.before["question"] if leans(text) else None
            asked, fact = self.ask_model(lambda: self.meaning.short(text, pointed, self.before["card"], before))
            if asked:
                return (fact if fact in self.facts else None), None
        if late:
            if card and p >= UNSURE + .05:
                return self.best_fact(alone, card, joined if card == here else None), None
        elif self.before and card == self.before["card"] and p >= SURE and (not self.meaning or points(text) and not self.strange(text, card)):
            return self.best_fact(alone, card, alone), None
        if self.meaning and not short:
            asked, said = self.ask_model(lambda: self.meaning(text, card, p))
            if asked:
                fact, close = said
                if fact in self.facts:
                    sure = card == self.finder.card[fact] and p >= SURE_BY_WORDS
                    return self.best_fact(found, card) if sure else fact, None
                return None, (card, second) if {card, second} <= close and p >= UNSURE and p2 >= CLOSE * p else None
        if card and p >= SURE:
            return self.best_fact(found, card), None
        if card and second and p >= UNSURE and p2 >= CLOSE * p:
            return None, (card, second)
        if self.model and self.cards:
            seconds, self.warm = 10 if self.warm else 60, True  # once is enough, also when it fails: a conversation is waiting
            _, chosen = self.ask_model(lambda: copilot.choose_card(self.model, text, self.cards, seconds))
            if chosen:
                return self.best_fact(found, chosen["id"]), None
        if card and p >= UNSURE and p >= 1.5 * p2:
            return self.best_fact(found, card), None
        return None, None

    # Wording -------------------------------------------------------------------------------------------------------

    def turn(self, name, options):
        """The option used longest ago. The order is mixed once, so neighbours do not sound alike."""
        if name not in self.queues:
            q = list(options)
            random.Random(f"{self.seed}{name}").shuffle(q)
            self.queues[name] = q
        q = self.queues[name]
        q.append(q.pop(0))
        return q[-1]

    def sentence(self, i, lang, first):
        options = forms(self.facts[i], lang)
        if not first:  # a second sentence goes without its own lead-in when it can
            options = [s for s in options if not re.match(r"[^,，：:]{1,40}[,，：:]", s)] or options
        return self.turn(f"{i}/{lang}/{'first' if first else 'next'}", options)

    def compose(self, ids, lang, again=False):
        frames, stop, space = self.bank["frames"][lang], "." if lang == "en" else "。", " " if lang == "en" else ""
        out = []
        for n, i in enumerate(ids):
            s = self.sentence(i, lang, n == 0)
            lead = self.turn(f"{'again' if again else 'open'}/{lang}", frames["again" if again else "open"]) if n == 0 else ""
            if n and re.match(r"(?:The|Our|We|You|It|There|There's) " if lang == "en" else "[^，：]+$", s):
                lead = self.turn(f"join/{lang}", frames["join"])
            if lead and not lead.rstrip().endswith((".", "。")):
                s = s[0].lower() + s[1:]
            out.append(lead + s + stop)
        return space.join(out)

    def answer_facts(self, ids, lang, question, again=False, card=None, last=None):
        full = []
        for i in ids:
            full += [i, *self.facts[i]["needs"]]
        ids = [i for i in dict.fromkeys(full)]
        if any(i not in self.facts for i in ids):  # a condition that may not be said also blocks the fact
            return self.fallback(lang)
        text = self.compose(ids, lang, again)
        checked = self.check(text)
        if not checked["ok"]:
            return {**self.fallback(lang), "removed": checked["removed"]}
        self.said += [i for i in ids if i not in self.said]
        self.before = {"question": question, "card": card or self.facts[ids[0]]["card"], "ids": ids, "last": last or ids[0]}
        return {"action": "answer", "text": text, "facts": ids, "cards": list(dict.fromkeys(self.facts[i]["card"] for i in ids))}

    def fallback(self, lang):
        return {"action": "fallback", "text": self.bank["frames"][lang]["fallback"], "facts": [], "cards": []}

    def clarify(self, lang, cards=None, question=""):
        f = self.bank["frames"][lang]
        self.asking = question
        if cards:
            a, b = (self.bank["labels"][c][lang] for c in cards)
            return {"action": "clarify", "text": f["which"].format(a=a, b=b), "facts": [], "cards": list(cards)}
        return {"action": "clarify", "text": f["unclear"], "facts": [], "cards": []}

    # One turn ------------------------------------------------------------------------------------------------------

    def reply(self, text):
        lang = "zh" if re.search("[\u4e00-\u9fff]", text) else "en"
        asking, self.asking = self.asking, None
        named = asking is not None and self.finder.cards(self.finder(text))[0]  # "the price", after a question back
        if not is_question(text) and not (named and named[0] and named[1] >= SURE):
            self.heard = text
            return {"action": "silent", "text": "", "facts": [], "cards": []}
        if self.meaning:
            self.meaning.start()
        try:
            r = self.respond(text, lang, asking)
            self.declined = r["action"] == "fallback"
            return r
        finally:
            self.heard = ""

    def respond(self, text, lang, asking):
        if self.meaning and self.declined and self.empty(re.sub(AGAIN, "", text)) and (AGAIN.search(text) or SURPRISE.search(text)):
            return self.fallback(lang)  # "Really?" is about "let me check", not about the answer before that
        if self.before and AGAIN.search(text) and self.empty(re.sub(AGAIN, "", text)):
            return self.answer_facts(self.before["ids"], lang, self.before["question"], again=True, card=self.before["card"], last=self.before["last"])
        if self.empty(text):
            if self.before and SURPRISE.search(text):
                return self.answer_facts([self.before["last"]], lang, self.before["question"], again=True)
            return self.more(lang) if self.before else self.clarify(lang)

        parts, found, sure = split(text), [], []
        if self.meaning:  # "How are you? Is there a setup fee?" is one question
            asks = parts[next((n for n, p in enumerate(parts) if not POLITE.fullmatch(p.replace("\u2019", "'"))), len(parts)):]
            if len(asks) < len(parts) and any(is_question(p) and not self.empty(p) for p in asks):
                parts, text = asks, " ".join(asks)
        if len(parts) > 1:
            for n, p in enumerate(parts):
                if is_question(p) and not self.empty(p):
                    shares = self.finder(p)
                    if n and points(p) and self.finder.cards(shares)[0][1] < ALONE + .15:  # "and what happens if they cancel"
                        shares = self.finder(f"{parts[n - 1]} {p}")
                    found.append((p, shares, *self.finder.cards(shares)[0]))
            sure = [(shares, c, p) for p, shares, c, share in found if c and share >= SURE + .06 and not self.strange(p, c)]
            own = [(self.best_fact(shares, c), p) for shares, c, p in sure] if self.meaning else []
            if len({c for _, c, _ in sure}) > 1 or len({i for i, _ in own}) > 1:
                if self.meaning:  # each question gets its own fact, also when two are on one topic
                    ids = list(dict.fromkeys(i for i, _ in own if i))
                else:
                    ids = [self.best_fact(shares, c) for shares, c in {c: (shares, c) for shares, c, _ in reversed(sure)}.values()][::-1]
                r = self.answer_facts([i for i in ids if i][:3], lang, found[-1][0])
                left = any(i not in r["facts"] for i in ids)  # three facts are enough at once
                if said := [(i, p) for i, p in own if i in r["facts"]]:  # a follow-up is about the last question that got an answer
                    self.before.update(question=said[-1][1], card=self.facts[said[-1][0]]["card"], last=said[-1][0])
                return self.and_the_rest(r, lang, None if self.meaning and left else [p for p, *_ in found if p not in {p for _, _, p in sure}])

        fact, two = self.find(text)
        if not fact and asking:
            fact, two = self.find(f"{asking} {text}")
        # The first question has an answer and the next one does not. The other way round, the second may be about the first:
        # "Do you sell training, and how much is it?" does not ask for the price of the pilot.
        if not fact and self.meaning and len(sure) == 1 < len(found) and found[0][0] == sure[0][2] and not self.strange(sure[0][2], sure[0][1], CLEAR):
            return self.and_the_rest(self.answer_facts([self.best_fact(*sure[0][:2])], lang, sure[0][2]), lang)
        if two:
            return self.clarify(lang, two, text)
        if not fact:
            return self.fallback(lang)
        if fact in self.said and self.before and fact == self.before["ids"][0]:  # asked twice in a row: only the point itself
            return self.and_the_rest(self.answer_facts([fact], lang, text, again=True), lang, [p for p, *_ in found] if len(found) > 1 else [])
        card = self.facts[fact]["card"]
        rest = [i for i, f in self.facts.items() if f["card"] == card and i != fact and i not in self.facts[fact]["needs"]]
        if self.before and self.before["card"] == card:  # still the same topic: do not say the other facts again
            rest = [i for i in rest if i not in self.said]
        return self.and_the_rest(self.answer_facts([fact, *rest], lang, text), lang, [p for p, *_ in found] if len(found) > 1 else [])

    def open(self, parts):
        """True when search by meaning sees that one of these questions has no answer."""
        return bool(self.meaning and parts and self.ask_model(lambda: any(self.meaning.unanswered(p) for p in parts))[1])

    def and_the_rest(self, r, lang, parts=None):
        """One of the questions stays open, so say so. With parts, only if one of them has no answer."""
        if r["action"] != "answer" or parts is not None and not self.open(parts):
            return r
        return {**r, "text": r["text"] + (" " if lang == "en" else "") + self.bank["frames"][lang]["rest"]}

    def more(self, lang):
        rest = [i for i, f in self.facts.items() if f["card"] == self.before["card"] and i not in self.said]
        return self.answer_facts(rest, lang, self.before["question"]) if rest else self.clarify(lang)
