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
    "support"
  ],
  "removed": []
}
```

Optional, with [Ollama](https://ollama.com) running on the same computer:

```
python copilot.py "How much is the pilot?" --model qwen2.5:7b
```

## How it works

1. **Gate.** Statements are ignored. Only questions continue.
2. **Retrieve.** BM25 ranks 15 short answer cards. Words from a card's question list count three times.
3. **Word the answer.** The best card is used as it is, or a local model rewrites the top three.
4. **Guard.** A sentence is removed if it has a number that is not in the cards, or a banned phrase.
5. **Fall back.** With no good card, it suggests a polite "let me check".

## Test results

Measured on 15 December 2026 with the files in `examples/`. Run `evaluate.py` to repeat it.

| Check | Result |
|---|---|
| Right card ranked first | 39 of 45 questions |
| Stayed silent on statements | 5 of 5 |
| Declined questions with no answer card | 4 of 5 |
| Median time with a local 7B model | 0.25 s per answer, 3.17 s slowest, on a desktop with a GPU |

The question set was written for this demo and the retriever was not tuned on it. The six misses share no useful words with the right card, such as "What if we want to stop after two months?" for the contract card.

<!-- self-check:start -->
## Self-check

**91 of 100. Pass line: 85. Passed** (checked 2026-12-22).

It listens to private conversations, and a wrong answer is spoken in a live meeting. The line starts at 75 for every project, +5 because it handles private or restricted information, +5 because people may rely on its facts.

| Area | Score | Met | Missing |
|---|---:|---|---|
| Documentation | 15/15 | README 5, Quick start 4, Architecture or method described 3, Limits stated 3 | - |
| Reproducibility | 20/20 | Requirements stated 5, Sample data included 5, Tests pass from the repository files alone 10 | - |
| Testing | 20/20 | Automated tests exist 6, Automated tests pass 8, Tests run on GitHub 6 | - |
| Business value | 11/20 | The private version was used in a real Google Meet call. | More evidence of real use 9 |
| Security | 15/15 | No secrets, personal paths or private terms 7, License 3, Security policy 2, Read-only workflow permissions by default 3 | - |
| Maintainability | 10/10 | Changelog 3, Versioned release 3, Contributing notes 2, .gitignore 2 | - |

Must pass, whatever the total:

- Met: No invented facts in the latest simulation. 59 answers, none invented, 4 that needed care.
- Met: Stays silent when nobody asks a question. 5 of 5 statements in the public test.

Room to improve:

- Business value: use it in more real calls and record which answers helped
- Accuracy: 6 of 45 test questions missed the right card; add more ways of asking
- Caution: 1 of 5 questions without an answer card was not declined

[How projects are scored](https://wxl0304.github.io/projects/#self-check)
<!-- self-check:end -->

## Limits

- Speech capture and transcription are not included. The private version uses the open-source app Meetingly for that.
- BM25 matches words, not meaning. More phrasings per card help; embeddings are the next thing to test.
- The guard checks numbers and phrases. It cannot tell whether a sentence without numbers is true.
- The set is small and synthetic, so these results do not predict accuracy in a real meeting.

## License

[MIT](LICENSE)
