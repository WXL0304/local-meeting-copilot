# Changelog

## Unreleased

- `--embed bge-m3` finds the card by meaning with a local embedding model. On 60 new questions written by GPT: 46 right and 3 wrong cards, instead of 24 and 34. Without Ollama it searches by words and says so
- Without a question, `copilot.py` reads one on each line, so the cards are read only once
- The answer is always the approved card, word for word. A model no longer changes the wording, so `ask_model()` and `guard()` are gone; banned phrases are now looked for in the file of cards
- A language model must name exactly one card. Any other reply, including "none", means "let me check"; a strong word match no longer overrides it
- Search by words declines when the match is weak: 25 of 40 new questions with no answer card instead of 9, and it also finds fewer right cards
- When Ollama fails, the program explains why and goes on with words, also in the middle of a meeting. Vectors that cannot be used are refused
- Requests to Ollama use no proxy and follow no redirect, and models that run in the cloud are refused
- The file of cards is checked before the first question
- `evaluate.py --embed` compares words and meaning: ranking, answers, refusals and time. `--set final` and `--set dev2` are new question sets
- `suggest()` no longer takes `min_score` and no longer returns `removed`
- 30 invented cards instead of 15, and two new question sets: one for adjusting, one kept for the final measurement
- The gate recognizes indirect questions and stays silent on more statements
- `evaluate.py --set dev` and `--set heldout`
- With `--model`, a local model finds the card by meaning: 43 of 45 questions instead of 39
- `evaluate.py --model` compares search by meaning with search by words, on 60 more questions

## 1.0.0 (2026-12-15)

- First public version
