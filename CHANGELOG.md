# Changelog

## 2.0.0 (unreleased)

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
