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

## Limits

- Speech capture and transcription are not included. The private version uses the open-source app Meetingly for that.
- BM25 matches words, not meaning. More phrasings per card help; embeddings are the next thing to test.
- The guard checks numbers and phrases. It cannot tell whether a sentence without numbers is true.
- The set is small and synthetic, so these results do not predict accuracy in a real meeting.

## License

[MIT](LICENSE)
