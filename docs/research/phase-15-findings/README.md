# Phase 15 findings template

Links point at the code as it was at review time.

One file per reader under this folder (for example `domain-config.md`). The method is
in [../phase-9-method.md](../phase-9-method.md). Readers write only their own
file.

## File layout

Start each file with a summary table, one line per finding, then the findings.

```markdown
# <Area> findings

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| area-01 | One short title | 9 | no | low | S | refactor: ... |
```

## Finding template

Copy this block once per finding.

```markdown
### area-NN: Title

- **Rule or principle:** CLAUDE.md rule, plan section or principle number.
- **Where:** [file.py:10-25](../../../src/crisol/file.py#L10-L25), more links.
- **What is wrong:** what the code does, with a short quoted example.
- **Cost of keeping:** what it costs per change or per read.
- **Benefit of changing:** what the change gives, with a number if there is one.
- **Churn:** commits touching the file (from `git log --name-only`).
- **Proof:** absence (`git grep`, vulture, coverage; what each showed) or
  sameness (both places by file:line and what differs).
- **Public surface:** yes or no. If yes, name which part.
- **Risk:** low, medium or high, and why.
- **Proposed commit:** `type: title`, and whether it is code-only or
  tests-only.
- **Expected effect on execution time:** none, or which `crisol perf` probe and
  the direction. Measured later, not guessed.
- **Effort:** S (under an hour), M (a few hours), L (more).
- **Depends on:** other finding ids, or none.
```

## Rules for filling it in

- All fields are required. Write "none" or "no" rather than leaving one out.
- A hint from a tool is not a finding until it has a proof line.
- A finding changing the public surface is marked `yes`; the user reads it at
  the gate.
- One finding proposes one commit, and that commit is code-only or
  tests-only, never both.

## Status (owner decision, 2026-12-22)

The owner approved the recommendation: the bugs, the cheap duplicate merges,
and only the splits of `bench_eval.py` and `model.py`.

**Done (PR #105):** tuning-01 (bug), core-06 (bug), dc15-01 and bench-evals-06
(`RunMode`), dc15-02, dc15-03, core-02, ep-07, perf-01, infra-01, infra-02,
infra-06, infra-07.

**Done (PR #108):** ep-01, ep-02, ep-03, ep-11, ep-08, core-03, core-04, core-05,
core-07, perf-02, and the missing tests core-10, bench-evals-08, ep-12 and ep-13.

**Done (PR #112):** the splits ep-04 (`bench_eval.py`, now with `eval_items.py` and
`eval_progress.py`) and ep-05 (`model.py`, now with `model_pull.py`), bench-evals-05
(`split_id` and `full_id` in `domain/model_ids.py`).

**Readers R7 and R8 (owner decision, 2026-12-22: "go" on the recommendations).**
The findings are in [tests-scripts-ci.md](tests-scripts-ci.md) and
[config-deps-agents.md](config-deps-agents.md).

- Done (PR #117): tests-01, tests-03, tests-04, tests-05, tests-07, tests-08;
  cda-07 (the `psutil` dependency removed, ADR-0042) and cda-08 (the
  `huggingface-hub` pin written once).
- Done (PR #116): cda-01 to cda-06 and cda-10, the rule changes in `CLAUDE.md`,
  `docs/decision-policy.md` and the two agent files.
- Closed, no change: tests-02, tests-06, tests-09, cda-09, cda-11.

**Closed for now, with the reason:** not approved, so no commit unless the
owner asks. bench-evals-01 to 04 (the `compare.py` and `runner.py` splits,
the `Reference` object, the run-key tuple: larger structural changes);
bench-evals-07 and core-09 (wording and signature changes that touch the
public surface); core-01, core-08, tuning-02 to 05, perf-03, perf-04, ep-06,
ep-09, ep-10, infra-03 to 05 (more churn than gain, or a hub split with no
bug). 
