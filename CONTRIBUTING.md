# Contributing

Bug reports and small fixes are welcome. Run `python -m unittest discover tests` before opening a pull request, and add a test for any behavior you change. Use invented data only. After changing `examples/facts.json` or `examples/concepts.json`, run `python finder.py`, and `python meaning.py bge-m3` if you use `--embed`. Do not read or tune on the held-out, sealed, `gpt_10` and `check_5` question sets, or on `meetings_gpt_8`.
