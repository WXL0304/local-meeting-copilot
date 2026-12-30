# Changelog

## Unreleased

- `--embed bge-m3` finds the card by meaning with a local embedding model: 40 of 60 new questions instead of 20, with fewer wrong cards and more refusals. Without Ollama it searches by words and says so
- Without a question, `copilot.py` reads one on each line, so the cards are read only once
- The answer is the approved card, word for word. A language model changes the wording only with `--reword`, and then only with the words and numbers of the cards
- Search by words declines when the match is weak: 15 of 20 new questions with no answer card instead of 6, and it also finds fewer right cards
- When Ollama fails, the program explains why and goes on with words, also in the middle of a meeting. Vectors that cannot be used are refused
- Requests to Ollama ignore a proxy setting, so the cards and questions stay on this computer
- `evaluate.py --embed` compares words and meaning: ranking, answers, refusals and time. `--set final` is a new question set
- `suggest()` no longer takes `min_score`; each kind of search has its own limit
- 30 invented cards instead of 15, and two new question sets: one for adjusting, one kept for the final measurement
- The gate recognizes indirect questions and stays silent on more statements
- `evaluate.py --set dev` and `--set heldout`
- With `--model`, a local model finds the card by meaning: 43 of 45 questions instead of 39
- `evaluate.py --model` compares search by meaning with search by words, on 60 more questions

## 1.0.0 (2026-12-15)

- First public version
