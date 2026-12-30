# Changelog

## Unreleased

- `evaluate.py --embed` compares ranking by words, by a local embedding model, and by both. It only measures; the answers are unchanged
- 30 invented cards instead of 15, and two new question sets: one for adjusting, one kept for the final measurement
- The gate recognizes indirect questions and stays silent on more statements
- `evaluate.py --set dev` and `--set heldout`
- With `--model`, a local model finds the card by meaning: 43 of 45 questions instead of 39
- `evaluate.py --model` compares search by meaning with search by words, on 60 more questions

## 1.0.0 (2026-12-15)

- First public version
