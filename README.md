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
  "removed": []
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

If Ollama stops, takes more than 10 seconds for a question or does not have the model, the program says so and searches by words instead. A larger language model finds more right cards, but needs a fast computer: `--model qwen2.5:7b`.

## How it works

1. **Gate.** Statements are ignored. Only questions continue, including indirect ones such as "I was wondering whether...".
2. **Retrieve.** BM25 ranks 30 short answer cards by words. With `--embed`, a local embedding model ranks them by meaning. With `--model`, a local language model names the card, and a strong word match is the backup.
3. **Answer or decline.** If the best card is not close enough, it suggests a polite "let me check". The limits were chosen on `questions_dev.json`.
4. **Show the card.** The answer is the text of the approved card, word for word, so nothing in it is invented. It can still be the wrong card.
5. **Guard, for `--model` with `--reword` only.** The model may then change the wording. If any sentence has a number or a word that is not in the cards, or a banned phrase, the card itself is shown.

## Test results

**What the program shows, 30 December 2026.** `questions_final.json` was written after the search and its limits were finished: 60 questions, and 20 with no answer card. Claude wrote it after seeing the cards and the earlier sets; one question, "How big is your company?", is also in an earlier set. `questions_heldout.json` is the older set of 90 and 20. Ollama 0.40.26 on a two-core cloud computer without a graphics card, with bge-m3 (ID 790764642607). Repeat with `python evaluate.py --set final --embed bge-m3`, or `--model qwen2.5:7b`.

| New questions | Before, words | Now, words | Now, `--embed bge-m3` | Now, `--model qwen2.5:7b` |
|---|---|---|---|---|
| Right card | 20 of 60 | 15 of 60 | 40 of 60 | 51 of 60 |
| Wrong card | 34 of 60 | 12 of 60 | 14 of 60 | 4 of 60 |
| "Let me check", although a card has the answer | 6 of 60 | 33 of 60 | 6 of 60 | 5 of 60 |
| Declined questions with no answer card | 6 of 20 | 15 of 20 | 14 of 20 | 17 of 20 |
| Seconds for a question, median | under 0.01 | under 0.01 | 0.15 | 4.9 |

| Older set of 90 | Before, words | Now, words | Now, `--embed bge-m3` |
|---|---|---|---|
| Right card | 19 of 90 | 14 of 90 | 41 of 90 |
| Wrong card | 61 of 90 | 30 of 90 | 17 of 90 |
| "Let me check", although a card has the answer | 10 of 90 | 46 of 90 | 32 of 90 |
| Declined questions with no answer card | 5 of 20 | 13 of 20 | 11 of 20 |

The language model is the most accurate and needs about 5 GB of memory; without a graphics card it is too slow for a live call. The small embedding model answers at once, but shows a wrong card for about 1 in 4 or 5 questions, and an answer to 6 to 9 of 20 questions that have none. Read the suggestion before you say it.

With bge-m3, 95 of 100 questions took 0.21 seconds or less and the slowest 0.34. Reading the 30 cards at the start took 8 to 12 seconds. The 4.9 seconds were measured on 20 questions of `questions_dev.json`.

Ranking alone, right card first: meaning 57 of 90 on `questions_heldout.json`, words 19, both merged by reciprocal rank 40. Merging was worse than meaning alone on every set, so it is not used.

**Earlier results, 22 December 2026**, with the 30 cards and the question files in `examples/`. Words only now declines more often, so its numbers there are different today.

**The fairest numbers are these.** 90 conversational questions, 20 questions with no answer card and 20 statements, kept apart for the final measurement. Claude wrote them, not the local model under test. Repeat with `python evaluate.py --set heldout --model qwen2.5:7b`.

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
- Without a question mark, about 4 in 10 questions are missed. Speech recognition often leaves the mark out.
- BM25 matches words, not meaning. It declines about half of the questions that have a card; use `--embed` where you can.
- The limit for "close enough" fits bge-m3 and these cards. Another model or other cards need their own, chosen on questions that are not used for the final measurement.
- With `--reword`, the guard cannot see a changed meaning made from the words of the cards, such as a missing "not".
- The sets are synthetic, so these results do not predict accuracy in a real meeting.

## License

[MIT](LICENSE)
