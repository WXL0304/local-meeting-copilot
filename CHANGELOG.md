# Changelog

## Unreleased

- `--embed bge-m3` searches by meaning when the words leave the finder unsure, with a local embedding model. On 90 new questions written by GPT: 83 right and 2 wrong, against 79 and 6
- `evaluate.py` explains wrong options instead of ignoring them
- `meaning.py` reads the example questions once and keeps their vectors in `local/`
- Requests to Ollama ignore proxies and redirects, refuse models that run in the cloud, and explain every failure. A conversation goes on with the words alone
- A local language model must reply with the label of exactly one card. Before, a label anywhere in its reply counted, even in "[none] not [price]". When the model names no card, a strong word match is no longer used instead
- Version 1 no longer lets a model word an answer, and its output has no `removed` field any more
- `--cards` explains what is wrong with a file of cards. The id of a card must be small letters, digits and single hyphens, so `Price_1` is refused now
- Two question sets written by GPT, `gpt_1` for adjusting and `gpt_2` for the final measurement

## 2.0.0 (2026-12-30)

- Answers are composed from approved facts and phrase blocks, in English and Chinese. No language model writes any part of them
- `facts.json`: 60 facts from the 30 cards, each with a key that is never split, sentence patterns and example questions
- `finder.py`: finds the fact without a language model, 83 of 90 questions of a new sealed set instead of 33
- Follow-ups, two questions at once, repeats, and a question back when it is not clear what was meant
- Every sentence is checked against the fact bank. The old check let through 11 of 12 wrong sentences written to test it
- Nine simulated meetings, `evaluate.py --meetings`: 91 of 103 and 46 of 52 right answers in the first runs, against 35 and 12 for version 1
- `python copilot.py` without a question starts a conversation. `--v1` gives the old behavior, and `--model` now only helps to find the topic

### Before that

- 30 invented cards instead of 15, and two new question sets: one for adjusting, one kept for the final measurement
- The gate recognizes indirect questions and stays silent on more statements
- `evaluate.py --set dev` and `--set heldout`
- With `--model`, a local model finds the card by meaning: 43 of 45 questions instead of 39
- `evaluate.py --model` compares search by meaning with search by words, on 60 more questions

## 1.0.0 (2026-12-15)

- First public version
