# Walkthrough: `crisol bench eval` (Phase 6, Step 2, checkpoint B)

Commits `main..HEAD` on `phase-6b` (`git log main..HEAD`). After this,
`crisol bench eval` scores a model on three small suites (instruction
following, grade-school math, tool selection), writes its own CSV, and can
report and compare runs. Only one real entry was run (see the end).

## The big picture

```mermaid
flowchart LR
    cli["entrypoints/cli<br/>bench_eval, _report, _compare"] --> runner
    subgraph app ["application/evals"]
        runner["runner.py<br/>EvalRunner"]
        ifeval["ifeval.py + ifeval_checks.py"]
        gsm["gsm8k.py"]
        bfcl["bfcl.py"]
        csv["results_csv.py"]
        report["report.py"]
        compare["compare.py"]
    end
    runner --> ifeval
    runner --> gsm
    runner --> bfcl
    runner -->|ChatRequest| provider["LLMProvider<br/>(openai_compat / fake)"]
    cli --> csv
    cli --> report --> compare
    items["config/bench/*<br/>ifeval, gsm8k, bfcl"] --> cli
    domain["domain/evals.py<br/>EvalItem, EvalResult"] -.-> app
```

Layers touched: `domain` (eval types, tool fields in `chat.py`),
`application/evals` (all scoring logic), `infrastructure/openai_compat` and
`fakes` (tool calls), `entrypoints/cli` (three new modules, `bench.py`
split), and data under `config/bench/`.

## Reading order

1. [domain/evals.py](../../src/crisol/domain/evals.py): `EvalItem`,
   `EvalResult` (note `run_id`).
2. [domain/chat.py](../../src/crisol/domain/chat.py): `ChatRequest.tools`,
   `ChatRequest.cache_prompt`, `ToolCall`, `ChatResult.tool_calls`.
3. [runner.py](../../src/crisol/application/evals/runner.py): `EvalRunner`,
   then `score`, `mark_truncated`, `score_bfcl`.
4. The checkers: [ifeval_checks.py](../../src/crisol/application/evals/ifeval_checks.py)
   (`CHECKERS`, `check_ifeval`), [gsm8k.py](../../src/crisol/application/evals/gsm8k.py)
   (`extract_answer`, `check_gsm8k`), [bfcl.py](../../src/crisol/application/evals/bfcl.py)
   (`check_bfcl`, `escape_name`).
5. [results_csv.py](../../src/crisol/application/evals/results_csv.py):
   `append_eval_results`, `read_eval_results`, `check_header`.
6. [report.py](../../src/crisol/application/evals/report.py)
   (`build_eval_report`, `split_runs`) and
   [compare.py](../../src/crisol/application/evals/compare.py)
   (`compare_paired`, `sign_test_p`).
7. [_wire.py](../../src/crisol/infrastructure/openai_compat/_wire.py) and
   [_stream.py](../../src/crisol/infrastructure/openai_compat/_stream.py)
   (`join_tool_fragments`): tools in, tool calls out.
8. CLI: [bench_eval.py](../../src/crisol/entrypoints/cli/bench_eval.py)
   (`eval_command`, `run_eval`; item loading and progress printing later moved to `eval_items.py` and `eval_progress.py`), then `bench_eval_report.py` and
   `bench_eval_compare.py`. `bench_models.py` is `bench.py` code moved out.
9. Data and sources: `config/bench/`, `docs/research/phase-6-eval-sources.md`,
   `NOTICE`, ADR-0033.

Tests mirror this under `tests/unit/application/evals/`,
`tests/unit/entrypoints/cli/test_bench_eval*.py` and
`tests/contracts/test_llm_provider.py`.

## Decisions worth understanding

- **Own checkers for 20 IFEval ids.** Upstream IFEval uses nltk and
  langdetect for some rules. Crisol ports 20 rules into its own code, listed
  in `CHECKERS`, and the prompt subset in `config/bench/ifeval/` is the
  part they cover (see `docs/research/phase-6-eval-sources.md`). Licence and pinned upstream commits are in
  `ATTRIBUTION.md` and the research page.
- **GSM8K answer is the last `#### N`.** The prompt asks for that marker
  (`prompt_for`); `extract_answer` falls back to the last number in the text.
  The score is an integer comparison, not text matching.
- **BFCL is a subset with `__dot__` escaping.** Function names with dots are
  sent with the dot escaped (the exact reason was not tested against a
  server; the escape is a precaution), so `escape_name` swaps `.` for
  `__dot__` when sending and `unescape_name` restores it when checking.
  Only `simple_python` and `multiple` are copied; the rules are a port of the
  original, not the full harness.
- **A separate `eval.csv` with a `run_id` column.** Eval rows do not fit the
  bench CSV. `run_id` (the run's start time) is what tells one
  `bench eval` entry from the next; `report.split_runs` groups by it.
  Appends are one write; a file with a foreign header is refused.
- **Exact sign test for paired compare.** `compare_paired` matches items by
  id and counts items where only one side passed; `sign_test_p` is the exact
  two-sided test. "Distinguishable" is decided by that p-value alone, not by
  whether the Wilson ranges overlap (commit `5e2949b`).
- **Truncated marker.** A reply cut by the token limit is scored as usual but
  its detail starts with `truncated: ` (`mark_truncated`), so a failure from
  a short budget is visible.
- **`cache_prompt` off for evals.** The runner sends `cache_prompt=False`
  (sent on the wire only when False) so earlier items cannot change later
  ones.
- **Tool calls in `ChatRequest` / `ChatResult`.** `tools` holds one JSON text
  per schema; streamed fragments are merged by `join_tool_fragments`. The
  fake provider and the contract tests cover both providers.
- **Parallel pieces built in worktrees.** The checkers, GSM8K, BFCL, the
  provider tool support and the paired comparison were written in separate
  worktrees and joined by the `merge: worktree-agent-*` commits, then the
  CLI was built on top. Hence the many small commits per module.

## Things to find in the code

- Which function decides that `--suite bfcl` needs `llama-server --jinja`,
  and what does it print? (`note_jinja` in `bench_eval.py`.)
- What happens when the CSV header is an older or unknown version?
  (`check_header`, `migrate_header`.)
- Where is the "latest run per model and preset" chosen for the report?
  (`latest_runs`, `find_base` in `report.py`.)
- Which test would fail if `sign_test_p` counted ties?
- Where does a model reply with two tool calls get merged from fragments,
  and what happens to malformed arguments?

## Not verified against a real server

The full real eval run was deferred: with thinking on, one entry takes 30 to
60 minutes or more (backlog, "Run the full real eval"). Only one entry,
`qwen3-1.7b-q8_0` with thinking on, was run. The default-model table in
`docs/runtime.md` is therefore not filled from a full run. Whether tool
calls round-trip through a real llama-server with `--jinja` is unverified
here beyond what that one entry showed. The `slow` test `tests/integration/test_live_eval.py` is skipped
by `make check` and CI. Two other gaps are in the backlog: no per-item
progress line, and no running count when a run is stopped halfway.
