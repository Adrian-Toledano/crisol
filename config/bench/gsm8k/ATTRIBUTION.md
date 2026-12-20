# GSM8K sample: attribution

This directory holds a subset of the GSM8K test set (Grade School Math 8K)
published by OpenAI.

- Source: https://github.com/openai/grade-school-math, file
  https://raw.githubusercontent.com/openai/grade-school-math/master/grade_school_math/data/test.jsonl
- License: MIT. The full text is in `LICENSE-MIT.txt`.
- Downloaded: 2026-12-19.
- Pinned commit: `3101c7d5072418e28b9008a6636bde82a006892c`, the head of the
  default branch (`master`) on 2026-12-19, looked up with `gh api`
  (committed 2021-11-19). The test file was last changed at
  `b0bb162abedc65e1fdd8e93ed090fd7598ee68bc` (2021-10-28), so it is the same
  at the pinned commit.
- Citation: Cobbe et al., "Training Verifiers to Solve Math Word Problems",
  arXiv 2110.14168.

Copyright (c) 2021 OpenAI

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

## Modification notice

`problems.jsonl` is a subset of 50 of the 1319 test problems. The problems are
unaltered: `question` and `answer` (with the worked solution) are exactly as in
the source. Only the `id` field was added (`gsm8k-` plus the zero-based line
index in the source file).

## Selection rule

The problems at zero-based index 0, 26, 52, ... (every 26th), up to index 1274,
which gives 50 problems. No other filter was applied.
