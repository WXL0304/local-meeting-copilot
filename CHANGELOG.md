# Changelog

## Unreleased

- `--embed bge-m3` also searches by meaning, with a local embedding model. On 489 new questions and messages written by GPT and by another Claude, right topics went from 183 to 211 of 228, wrong ones from 20 to 5, answers to questions that no fact answers from 130 to 8 of 181, and messages with two or three questions that lost one without a word from 47 to 10 of 80

- `meaning.py` turns the example questions into vectors once and keeps them in `local/`, bound to the version of the model. `examples/meaning.json` has about 4,900 more examples, `fit.py` shows how the limits were chosen
- Before every request to Ollama, the program checks where the model runs and which version it is. It ignores proxies and redirects, refuses models that run in the cloud, closes the connection at the end of a time limit, refuses replies over 8 MB, and explains every failure. A conversation goes on with the words alone
- With `--embed`, every question of one message is searched by meaning, and each gets its own fact, at most three. When one stays open, the answer adds "On the rest, let me check and come back to you today." The sentence can be changed in `facts.json` as `rest`; files without it still work. A polite phrase such as "How are you?" does not count as a question
- With `--embed`, a reply says in `search` whether search by meaning worked. A short question or "Really?" after two answers is about the last one
- `--model` has 60 seconds for the first try and 10 for each later one, also after a failure
- A local language model must reply with the label of exactly one card and nothing else but punctuation. Before, a label anywhere in its reply counted, even in "[none] not [price]". When the model names no card, a strong word match is no longer used instead
- Version 1 no longer lets a model word an answer. Its output is the same as before; `removed` is always empty
- `--cards` explains what is wrong with a file of cards. The id of a card must be small letters, digits and single hyphens, so `Price_1` is refused now. A card with a banned phrase is refused too; before, only the sentence was left out
- `evaluate.py` counts every outcome by itself, explains wrong options, keeps every answer with `--save`, and reads any meetings with `--script`. "Both answered" now needs an answer; asking back about both topics no longer counts. In meetings, "declined" now only counts "let me check"; asking back and silence are counted apart
- Question sets by GPT: `gpt_1` to `gpt_9` and `meetings_gpt` to `meetings_gpt_7` for adjusting, `gpt_10` and `meetings_gpt_8` for the final measurement. By another Claude that audits the project: `check` and `check_2` to `check_4` for adjusting, `check_5` for the final measurement. `evaluate.py` also measures messages with two or three questions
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
