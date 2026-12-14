# Definition of Done

A phase is finished when this checklist passes, not when the code runs
(ADR-0018). Copy the block below into each phase's release pull request and
tick it there.

```markdown
## Phase N DoD — vX.Y.Z
- [ ] All unit + contract tests pass; `pytest -m slow` passes locally against real llama-swap
- [ ] CI green (ruff, mypy --strict, lint-imports, tests)
- [ ] Every new port has a contract test; every new adapter passes it
- [ ] `doctor` covers every new component (or backlog entry explains why not)
- [ ] Demo command exists and is in README: `crisol …`
- [ ] ADR(s) written for each significant decision in this phase
- [ ] docs/architecture.md updated (diagram + "how to add X" if a new extension point)
- [ ] CHANGELOG updated; version bumped; tag pushed
- [ ] Deferred ideas recorded in docs/backlog.md with one-line rationale
- [ ] Onboarding timed on a clean machine from the README alone; setup excluding downloads: ___ min (must be < 2); downloads reported, not capped; total recorded in the README (ADR-0023)
- [ ] No TODOs without a backlog link
```
