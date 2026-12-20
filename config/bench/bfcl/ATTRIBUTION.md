# Attribution: BFCL-derived tool items

`items.jsonl` holds 40 items derived from the Berkeley Function Calling
Leaderboard (BFCL), version 4 data.

- Source: https://github.com/ShishirPatil/gorilla
  (`berkeley-function-call-leaderboard/bfcl_eval/data/`)
- Pinned commit: `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8`
- Files used at that commit: `BFCL_v4_simple_python.json`,
  `BFCL_v4_multiple.json` and `possible_answer/` of the same names.
- Authors: the Berkeley Function Calling Leaderboard authors (Fanjia Yan,
  Huanzhi Mao, Charlie Cheng-Jie Ji, Tianjun Zhang, Shishir G. Patil,
  Ion Stoica, Joseph E. Gonzalez), UC Berkeley.
- License: Apache License 2.0. The full text from the repository at the
  pinned commit is in `LICENSE-Apache-2.0.txt`.
- Downloaded: 2026-12-19.

## Modifications (Apache 2.0, section 4b)

This is a modified subset, not the original data.

- Subset: 40 of the 600 items in the two files, chosen by the rule below.
- Selection rule: for each file, keep the items that (a) are one user
  message, (b) have no parameter of type `dict` or `any` (at any depth), and
  (c) whose first accepted answer passes the checker in
  `src/crisol/application/evals/bfcl.py`. Then take the item at position
  `floor(i * N / n)` for `i` in `0..n-1`, where `N` is the number of kept
  items and `n` is 25 for `simple_python` and 15 for `multiple`.
- Type conversion to JSON Schema: `dict` to `object`, `float` to `number`,
  `tuple` to `array`, nested types converted the same way. The non-standard
  `optional` keys were dropped. Each tool is wrapped as an OpenAI-format
  function tool.
- Stored fields: `id`, `prompt` (the user message), `tools`, and `expected`
  (the accepted values per parameter from `possible_answer`; `""` marks an
  optional parameter).
- Function names with dots are sent with `.` replaced by `__dot__` and
  mapped back when checking. The stored names keep the dots.

## Citation

```bibtex
@misc{berkeley-function-calling-leaderboard,
  title={Berkeley Function Calling Leaderboard},
  author={Fanjia Yan and Huanzhi Mao and Charlie Cheng-Jie Ji and Tianjun Zhang and Shishir G. Patil and Ion Stoica and Joseph E. Gonzalez},
  howpublished={\url{https://gorilla.cs.berkeley.edu/blogs/8_berkeley_function_calling_leaderboard.html}},
  year={2024},
}
```
