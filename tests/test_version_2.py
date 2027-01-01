import json
import re
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import copilot  # noqa: E402
import evaluate  # noqa: E402
import facts  # noqa: E402
import finder  # noqa: E402
from dialogue import Dialogue, is_question, split  # noqa: E402
from local_model import ModelError  # noqa: E402

BANK = facts.load()
CARDS = json.loads((ROOT / "examples" / "cards.json").read_text(encoding="utf-8"))["cards"]
CHECK = facts.Check(BANK)
NUMBER = r"\d+(?:\.\d+)?"
PROTECTED = re.compile(  # may stand only inside a key: numbers, limits, negations and promises
    r"\d|\b(?:one|two|three|four|five|six|seven|eight|nine|ten|twelve|no|not|never|none|without|only|just (?!so)|all|every|any|always|most|half|"
    r"least|up to|less|more|free|guaranteed?|days?|weeks?|months?|years?|\w+n't)\b"
    r"|[不没无未免]|[一二两三四五六七八九十百千半](?:个|位|天|周|年|月|家|次|步)|最多|最少|至少|只|全部|所有|任何|保证|随时|永远", re.I)
ALLOWED = ("免责声明", "天气不好", "不同在于", "不用纸")  # ordinary words that only look protected


class Facts(unittest.TestCase):
    def test_every_card_is_covered(self):
        self.assertEqual({f["card"] for f in BANK["facts"]}, {c["id"] for c in CARDS})
        self.assertEqual(set(BANK["labels"]), {c["id"] for c in CARDS})
        words = {"one": "1", "two": "2", "six": "6", "eight": "8"}
        numbers = lambda text: set(re.findall(NUMBER, " ".join(words.get(w, w) for w in re.findall(r"[a-z]+|" + NUMBER, text.lower()))))  # noqa: E731
        for card in CARDS:
            own = [f for f in BANK["facts"] if f["card"] == card["id"]]
            self.assertEqual(numbers(card["answer"]) - {"1"}, numbers(" ".join(f["text"] for f in own)) - {"1"}, card["id"])

    def test_every_sentence_that_can_be_built_passes_and_keeps_its_key_whole(self):
        for f in BANK["facts"]:
            for lang in facts.LANGUAGES:
                sentences = facts.forms(f, lang)
                self.assertGreaterEqual(len(sentences), 6, (f["id"], lang))
                for s in sentences:
                    self.assertTrue(any(k.lower() in s.lower() for k in f[lang]["key"]), s)
                    self.assertEqual(CHECK(s + ".")["facts"], [f["id"]], s)

    def test_numbers_limits_and_negations_stand_only_in_keys(self):
        for f in BANK["facts"]:
            for lang in facts.LANGUAGES:
                for pattern in f[lang]["say"]:
                    for text in facts.expand(pattern):
                        around = text.replace("{key}", "|")
                        for word in ALLOWED:
                            around = around.replace(word, "")
                        self.assertIsNone(PROTECTED.search(around), (f["id"], text))
                numbers = [set(re.findall(NUMBER, k)) for k in f[lang]["key"]]
                self.assertTrue(all(n == numbers[0] for n in numbers), f["id"])

    def test_wrong_sentences_are_stopped(self):
        for s in ("The pilot costs 450 dollars a year.", "The pilot costs 540 dollars a month.", "There is a setup fee.",
                  "The pilot covers one location and at least 10 guides.", "The pilot runs for six months.", "You can cancel with 3 days of notice.",
                  "We have completed an outside security audit.", "Support replies within one working hour by email.",
                  "There is weekend support during the pilot.", "The price drops by 10 percent.", "We file taxes for you.",
                  "The company has outside investors.", "The pilot costs 450 dollars a month and it is the cheapest.",
                  "试用的费用是每年 450 美元。", "我们已经完成外部安全审计。", "试用期间有周末支持。", "客服会在一小时内回复。"):
            self.assertFalse(CHECK(s)["ok"], s)
        mixed = CHECK("The pilot costs 450 dollars a month. Most clients save 30 percent.")
        self.assertFalse(mixed["ok"])
        self.assertEqual(mixed["facts"], ["price.monthly"])
        self.assertTrue(CHECK("The service was up 99.7 percent of the time last quarter.")["ok"])

    def test_a_condition_is_said_with_its_fact(self):
        self.assertEqual(CHECK("In the system, one account can hold several locations.")["missing"], ["locations.pilot"])
        self.assertIn("locations.pilot", Dialogue(BANK).reply("Can one account cover all our sites?")["facts"])

    def test_facts_that_may_not_be_said(self):
        f = {"status": "never", "checked": "2026-12-30"}
        self.assertFalse(facts.sayable(f))
        self.assertTrue(facts.sayable({**f, "status": "if_asked"}))
        dated = {**f, "status": "approved", "valid_days": 30}
        self.assertTrue(facts.sayable(dated, date(2027, 1, 29)))
        self.assertFalse(facts.sayable(dated, date(2027, 1, 30)))
        for hidden, action in (("locations.pilot", "fallback"), ("price.monthly", None)):
            bank = {**BANK, "facts": [{**x, "status": "never"} if x["id"] == hidden else x for x in BANK["facts"]]}
            for q in ("Can one account cover all our sites?", "How much does the pilot cost?"):
                r = Dialogue(bank).reply(q)
                self.assertNotIn(hidden, r["facts"])
                if action and "account" in q:
                    self.assertEqual(r["action"], action)


class Conversation(unittest.TestCase):
    def test_ten_answers_in_a_row_are_different(self):
        for q in ("How much is the pilot?", "试用多久？", "What does it integrate with?"):
            d, said = Dialogue(BANK), []
            for _ in range(10):
                d.start_over()  # ten separate moments, not one conversation
                said.append(d.reply(q)["text"])
            self.assertEqual(len(set(said)), 10, said)

    def test_the_language_of_the_question_is_the_language_of_the_answer(self):
        self.assertIn("美元", Dialogue(BANK).reply("试用要多少钱")["text"])
        self.assertIn("dollars", Dialogue(BANK).reply("how much is the pilot")["text"])

    def test_two_questions_at_once(self):
        self.assertEqual(len(split("What does it cost, and how do we get out if we don't like it?")), 2)
        self.assertEqual(Dialogue(BANK).reply("What does it cost, and how do we get out if we don't like it?")["cards"], ["price", "contract"])

    def test_follow_ups_and_repeats(self):
        d = Dialogue(BANK)
        d.reply("Does it work with Google Calendar?")
        self.assertEqual(d.reply("What about QuickBooks?")["facts"][0], "integrations.accounting")
        d.reply("How long is the pilot?")
        again = d.reply("Sorry, can you say that again?")
        self.assertEqual(again["facts"], ["pilot.length", "pilot.size"])
        self.assertTrue(CHECK(again["text"])["ok"])

    def test_a_remark_gives_the_next_question_its_meaning(self):
        d = Dialogue(BANK)
        self.assertEqual(d.reply("We have two bases, one up north and one here.")["action"], "silent")
        self.assertEqual(d.reply("Would that be one account or two?")["cards"], ["locations"])

    def test_the_answer_to_a_question_back_needs_no_question_mark(self):
        d = Dialogue(BANK)
        d.reply("What about that one?")
        self.assertEqual(d.reply("The price")["cards"], ["price"])
        d.reply("那个是什么意思")
        self.assertEqual(d.reply("今天就先这样，谢谢")["action"], "silent")

    def test_it_asks_back_instead_of_guessing(self):
        for q in ("What about that one?", "那个呢？", "Is it included?"):
            self.assertEqual(Dialogue(BANK).reply(q)["action"], "clarify", q)

    def test_silence_and_refusal(self):
        for s in ("Nice to meet you.", "Morning, can you see my screen?", "I know who to ask about that.", "我们有四十个导游", "谁都不想加班"):
            self.assertFalse(is_question(s), s)
        for q in ("Do you have an office in Denver we could visit?", "昨晚谁赢了比赛"):
            self.assertEqual(Dialogue(BANK).reply(q)["action"], "fallback", q)

    def test_a_file_of_facts_from_version_2_0_still_works(self):
        old = json.loads((ROOT / "examples" / "facts.json").read_text(encoding="utf-8"))
        for lang in old["frames"]:
            del old["frames"][lang]["rest"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "facts.json"
            path.write_text(json.dumps(old), encoding="utf-8")
            bank = facts.load(path)
        self.assertEqual(bank, facts.load())
        self.assertEqual(Dialogue(bank).reply("How much is the pilot?")["cards"], ["price"])

    def test_a_local_model_only_names_the_card(self):
        prompts, seconds, real = [], [], copilot.ollama
        try:
            copilot.ollama = lambda model, prompt, **k: seconds.append(k["seconds"]) or prompts.append(prompt) or "[weather]"
            d = Dialogue(BANK, "m", CARDS)
            r = d.reply("Do you own any patents?")
            self.assertEqual(r["cards"], ["weather"])
            self.assertTrue(CHECK(r["text"])["ok"])
            self.assertEqual(len(prompts), 1)
            d.reply("How much is the pilot?")
            self.assertEqual(len(prompts), 1)  # sure without help
            d.reply("Do you own any patents?")
            self.assertEqual(seconds, [60, 10])  # the first question also loads the model
            seconds.clear()
            with mock.patch.object(copilot, "ollama", lambda model, prompt, **k: seconds.append(k["seconds"]) or (_ for _ in ()).throw(ModelError("gone"))):
                d = Dialogue(BANK, "m", CARDS)
                for _ in range(3):
                    d.reply("Do you own any patents?")
                    d.back_at = 0  # a minute later
            self.assertEqual(seconds, [60, 10, 10])  # also after a failure, so that a conversation does not stand still
        finally:
            copilot.ollama = real


class Finding(unittest.TestCase):
    def test_the_table_matches_the_fact_bank(self):
        finder.Finder(BANK)
        with self.assertRaises(ValueError):
            finder.Finder({**BANK, "not_ours": {"en": [], "zh": []}})

    def test_questions_for_measuring_are_not_learned(self):
        learned = {facts.plain(q).rstrip("?？") for f in BANK["facts"] for lang in facts.LANGUAGES for q in f[lang]["ask"]}
        for name in ("heldout", "sealed_v2", "gpt_1", "gpt_2", "gpt_3"):
            tests = json.loads((ROOT / "examples" / f"questions_{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(sum(facts.plain(q["q"]).rstrip("?？") in learned for q in tests["answerable"]), 0, name)

    def test_measured_results_have_not_dropped(self):
        for name, floor in (("dev", 57), ("dev2", 40), ("heldout", 69), ("sealed_v2", 80), ("gpt_2", 77), ("gpt_3", 108), ("gpt_4", 47), ("gpt_5", 38), ("gpt_6", 47)):
            r = evaluate.version_2(name)
            self.assertGreaterEqual(int(r["right_topic"].split()[0]), floor, name)

    def test_simulated_meetings_have_not_dropped(self):
        for name, floor in (("meetings", 96), ("meetings_2", 44)):
            r = evaluate.meetings(name=name)["version_2"]
            self.assertGreaterEqual(r["right"], floor, name)
            self.assertEqual(r["unsupported_sentences"], 0, name)


if __name__ == "__main__":
    unittest.main()
