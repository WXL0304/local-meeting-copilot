# First runs of search by meaning

Each file is the first run of a set written after the rule was committed: `gpt_*` and `meetings_gpt_*` by GPT, `check_*` by another Claude that audits this project. The files with questions name the model, its digest and the version of Ollama; the meetings were run right after them on the same computer. The rule was changed after each run except the last.

| Files | Rule committed as | Since then |
|---|---|---|
| `gpt_3_*`, `meetings_gpt_*` | b48f459 | for adjusting |
| `gpt_4_*`, `meetings_gpt_2_*` | 071b8c7 | for adjusting |
| `gpt_5_*`, `meetings_gpt_3_*` | cd61239 | for adjusting |
| `gpt_6_*`, `meetings_gpt_4_*` | aa54b46 | for adjusting |
| `gpt_7_*`, `meetings_gpt_5_*` | 92ff6d8 | for adjusting |
| `gpt_8_*`, `meetings_gpt_6_*` | c34d18b | for adjusting |
| `check_2_*` | c34d18b | for adjusting |
| `check_3_*` | 4a8545a | for adjusting |
| `check_4_*` | 88ec812 | for adjusting |
| `gpt_9_*`, `meetings_gpt_7_*` | 88ec812 | for adjusting; missed the goals |
| `gpt_10_*`, `meetings_gpt_8_*` | 04facaf | not used for adjusting |
| `check_5_*` | 04facaf | not used for adjusting |

The two oldest runs of meetings were only saved with `--embed`. `*_words` is without a model, `*_bge-m3` with `--embed bge-m3`.
