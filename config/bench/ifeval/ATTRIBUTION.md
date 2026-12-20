# IFEval subset: attribution

`prompts.jsonl` in this folder is a subset of IFEval (Instruction-Following
Evaluation for Large Language Models).

- Source: <https://github.com/google-research/google-research/tree/master/instruction_following_eval>
  (file `data/input_data.jsonl`, downloaded from
  <https://raw.githubusercontent.com/google-research/google-research/master/instruction_following_eval/data/input_data.jsonl>
  on 2026-12-19).
- Pinned commit: `49a903f099d140bc4793760b115ded6cc2845e2b`, the head of
  the default branch (`master`) on 2026-12-19, looked up with `gh api`
  (committed 2026-12-17). The data file was last changed at
  `26d8ccdab6fec61b5c83ad6327ea8bda9e580288` (2024-06-11), so it is the same
  at the pinned commit. The checks of `instructions.py`, ported in
  `src/crisol/application/evals/ifeval_checks.py`, were read from `master`
  on the same day.
- Copyright The Google Research Authors.
- License: Apache License, Version 2.0. The full text is in
  `LICENSE-Apache-2.0.txt` in this folder (copied from the LICENSE file of
  the google-research repository). The data may be used only in compliance
  with that license; it is provided "AS IS", without warranties or
  conditions of any kind.
- Paper: Zhou, J., Lu, T., Mishra, S., Brahma, S., Basu, S., Luan, Y.,
  Zhou, D., Hou, L. "Instruction-Following Evaluation for Large Language
  Models", arXiv:2311.07911 (2023).

## Modifications

This is a subset of the 541 source prompts. No prompt text, instruction id
or argument was altered; whole lines were selected and copied unchanged.
The file is licensed to us and redistributed under the same Apache License.

## Selection rule

1. Keep the prompts whose instruction ids are all in this list of 20 ids
   (the ones checkable with plain string and regular-expression rules):
   `punctuation:no_comma`, `detectable_format:number_highlighted_sections`,
   `detectable_content:number_placeholders`, `combination:repeat_prompt`,
   `detectable_format:title`, `detectable_format:number_bullet_lists`,
   `detectable_format:multiple_sections`, `startend:quotation`,
   `keywords:existence`, `keywords:frequency`, `keywords:forbidden_words`,
   `keywords:letter_frequency`, `detectable_format:json_format`,
   `length_constraints:number_paragraphs`,
   `length_constraints:nth_paragraph_first_word`,
   `combination:two_responses`, `startend:end_checker`,
   `detectable_content:postscript`, `detectable_format:constrained_response`,
   `length_constraints:number_words`. This leaves 387 prompts.
2. Sort them by `key` and keep every 4th one, starting with the first
   (positions 0, 4, 8, ...). This gives 97 prompts.
