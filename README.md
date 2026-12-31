# Local meeting copilot

![Local meeting copilot, with its real terminal output](docs/cover.png)

**[Case study](https://wxl0304.github.io/ai-skills-hub/projects/local-meeting-copilot/)** · **[39-second demo](https://wxl0304.github.io/ai-skills-hub/projects/#tour)**

Takes a typed question, in English or Chinese, and suggests an approved answer. It stays quiet when nobody asked anything, and says it will check when it has no support for an answer. No language model writes any part of the answer, and nothing leaves the computer. Live audio and transcription are not part of this public version.

This is a small, independent rewrite of a private tool, built with Claude. All facts and questions here are invented.

## Problem

In a live call, often in a second language, a detailed question needs a correct answer within seconds. A general AI model answers fast but can make up a price or a promise, and cloud tools send the conversation elsewhere.

## Quick start

Python 3.10 or later, no packages to install.

```
git clone https://github.com/WXL0304/local-meeting-copilot.git
cd local-meeting-copilot
python copilot.py "How much is the pilot?"
python copilot.py
python -m unittest discover tests
```

The first command prints:

```
{
  "action": "answer",
  "text": "Sure. The pilot is 450 dollars a month. And there is no setup fee.",
  "facts": [
    "price.monthly",
    "price.setup"
  ],
  "cards": [
    "price"
  ]
}
```

The second one starts a conversation, with follow-ups, two questions at once and Chinese:

```
> Is there a long contract, and how fast can we start?
Sure. You sign no long contract. Setting up takes about one week.
> 周末有人吗
我们在试用期间没有周末支持。另外，我们的客服会在一个工作日内通过邮件回复。
> Really?
As I said, we have no weekend support during the pilot.
```

## How it works

1. **Gate.** Statements are ignored. Questions continue, also without a question mark, which speech recognition often leaves out.
2. **Find.** A small table of word weights, learned in advance from about 2,900 example questions, picks one of 60 facts or "not about us". It takes about a millisecond. A follow-up is read together with the question before it, "how would you stop that?" together with the remark before it, and two questions in one sentence are answered separately.
3. **Ask back.** When a question could mean two things, or nothing clear, it asks which one instead of guessing.
4. **Compose.** Each fact has a key, such as "450 dollars a month", that is never split or changed. Phrase blocks around it change, and wording used recently is avoided. A fact with a condition always brings the condition along.
5. **Check.** There are 1,452 sentences that can be built, and tests go through all of them. A sentence that is not one of them is not shown.

### Search by meaning, optional

The finder knows words, not meaning, and it answers about half of the questions that have no answer. With [Ollama](https://ollama.com) on the same computer, a small embedding model (1.2 GB) stops most of these:

```
ollama pull bge-m3
python meaning.py bge-m3
python copilot.py --embed bge-m3
```

The second command reads about 7,700 example questions once, which takes 7 to 10 minutes on a four-core computer without a graphics card, and writes 32 MB to `local/`. Run it again after changing the facts; it then reads only what is new. During a conversation:

- Each new question is compared with the examples in both languages: about 4,700 that a fact answers and 3,000 that no fact answers. The three closest examples count. A fact is used only if it is clearly closer than the questions without an answer. The topic that the words point to gets a small advantage. Otherwise the program says that it will check, or asks back if two topics are both close.
- A short question in the middle of a conversation can depend on the one before it. So the topic that the words point to and the topic of the question before get an advantage. If the question hardly says what it is about, as in "And how long is it?", both advantages are doubled, the two questions are also compared together, and facts of other topics need to be a little closer. If one message asked two things, the last one that got an answer counts as the question before.
- If only the first of two questions has an answer, the program often answers it and adds "On the rest, let me check and come back to you today." If the first has none, it usually checks both, because the second can be about the first: "Do you sell training, and how much is it?" A polite opening such as "How are you?" does not count, if the program knows the wording.
- The model only finds a fact. The sentence is still built from phrase blocks and checked, so nothing can be made up. The wrong fact can still be chosen.
- A conversation begins by loading the model, at most 40 seconds. After that everything the other side says at once waits at most 5 seconds for the model in all; reading a reply that has already arrived can take a moment longer, and one over 8 MB is refused. If Ollama fails, the program says so, uses the words alone, and tries again after a minute. If waiting cannot help, as with a missing or changed model, it does not try again.
- The model stays in memory for an hour after the last question. `ollama stop bge-m3` frees it at once.

What keeps the questions on this computer:

- Requests go only to 127.0.0.1. Proxies are not used and redirects are not followed.
- Before every question, the program asks Ollama where the model runs and which version is installed. A model that runs in the cloud, or is no longer the one that read the examples, gets no question.
- That check trusts what Ollama says, and something could still change in the moment after it. Ollama itself also asks ollama.com for suggestions of models when it starts; this has nothing to do with the questions. Start it with `OLLAMA_NO_CLOUD=1` to turn its cloud functions off altogether.

With `--model qwen2.5:7b` instead, a local language model names the topic when step 2 is not sure. It never words an answer. This combination has not been measured yet.

With `--model`, the first question has at most 60 seconds, because it loads the model, and each later one 10.

To use your own facts, edit `examples/facts.json`, then run `python finder.py` to learn the table again (about 10 seconds). A file of facts from version 2.0 still works.

## Test results

Measured on 30 December 2026. **The fairest numbers are these**: a sealed set, a third of it in Chinese, written before version 2 and kept closed while version 2 was made. The table shows the first run.

| Check | Version 1, words only | Version 2, no language model | Goal |
|---|---|---|---|
| Right answer | 33 of 90 | 83 of 90 | 85% |
| Wrong answer given | not measured | 3 of 90 | |
| Declined questions with no answer | 8 of 20 | 17 of 20 | 90%, not met |
| Recognized a question | not measured in full | 107 of 110 | 85% |
| Stayed silent on statements | 15 of 15 | 15 of 15 | |
| Two questions, both answered | not possible | 9 of 12 | |
| Follow-up questions | not possible | 10 of 12 | |
| Asked back when unclear | not possible | 2 of 6 | |

After that run, asking back and a few wordings were improved, using other questions. The same set now gives 82, 16, 11 and 3 for right answers, not answered, follow-ups and asking back. It is no longer unseen, so the next version needs a new one.

Version 1 is measured only on finding the card, and it reads English only.

**Simulated meetings.** Nine invented meetings, six in English and three in Chinese, with small talk, follow-ups and questions nobody can answer. Both versions heard the same words, and version 1 reads English only. Each script was committed before its first run, and these are the first runs.

| Check | Version 1, six meetings | Version 2, six meetings | Version 1, three new ones | Version 2, three new ones |
|---|---|---|---|---|
| Right answer | 35 of 103 | 91 of 103 | 12 of 52 | 46 of 52 |
| Answered something else, or only a part | 23 | 9 | 19 | 3 |
| Gave no direct answer | 45 | 3 | 21 | 3 |
| Said that it will check when no fact fits | 2 of 9 | 7 of 9 | 1 of 3 | 2 of 3 |
| Silent on statements | 28 of 29 | 26 of 29 | 16 of 16 | 15 of 16 |
| Sentences outside the approved facts | not measured | 0 | not measured | 0 |

In the first six, version 2 only had to reach the right topic, and reading the answers showed that it sometimes repeated the previous fact instead of the one asked for. That was improved before the three new meetings, where version 2 had to give the exact fact. After the improvement the first six give 100 of 103, but they are no longer unseen. Repeat with `python evaluate.py --meetings`, and add `--more` for the three new ones or `--transcript` to read every answer.

**Search by meaning, measured on 31 December 2026.** Two sets were written from the list of facts after the rule and its examples were committed: `gpt_8` with four meetings by GPT, and `check_2` by another Claude that audits this project. About half of the questions are in Chinese. The writer of `check_2` did not see any example or older set while writing, but had seen the code and parts of older sets in earlier audits. 14 questions and two sentences of the meetings were taken out before the run, because an example has the same words. One was overlooked, "Have you won any awards?" in `check_2`; it was declined, also with words only. The tables show the first runs, and neither the rule nor the examples were changed after them. One later correction, that "Really?" repeats the last of two answers and not the first, changes none of these answers.

| New questions, words only → with `--embed bge-m3` | `gpt_8` | `check_2` | Goal |
|---|---|---|---|
| **Asked alone, long:** right topic | 53 → **57** of 60 | 52 → **54** of 60 | 85% |
| Right fact said first | 46 → 51 of 60 | 52 → 54 of 60 | |
| Wrong topic | 2 → 0 of 60 | 4 → 1 of 60 | |
| No fact has the answer, but answered | 19 → **0** of 40 | 23 → **4** of 60 | 10% |
| **Short, after another question:** right topic | 49 → **48** of 56 | 57 → **56** of 60 | 85% |
| Right fact in the answer | 47 → 46 of 56 | 55 → 54 of 60 | |
| Right fact said first | 45 → 46 of 56 | 53 → 52 of 60 | |
| Wrong topic | 5 → 0 of 56 | 3 → 1 of 60 | |
| No fact has the answer, but answered | 52 → **3** of 57 | 58 → **3** of 73 | 10% |

| Four new meetings, `meetings_gpt_6` | Words only | With `--embed bge-m3` |
|---|---|---|
| Right fact | 28 of 31 | 27 of 31 |
| Something else | 2 of 31 | 0 of 31 |
| Said that it will check when no fact fits | 6 of 19 | 17 of 19 |
| Silent on statements | 12 of 12 | 12 of 12 |

The gain is in fewer wrong answers, not in more right ones: on short questions `--embed` gives one right answer less in each set, because it says more often that it will check. "How many available for calls?" and "Can you bring ours over?" are examples. What still goes wrong is a detail near an approved fact: "能识别加班时数吗？" is answered with the record of hours, and "Can we track tire wear?" with the list of gear. A few answers do not fit at all: "一开始就能全开吗？", asked about locations, is answered with card payments.

Some of the new questions are not new in every way. 19 of the 113 short questions of `gpt_8` and 7 of the 133 of `check_2` have the same words as a question in an older set, though not as an example. Without them the right topics are 37 of 45 (82%, below the goal; words only 39) and 55 of 59, and the answers without a fact 3 of 49 and 3 of 67. Each set is small, and both come from the same list of facts, so other people's questions can do worse. `gpt_8` is the eighth set by GPT that was new when it was run, counting the one for an earlier attempt with version 1. After each of the first seven the rule or the examples were changed.

None of these sets has messages in which only one of two questions has an answer. `questions_two` does, but Claude wrote it while making the rule for them, so it shows what the rule does and not how good it is on new messages. With `--embed`, 17 of 19 get the right topic (words only: 9) and 13 also hear that the other question is open (words only: 0). In two, "Who designed your logo?" gets the fact about the name on the page. In 14 more, the second question is about a first one without an answer: 0 get an answer that does not fit (words only: 6).

Every answer of the first runs since `gpt_3` is in [results/](results/); the files with questions also name the version of the model and of Ollama. The older sets are no longer unseen, and `gpt_1` to `gpt_7` with their meetings, `check` and `dev4` were used to choose the examples and limits. Words only, then the version of today with `--embed`:

| Set | Right topic | Wrong topic | No fact has the answer, but answered |
|---|---|---|---|
| `heldout` | 71, now 71 of 90 | 9, now 3 | 4, now 0 of 20 |
| `sealed_v2` | 82, now **81** of 90 | 3, now 1 | 4, now 0 of 20 |
| `gpt_1` | 40, now 50 of 60 | 7, now 1 | 19, now 1 of 40 |
| `gpt_2` | 79, now 81 of 90 | 6, now 1 | 18, now 3 of 40 |
| `gpt_3` | 110, now 117 of 120 | 1, now 0 | 32, now 5 of 60 |
| `gpt_4`, asked alone | 49, now 52 of 60 | 3, now 0 | 15, now 0 of 40 |
| `gpt_4`, after another question | 48, now 56 of 58 | 10, now 1 | 50, now 4 of 56 |
| `gpt_5`, asked alone | 40, now 52 of 60 | 3, now 0 | 16, now 2 of 40 |
| `gpt_5`, after another question | 50, now 53 of 59 | 9, now 1 | 47, now 3 of 60 |
| `gpt_6`, asked alone | 49, now 56 of 60 | 3, now 0 | 18, now 2 of 40 |
| `gpt_6`, after another question | 50, now 51 of 56 | 4, now 0 | 47, now 4 of 58 |
| `gpt_7`, asked alone | 47, now 52 of 60 | 4, now 1 | 19, now 1 of 40 |
| `gpt_7`, after another question | 52, now 52 of 57 | 4, now 0 | 51, now 3 of 57 |
| `check`, asked alone | | | 20, now 1 of 43 |
| `check`, after another question | 70, now **67** of 74 | 4, now 3 | 62, now 6 of 72 |
| `dev4`, after another question | 125, now **119** of 127 | 2, now 0 | 134, now 4 of 172 |
| Nine older meetings | 146, now **139** of 155 | 6, now 4 | 2, now 0 of 12 |
| `meetings_gpt` | 31, now 32 of 34 | 1, now 1 | 2, now 0 of 12 |
| `meetings_gpt_2` | 27, now 27 of 31 | 3, now 1 | 13, now 2 of 17 |
| `meetings_gpt_3` | 24, now 24 of 27 | 2, now 1 | 15, now 4 of 17 |
| `meetings_gpt_4` | 30, now 33 of 35 | 3, now 1 | 14, now 1 of 16 |
| `meetings_gpt_5` | 25, now 27 of 30 | 2, now 1 | 12, now 3 of 16 |

Follow-ups in `sealed_v2` go from 11 to **10** of 12. Where a number gets worse, the program says more often that it will check.

It takes time: half of the answers came within 0.2 seconds and 95 of 100 within 0.42, the longest in 0.91; with words only 95 of 100 took about a millisecond. A short question that leans on the one before it is compared twice. Loading the model took 1.3 seconds. Repeat with `python evaluate.py --v2 --set gpt_8 --embed bge-m3`, the same with `check_2`, and `python evaluate.py --meetings --script meetings_gpt_6 --embed bge-m3`; leave `--embed` out for words only. `python fit.py bge-m3` shows how the limits for long questions were chosen.

An older, harder set of 90 English questions gives a lower result: 71 right answers, against 19 for version 1 and 63 for version 1 with a local 7B model. That 63, like the local model results from 22 December below, was measured before a model had to reply with exactly one label. 16 of its 20 questions with no answer were declined, and 16 of 20 statements were ignored. Its totals were checked several times while version 2 was made, but its questions were not read while writing it.

Claude wrote the facts, the example questions and all the sets except those with `gpt` in their name, also `check` and `check_2`, so real calls may be harder. Repeat with `python evaluate.py --v2 --set sealed_v2` or `--set heldout`; without `--v2` the same script measures version 1.

The evaluation below is of version 1. Version 2 has not been scored yet.

<!-- self-check:start -->
## Project evaluation

**Attention. Performance 81, delivery 91, pass line 85** (each out of 100, evaluated 2026-12-22, next 2027-01-22).

Goal: Give a useful, approved answer during a live meeting without sending the conversation to a cloud service.

The project plan's own score table: 6 weighted criteria, each marked from 1 to 5.

| Measure | Weight | Target | Measured | Points | Result | Evidence |
|---|---:|---|---|---:|---|---|
| Google Meet capture, and telling the speakers apart | 25 | 5 of 5 | 4 | 20.0 | Below target | Real call, 10 December 2026: 11 of 11 sentences from the other side were labeled correctly; 1 lost its beginning |
| Time to the first sentence | 20 | 5 of 5; typical time of 3 seconds or less | 4 (2 to 2.4 seconds) | 16.0 | Below target | Two simulations of about 28 minutes, 11 December 2026, with synthetic speech; the slowest took about 5 seconds |
| Quality of answers and transitions | 20 | 5 of 5 | 4 | 16.0 | Below target | 59 answers in the last simulation: none invented, 4 that needed care |
| Uses the approved answer cards | 15 | 5 of 5 | 5 | 15.0 | Met | Public version with a local model, 22 December 2026: the right card for 43 of 45 questions, and for 57 of 60 new ones |
| Chinese and mixed-language meetings | 10 | 5 of 5 | 3 | 6.0 | Below target | Chinese search and answers worked in a replay; no real Chinese meeting has been tested |
| Privacy and stability | 10 | 5 of 5; 30 minutes without a crash | 4 | 8.0 | Below target | The app stayed open for more than an hour through two simulations without a crash; no outside connection was seen |

Gates, which no score can replace:

- Met: The other side's words arrive without copying. Shown in a real Google Meet call on 10 December 2026.
- Met: The typical first sentence takes 3 seconds or less. 2 to 2.4 seconds, with synthetic speech.
- Met: No invented facts in the latest simulation. 0 in 59 answers.

| Gap | Cause | Corrective action | Done when | Status |
|---|---|---|---|---|
| One sentence lost its beginning | The microphone also picked up the speakers during the test | Repeat the test in a real call with a headset | Every sentence is complete and has the right speaker | Open |
| Measured only with synthetic speech | No timed real call since the last changes | Time a real 30-minute call | Typical time is 3 seconds or less in a real call | Open |
| 4 of 59 answers needed care | A small local model overstates some points. Stricter checks and fixed card wording were both tried on 22 December 2026; each still left answers that need care | Compare a larger local model on the same questions | A new simulation has none that need care | Open |
| No real Chinese meeting tested | The Chinese wording is still a draft | Have a person confirm the Chinese cards, then test a real call | The cards are approved and one real call is recorded | Open |
| Outgoing traffic was only sampled | No full network recording was made | Record all network traffic during one simulation | No meeting content leaves the computer | Open |

Delivery, 91 of 100:

| Area | Score | Reason |
|---|---:|---|
| Documentation | 15/15 | The README gives the commands and a sample answer, explains the five steps from question to answer, and states four limits, including that live audio is not part of the public version. |
| Reproducibility | 20/20 | It needs only Python 3.10. The answer cards and test questions are included, so anyone can repeat the result of 39 out of 45. |
| Testing | 20/20 | 5 of 5 automated tests passed on 22 December 2026. One of them fails if the measured accuracy drops. GitHub runs them after every change to the main version. |
| Business value | 11/20 | The private version was used in a real Google Meet call, and a working public version exists. One call is not regular use, so it earns 11 of the 12 points for use and result. Benefit and feedback have not been recorded. |
| Security | 15/15 | Every card and question in the public version is invented, so no meeting content can leak. The privacy check of 22 December 2026 found nothing, and the automatic tests can only read the files. |
| Maintainability | 10/10 | Version 1.0.0 is released with a changelog. The contributing notes ask for a test with each change and allow invented data only. |

Where points were lost, and how to win them back:

| Area | Points | Why | Improvement | Done when |
|---|---:|---|---|---|
| Business value | -4 | The benefit during a call was not measured | For each call, count the questions, the answers used, the answers corrected and the time to the first sentence. | Totals for at least 3 calls are on this page |
| Business value | -4 | Nobody else has tried it | Ask 2 people to install the public version and ask it 10 questions of their own. | Their results and problems are recorded, and the wrong answers are added to the tests |
| Business value | -1 | It has been used in only one real call | Use it in at least 3 more calls, with the other side's consent, and note each suggested answer that was used. | A log of 3 dated calls, without private content |

[How projects are evaluated](https://wxl0304.github.io/projects/#self-check)
<!-- self-check:end -->

## Limits

- Speech capture and transcription are not included. The private version uses the open-source app Meetingly for that.
- The finder knows words and phrases, not meaning. An unusual way of asking can still lead to the wrong fact, said with confidence. `--embed` makes this rarer, but does not rule it out.
- **Questions with no answer are the main risk.** On the two newest sets 152 of 230 still got an answer that does not fit, and 10 of 230 with `--embed`; with other people's wordings it can be more. Read the suggestion before you say it.
- The limits of `--embed` fit bge-m3 and these facts. Another model or other facts need their own; see `fit.py`. `examples/meaning.json` also needs questions that your facts do not answer.
- Three questions in one message are less reliable, with and without `--embed`: in 12 such messages of the independent check, three got a fact that does not fit and two lost a question without a word about it.
- "And after that?" always gets the plans for the next releases, whatever came before.
- The check proves that a sentence comes from the approved facts. It cannot tell whether the facts are true, or whether they answer the question.
- The wording has not been judged by a person yet, in either language.
- The sets are synthetic, so these results do not predict accuracy in a real meeting.

## License

[MIT](LICENSE)
