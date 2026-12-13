# ADR-0018: Development workflow

- Status: Accepted
- Date: 2026-12-08

## Context

Claude writes the tests and the code, and Adrian reviews them. The risk is reviewing a design that
was not driven by the reviewer, and letting weak tests through because of review fatigue. LLM
output is also nondeterministic, so ordinary unit tests cannot judge model quality.

## Decision

- Test-first per layer: strict TDD in domain and application; a contract test for every port,
  run against the fake and every real adapter; adapters are spiked on a throwaway branch and then
  written test-first; real GPU tests are `slow` and run by hand.
- Model quality is measured by the eval harness (`crisol loop eval`). Unit tests never assert on
  model-generated content.
- One commit is one behavior, with a conventional-commit title from the plan.
- `make check` (ruff, ruff format, mypy --strict, lint-imports, pytest without `slow`) must pass
  before every commit, and CI runs the same target.
- Nothing is committed to `main` directly. Each piece of work (a phase, a hotfix, a docs change)
  gets its own branch created from `main`, and a draft pull request is opened from its first
  commit. Claude commits once the code works and `make check` passes. Adrian reviews tests first,
  then code, and may request changes as further commits on the branch. The PR is merged into
  `main` only when Adrian says the work is done and CI is green. Tags are created on `main` after
  the merge.
- A phase is finished when its Definition of Done passes, not when the code runs.

## Consequences

- Commits stay small enough to review properly.
- A test that Adrian cannot explain is rewritten or removed.
- The workflow is slower than letting the assistant run ahead. That is intended.
