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
