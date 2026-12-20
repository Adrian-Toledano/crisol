# Phase 7 mutation backlog

What the Phase 7 mutation checks did not cover, so the work can be resumed
without repeating it. Written 2026-12-20, after the fix batch that killed
the survivors of five modules.

## What the final `mutation-checker` covered

The agent was stopped before it reported (it ran for over an hour and could
not be told from a stalled one; see "Progress and time estimate for
mutation runs" in `docs/backlog.md`). Before it stopped it had looked at:

- `design.py`, `effects.py`, `decode.py`, `checks.py`, `fractions.py`,
  `choose.py` and `predict.py` under `application/tuning/`;
- the chain choose, verdict, confirm, apply;
- resume across blocks and the worst-corner logic;
- the numbering fix of `tune confirm`;
- the power fallback of `nvidia_smi_sensor`.

None of its findings were delivered. Treat those areas as reviewed by
hand only, not as mutation-clean.

## First-pass survivors (`make mutate`, 58 modules)

The last `make mutate` over the 58 tuning-related modules left 293
survivors (the per-module list below adds up to 288; five survivors sit in
modules that were not named). Counts per module, with what changed in the
fix batch:

| Module | Before | After | Note |
|---|---|---|---|
| `domain.tuning` | 43 | 0 | messages and edges pinned |
| `application.tuning.tools` | 38 | 0 | unwired-tool messages pinned |
| `domain.tuning_runs` | 33 | 0 | messages and edges pinned |
| `fit` | 30 | 30 | not worked on |
| `fractions` | 19 | 19 | not worked on |
| `store` | 18 | 18 | not worked on |
| `bootstrap` | 14 | 14 | not worked on |
| `config.experiment_file` | 13 | 8 | the 8 left are equivalent |
| `samples` | 10 | 10 | not worked on |
| `residuals` | 8 | 8 | not worked on |
| `effects` | 8 | 8 | not worked on |
| `confirm_store` | 7 | 7 | not worked on |
| `choose` | 7 | 7 | not worked on |
| `apply_gate` | 6 | 6 | not worked on |
| `decode` | 5 | 5 | not worked on |
| `tune_choose` | 4 | 4 | not worked on |
| `design` | 4 | 4 | not worked on |
| `checks` | 4 | 4 | not worked on |
| `nvidia_smi_sensor` | 3 | 3 | not worked on |
| `tune_report` | 3 | 3 | not worked on |
| `predict` | 3 | 3 | not worked on |
| `measured` | 3 | 3 | not worked on |
| `config.settings` | 2 | 0 | error text pinned |
| `tune_tools` | 2 | 2 | not worked on |
| `server_state` | 1 | 1 | not worked on |

After the batch, 167 of the named survivors are left (172 with the five
unnamed ones), 8 of them known equivalent.

### Equivalent survivors in `config.experiment_file`

These change nothing a caller can see and need no test:

- `parse_document`: `"UTF-8"` for `"utf-8"` (the same codec).
- `build_experiment`: dropping `baseline=None` (it is the default).
- `build_design`: `Design(None)` for `Design(DesignType.FULL)` (only the
  count defaults of that object are read).
- `build_measurement`: two changes of the placeholder `case="x"` (only the
  defaults of that object are read).
- `build_guard`: `EVAL_SUITES[1]` for `[0]` (the suite is required, so the
  default suite is never read), and two changes of the `think` default
  (`None` and `bool(None)` are `False`, like the default).

## How to resume

```bash
make mutate FILES="src/crisol/application/tuning/fit.py"   # one or more files
uv run --isolated --frozen --with mutmut mutmut results     # list survivors
uv run --isolated --frozen --with mutmut mutmut show <name> # one diff
```

Start with the modules at the top of the table that carry logic rather
than messages: `fit`, `fractions`, `store`, `samples`, `residuals`,
`effects`. For each survivor, write a test with hand-computed numbers (no
model output), re-run the module, and skip the ones that are equivalent,
saying why. Deleting the `mutants/` folder forces a full re-run of the
named modules; keep it to reuse cached results. A single module takes
under a minute for the small ones; the whole list took over an hour with
`mutation-checker` on top.
