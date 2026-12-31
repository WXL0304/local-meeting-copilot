# Changelog

## Unreleased

- `--embed bge-m3` also searches by meaning, with a local embedding model, and declines most questions without an answer. On 180 new questions and four new meetings written by GPT: 6 of 60 questions without an answer still got one, against 32; right answers stayed at 110 of 120
- `meaning.py` turns the example questions into vectors once and keeps them in `local/`, bound to the version of the model. `examples/meaning.json` has 1,030 more examples, `fit.py` shows how the limits were chosen
- Before every request to Ollama, the program checks where the model runs and which version it is. It ignores proxies and redirects, refuses models that run in the cloud, closes the connection at the end of a time limit, and explains every failure. A conversation goes on with the words alone
- A local language model must reply with the label of exactly one card. Before, a label anywhere in its reply counted, even in "[none] not [price]". When the model names no card, a strong word match is no longer used instead
- Version 1 no longer lets a model word an answer. Its output is the same as before; `removed` is always empty
- `--cards` explains what is wrong with a file of cards. The id of a card must be small letters, digits and single hyphens, so `Price_1` is refused now
- `evaluate.py` counts every outcome by itself, explains wrong options, and keeps every answer with `--save`. "Both answered" now needs an answer; asking back about both topics no longer counts
- Question sets by GPT: `gpt_1` and `gpt_2` for adjusting, `gpt_3` and `meetings_gpt` for the final measurement
- The tests also run on Windows and macOS, with Python 3.10 and 3.13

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
