# Research: licenses and formats of IFEval, GSM8K and BFCL

Checked on 2026-12-19 by reading the primary sources (links below). Items
marked UNVERIFIED were not confirmed. This is a quotation of licenses, not
legal advice. This page only quotes the sources; the subsets copied from them
are in `config/bench/<set>/`, each with its own `ATTRIBUTION.md`.

**Summary:** nothing found stops copying a small subset of any of the three;
no file names an explicit exclusion.

| Set | Code license | Data license | Items in source | Format |
|---|---|---|---|---|
| IFEval | Apache-2.0 | Apache-2.0 (HF card) | 541 prompts | JSON lines |
| GSM8K | MIT | MIT | 1319 test problems | JSON lines |
| BFCL | Apache-2.0 | Apache-2.0 (HF card) | v4: 400 + 200 + 200 + 240 | JSON lines |

## 1. IFEval

- Source dir: https://github.com/google-research/google-research/tree/master/instruction_following_eval
- Repo license: https://raw.githubusercontent.com/google-research/google-research/master/LICENSE
  (Apache License 2.0). The `.py` headers say "Copyright 2026 The Google
  Research Authors", Apache 2.0 (an odd year, but as the files say).
- Data: https://raw.githubusercontent.com/google-research/google-research/master/instruction_following_eval/data/input_data.jsonl
  - 541 lines; fields `key`, `prompt`, `instruction_id_list`, `kwargs` (list
    of dicts). No per-file header; covered by the repo license and the HF card
    https://huggingface.co/datasets/google/IFEval (`license: apache-2.0`).
- No NOTICE file at the repo root (404). The README says "not an officially
  supported Google product".
- Paper: arXiv 2311.07911.

### Instruction ids (25) and use counts in the 541 prompts

Easy: simple rules, stdlib `re`/`json`/`string` only.

| Id | Uses |
|---|---|
| punctuation:no_comma | 66 |
| detectable_format:number_highlighted_sections | 48 |
| detectable_content:number_placeholders | 27 |
| combination:repeat_prompt | 41 |
| detectable_format:title | 37 |
| detectable_format:number_bullet_lists | 31 |
| detectable_format:multiple_sections | 14 |
| startend:quotation | 41 |
| keywords:existence | 39 |
| keywords:frequency | 42 |
| keywords:forbidden_words | 49 |
| keywords:letter_frequency | 33 |
| detectable_format:json_format | 17 |
| length_constraints:number_paragraphs | 27 |
| length_constraints:nth_paragraph_first_word | 12 |
| combination:two_responses | 24 |
| startend:end_checker | 26 |
| detectable_content:postscript | 26 |
| detectable_format:constrained_response | 10 |
| length_constraints:number_words | 52 |

`number_words`: `instructions_util.count_words` uses nltk
`RegexpTokenizer(r"\w+")`, which is pure regex and needs no punkt data, so
`re.findall(r"\w+")` is equivalent.

Hard: need a library or data.

| Id | Uses | Needs |
|---|---|---|
| language:response_language | 31 | langdetect |
| change_case:english_capital | 25 | langdetect |
| change_case:english_lowercase | 39 | langdetect |
| length_constraints:number_sentences | 52 | nltk punkt data |
| change_case:capital_word_frequency | 25 | nltk `word_tokenize` (punkt) |

### Original code and scoring

- Needs absl, langdetect, nltk, immutabledict (`requirements.txt`) and imports
  as `from instruction_following_eval import ...`. Some checkers use
  `random.sample` when kwargs are missing.
- `evaluation_lib.py`: strict = checker on the raw response; an empty response
  fails; a prompt passes only if all its instructions pass. Loose = checker on
  8 variants (response with first line removed, last line removed, both, and
  each with `*` stripped). The exact list of 8 is partly inferred: UNVERIFIED
  beyond the first part. Reported: prompt-level and instruction-level
  accuracy.

### Attribution

Apache-2.0 section 4: give a copy of the license, mark changed files, keep
notices. No NOTICE content exists. Cite arXiv 2311.07911.

### Open doubts

- Some prompts tell the model to summarise a Wikipedia page it cannot see.
- Adding langdetect or nltk is a new dependency and needs an ADR.

## 2. GSM8K

- Repo: https://github.com/openai/grade-school-math (README: "Status:
  Archive").
- Code and data license: https://raw.githubusercontent.com/openai/grade-school-math/master/LICENSE
  (MIT, Copyright (c) 2021 OpenAI). Only the first lines were read; the
  permission-notice clause is relied on from standard MIT wording.
- HF: https://huggingface.co/datasets/openai/gsm8k (front matter `license:
  mit`; "The GSM8K dataset is licensed under the MIT License").
- Test split: 1319 problems (verified in `test.jsonl` and HF `dataset_info`);
  train 7473.
- Data: https://raw.githubusercontent.com/openai/grade-school-math/master/grade_school_math/data/test.jsonl
- Format: fields `question`, `answer`. The answer is a worked solution with
  `<<...>>` calculator annotations; the last line is `#### 18`.
- Use the `main` config, not `socratic`.
- Reference extraction (`dataset.py`): `ANS_RE = r"#### (\-?[0-9\.\,]+)"`,
  first match with commas removed, else `"[invalid]"`; exact string match.
  Other harnesses use the last number in the text.
- Attribution: keep the copyright line and the permission notice. Cite arXiv
  2110.14168.

## 3. BFCL (Berkeley Function Calling Leaderboard)

- Repo: https://github.com/ShishirPatil/gorilla
  (`berkeley-function-call-leaderboard/`).
- License: https://raw.githubusercontent.com/ShishirPatil/gorilla/main/LICENSE
  (Apache 2.0).
- HF: https://huggingface.co/datasets/gorilla-llm/Berkeley-Function-Calling-Leaderboard
  (`license: apache-2.0`). Stale at v3: files `BFCL_v3_*.json`, release
  09/22/2024. Its README says not to use `load_dataset`; read the JSON lines.
- GitHub has v4 files `BFCL_v4_*.json` under `bfcl_eval/data` (pin a commit
  hash when copying); ground truth under `bfcl_eval/data/possible_answer`.
- AST checker: https://raw.githubusercontent.com/ShishirPatil/gorilla/main/berkeley-function-call-leaderboard/bfcl_eval/eval_checker/ast_eval/ast_checker.py

### Counts (v4, verified)

| Category | Items |
|---|---|
| simple_python | 400 |
| multiple | 200 |
| parallel | 200 |
| irrelevance | 240 |

Ground truth files have the same count as the question files for
simple_python, multiple and parallel.

### Format

- Question file, JSON lines: `{"id", "question": [[{"role","content"}]],
  "function": [{"name","description","parameters": {"type":"dict",
  "properties": {...}, "required": [...]}}]}`.
- Ground truth: `{"id", "ground_truth": [{"fn": {"arg": [acceptable
  values]}}]}`; `""` in the list means the argument is optional.
- Irrelevance has no ground truth: a pass means no function call.
- Types are Python-style, not JSON Schema. `parameters.type` is `"dict"` in
  all 400 simple_python items. Property types counted there: string 587,
  integer 371, array 81, float 64, boolean 48, dict 5, tuple 2, any 1.
  Conversion needed: dict to object, float to number, tuple to array, any to
  unconstrained.
- Function names may contain dots (for example `math.factorial`), which some
  APIs reject; the checker has a `convert_func_name` hook.

### AST check (`simple_function_checker`, as read)

- Name must match, else `wrong_func_name`.
- Required params present, else `missing_required`; unexpected params are
  errors.
- Wrong type is an error (int accepted for float; tuples compared as lists).
- Strings compared after `standardize_string` (lowercase, strip spaces and
  `,./-_*^`).
- Other values must be in the acceptable list.
- A final loop over ground-truth parameters the model omitted; only its first
  line was read (presumably allows omission when `""` is acceptable).
- `multiple_function_checker` and the parallel checkers wrap the simple
  checker; which one is used for multiple and parallel is UNVERIFIED.

### Attribution

Apache-2.0 section 4. A modification notice is needed because types are
converted. Cite the project BibTeX in the HF README.

### Open doubts

- v3 (HF) and v4 (GitHub) data may differ.
- UNVERIFIED whether BFCL has a NOTICE file or per-file headers.
- UNVERIFIED whether items contain third-party text (they look synthetic).

## 4. Decisions (user, 2026-12-19)

The user answered all four; Step 2 follows these.

1. IFEval checkers: our own rules for the simple string-rule ids only (the 20
   listed as easy, including `number_words` counted with `re.findall(r"\w+")`).
   Prompts that need `langdetect` or `nltk` are dropped. No new dependency. Strict
   scoring only.
2. GSM8K extraction rule: the prompt asks the model to end with `#### <number>`;
   the answer is that number, falling back to the last number in the text if the
   marker is missing.
3. BFCL: 30-50 items from `simple_python` and `multiple`, from the GitHub v4 files
   pinned to one commit hash. Types converted to JSON Schema (`dict` to `object`,
   `float` to `number`, `tuple` to `array`, `any` unconstrained) and marked as a
   modification. Dotted function names are escaped and mapped back.
4. The license summary is accepted.

Also decided: Step 2 pieces are built in parallel branches and merged.
