# Local meeting copilot

![Local meeting copilot, with its real terminal output](docs/cover.png)

**[Case study](https://wxl0304.github.io/ai-skills-hub/projects/local-meeting-copilot/)** · **[39-second demo](https://wxl0304.github.io/ai-skills-hub/projects/#tour)**

Takes a typed question, suggests an approved answer, and stays quiet when it has no support for one. It needs no cloud service. Live audio and transcription are not part of this public version.

This is a small, independent rewrite of a private tool, built with Claude. All cards and questions here are invented.

## Problem

In a live call, often in a second language, a detailed question needs a correct answer within seconds. A general AI model answers fast but can make up a price or a promise, and cloud tools send the conversation elsewhere.

## Quick start

Python 3.10 or later, no packages to install.

```
git clone https://github.com/WXL0304/local-meeting-copilot.git
cd local-meeting-copilot
python copilot.py "How much is the pilot?"
python evaluate.py
python -m unittest discover tests
```

The first command prints:

```
{
  "action": "answer",
  "text": "The pilot costs 450 dollars a month, with no setup fee.",
  "cards": [
    "price",
    "pilot",
    "locations"
  ],
  "search": "words"
}
```

Better, with [Ollama](https://ollama.com) running on the same computer. A small embedding model (1.2 GB) then finds the card by meaning:

```
ollama pull bge-m3
python copilot.py "What if we want to stop after two months?" --embed bge-m3
```

For a whole meeting, leave the question out. The cards are read once, and each line you type is answered in a fraction of a second:

```
python copilot.py --embed bge-m3
```

If Ollama stops, does not have the model or takes too long (10 seconds for `--embed`, 30 for `--model`), the program says so and searches by words. The next question starts getting the model ready again in the background, so the meeting does not wait. "search" in each answer says which way was used. A larger language model finds more right cards, but needs a fast computer: `--model qwen2.5:7b`.

## How it works

Before the first question, the file of cards is checked: every field, repeated ids and banned phrases. Then:

1. **Gate.** Statements are ignored. Only questions continue, including indirect ones such as "I was wondering whether...".
2. **Retrieve.** BM25 ranks 30 short answer cards by words. With `--embed`, a local embedding model ranks them by meaning. With `--model`, a local language model names the card instead; any reply that is not exactly one card counts as no card.
3. **Answer or decline.** If the best card is not close enough, it suggests a polite "let me check". With `--embed` it must also be clearly closer than the next card. The limits were chosen on `questions_dev.json` and `questions_dev2.json`.
4. **Show the card.** The answer is always the text of an approved card, word for word. A model only chooses the card, so it cannot invent a price or a promise. It can still choose the wrong card.
5. **Stay local.** Requests go only to Ollama on this computer. Proxies and redirects are not used, and a model that Ollama would run in the cloud is refused.

## Test results

**What the program shows, 30 December 2026.** `questions_final.json` has 60 questions, and 40 with no answer card, half of them close to the subject. GPT wrote it, not the author of the program, after the search and its limits were finished; the program then ran once on it. Ollama 0.40.26 on a two-core cloud computer without a graphics card, bge-m3 (ID 790764642607). Repeat with `python evaluate.py --set final --embed bge-m3`, or `--model qwen2.5:7b`.

| Final questions | Before, words | Now, words | Now, `--embed bge-m3` | Now, `--model qwen2.5:7b` |
|---|---|---|---|---|
| Right card | 24 of 60 | 18 of 60 | 46 of 60 | 49 of 60 |
| Wrong card | 34 of 60 | 11 of 60 | 3 of 60 | 2 of 60 |
| "Let me check", although a card has the answer | 2 of 60 | 31 of 60 | 11 of 60 | 9 of 60 |
| Declined, no answer card, about tours or the software | 0 of 20 | 7 of 20 | 11 of 20 | 17 of 20 |
| Declined, no answer card, about something else | 9 of 20 | 18 of 20 | 20 of 20 | 20 of 20 |

| Older set, shorter and more casual (`questions_heldout.json`) | Before, words | Now, words | Now, `--embed bge-m3` | Now, `--model qwen2.5:7b` |
|---|---|---|---|---|
| Right card | 19 of 90 | 14 of 90 | 30 of 90 | 62 of 90 |
| Wrong card | 61 of 90 | 30 of 90 | 5 of 90 | 8 of 90 |
| "Let me check", although a card has the answer | 10 of 90 | 46 of 90 | 55 of 90 | 20 of 90 |
| Declined questions with no answer card | 5 of 20 | 13 of 20 | 15 of 20 | 20 of 20 |

The program is careful on purpose: a missing suggestion costs less than a wrong one. With casual wording the embedding model declines most questions: asking it to be clearly closer than the next card lowered the wrong cards on the older set from 17 to 5, and the right ones from 41 to 30.

**The main risk:** a question about your business that no card answers. With `--embed`, 9 of 20 of these still got a card, often about a similar subject. Read the suggestion before you say it.

| Seconds on that computer | bge-m3 | qwen2.5:7b |
|---|---|---|
| One question, median | 0.19 | 4.5 |
| 95 of 100 within, and the slowest | 0.24, 0.28 | not measured, 6.07 |
| Getting ready at the start | 9 to 12 | 4 when Ollama has it loaded, more than 30 the first time |

The language model needs about 5 GB of memory, and without a graphics card it is too slow for a live call. Its times are from 20 questions of `questions_dev.json`.

Ranking alone, right card first on the final questions: meaning 52 of 60, words 24, both merged by reciprocal rank 35. Merging was worse than meaning alone on every set, so it is not used.

**Earlier results, 22 December 2026**, of the previous version, with the 30 cards and the question files in `examples/`. The program has changed since, so these commands give other numbers today.

**The fairest numbers of that version.** 90 conversational questions, 20 questions with no answer card and 20 statements, kept apart for the final measurement. Claude wrote them, not the local model under test. Repeat with `python evaluate.py --set heldout --model qwen2.5:7b`.

| Check | Words only | With a local 7B model |
|---|---|---|
| Right card | 19 of 90 | 63 of 90 |
| Declined questions with no answer card | 5 of 20 | 16 of 20 |

| Question gate, no model used | Before | Now |
|---|---|---|
| Recognized a question | 107 of 110 | 110 of 110 |
| The same questions with the question mark removed | 73 of 110 | 67 of 110 |
| Stayed silent on statements | 8 of 20 | 19 of 20 |

The first run gave 64 of 90. One over-broad keyword was then removed from a card because an existing test failed, and the result became 63. The same author wrote the cards, the questions and the new gate, so real calls may be harder.

**Earlier, easier sets**, repeated with 30 cards. Their wording stays close to the cards, so they overstate the result:

| Check | Words only | With a local 7B model |
|---|---|---|
| Right card, 45 written questions | 38 | 45 |
| Right card, 60 questions generated by the same local model | 45 | 57 |
| Declined questions with no answer card | 3 of 5 | 5 of 5 |

`questions_dev.json` holds 60 more questions for adjusting the program (53 of 60 with the model). Please do not adjust anything on the held-out set.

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
- Without a question mark, 4 to 5 in 10 questions are missed. Speech recognition often leaves the mark out.
- BM25 matches words, not meaning. It declines about half of the questions that have a card; use `--embed` where you can.
- The limit for "close enough" fits bge-m3 and these cards. Another model or other cards need their own, chosen on questions that are not used for the final measurement.
- Ollama keeps the model in memory for an hour after the last question. `ollama stop bge-m3` or `ollama stop qwen2.5:7b` frees it.
- The sets are synthetic, so these results do not predict accuracy in a real meeting.

## License

[MIT](LICENSE)
