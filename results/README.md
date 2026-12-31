# First runs of search by meaning

Each file is the first run of a set that GPT wrote after the rule was committed. The files with questions name the model, its digest and the version of Ollama. The rule was changed after each run except the last. After the last run only small things were changed.

| Files | Rule committed as | Since then |
|---|---|---|
| `gpt_3_*`, `meetings_gpt_*` | b48f459 | for adjusting |
| `gpt_4_*`, `meetings_gpt_2_*` | 071b8c7 | for adjusting |
| `gpt_5_*`, `meetings_gpt_3_*` | cd61239 | not used for adjusting, but see the main README on small changes after it |

The older meetings were only saved with `--embed`. `*_words` is without a model, `*_bge-m3` with `--embed bge-m3`.
