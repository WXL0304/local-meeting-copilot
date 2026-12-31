# First runs of search by meaning

Each file is the first run of a set that GPT wrote after the rule was committed. The files with questions name the model, its digest and the version of Ollama; the meetings were run right after them on the same computer. The rule was changed after each run except the last.

| Files | Rule committed as | Since then |
|---|---|---|
| `gpt_3_*`, `meetings_gpt_*` | b48f459 | for adjusting |
| `gpt_4_*`, `meetings_gpt_2_*` | 071b8c7 | for adjusting |
| `gpt_5_*`, `meetings_gpt_3_*` | cd61239 | for adjusting |
| `gpt_6_*`, `meetings_gpt_4_*` | aa54b46 | for adjusting |
| `gpt_7_*`, `meetings_gpt_5_*` | 92ff6d8 | not used for adjusting; five examples on refunds were added later, and every answer stays the same |

The two oldest runs of meetings were only saved with `--embed`. `*_words` is without a model, `*_bge-m3` with `--embed bge-m3`.
