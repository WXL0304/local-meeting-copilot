# First runs of search by meaning

Each file is the first run of a set that GPT wrote after the rule was committed. The files with questions name the model, its digest and the version of Ollama. The program was changed after each run except the last, so only the last one describes this version.

| Files | Rule committed as | Since then |
|---|---|---|
| `gpt_3_*`, `meetings_gpt_*` | b48f459 | for adjusting |
| `gpt_4_*`, `meetings_gpt_2_*` | 071b8c7 | for adjusting |
| `gpt_5_*`, `meetings_gpt_3_*` | cd61239 | not used for anything else |

The older meetings were only saved with `--embed`. `*_words` is without a model, `*_bge-m3` with `--embed bge-m3`.
