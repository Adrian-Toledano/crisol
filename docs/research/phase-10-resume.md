Superseded by v0.8.0; kept as history.

# Phase 10: where to resume

Branch `phase-10`, draft PR #42. Written because the session ran out of tokens.

## Done
- Build commits 207-237 merged on `phase-10`; CI was green on `12809bc`.
- Fix batch A (11 commits, reviewer findings) and batch B (script and docs, merged `--no-ff`).
- Test commits for the mutation-checker survivors (28 at `12809bc`): in progress by a
  `crisol-coder`. Check `git log 78f6db8..HEAD` for what landed. Not yet covered when this
  note was written: stack_probes (partly), profile, profile_csv, perf_run, mutate_progress,
  perf_tooling `subprocess_runner` timeout (exit 124), and the stray
  `docs/perf-baseline.md` written by `tests/integration/test_perf_flow.py` under mutmut.

## Update
The survivor tests all landed (head `3a35d8e`, pushed, `make check` 4892 passed). Skip the
survivor step in item 1 below; start at `make mutate` and CI. One equivalent mutant is known
(`append_cells` zero-byte check). Use `PYTHONDONTWRITEBYTECODE=1` for hand mutations.

## Update 2
CI on PR #42 is green at `3a35d8e`. `make mutate` over the 27 modules (22334 mutants) stopped
at about 3840 mutants with 372 survivors (counts per module: perf_probes 45, perf_profile 41,
perf_run 36, bootstrap 31, perf_compare 31, perf_csv 29, rest fewer). Many are probably
logging/docstring/default-argument mutants. Do not re-run all 27 at once: run per module,
`nice -n 19 make mutate FILES=<one module>`, start with the application/perf ones, triage,
send real survivors to a coder as test commits. Log:
the scratchpad `mutate-p10b.log` (may be gone).

## Update 3
GPU sitting done with the user's go-ahead (stack group x3, cli group, default group, tests timing,
profiles). `docs/perf-baseline.md` written from those rows. Gaps: `cli.ui_start` refused (Crisol's
own Open WebUI on 3001 was running); `make perf-tooling` check/mutate/ci not timed; the tooling
test rows show status partial (look why); first_token/tokens_per_s ranges have zero width.
Timestamp bug fixed in `18d6f5d`. Still open: per-module `make mutate` triage, release piece Z,
walkthrough, report.

## To do, in order
1. `git status`; finish any missing survivor tests; `make check` (no pipe); push `phase-10`.
2. `nice -n 19 make mutate FILES=<changed src modules>` (list: `git diff --name-only main -- src`);
   triage survivors, send real ones to a coder as test commits. Check `git status` after for
   stray files.
3. `gh pr checks 42` must be green.
4. Baseline sittings (commit first; rows carry the git sha). Sitting 1: `crisol perf run --yes`,
   `make perf-tooling ARGS=check`, `ARGS=tests`. Sitting 2: `--group cli` (stack up, UI stopped).
   Sitting 3: `--group stack --repeats 3 --yes`, GPU free, up to 20 min: ASK THE USER FIRST
   (his personal PC). Then `crisol perf profile`, `perf report --write-doc`
   -> `docs/perf-baseline.md`. Env: `CRISOL_PROVIDER=openai_compat CRISOL_RUNTIME=llamaswap
   CRISOL_REGISTRY=yaml CRISOL_HARDWARE=nvidia-smi`.
5. Release piece Z: CHANGELOG [0.8.0], version 0.8.0 (`pyproject.toml`,
   `src/crisol/__init__.py`, `uv.lock`), backlog items updated, Phase 10 DoD ticks.
6. `walkthrough-writer`, refresh PR #42 body, mark ready, checkpoint report.
7. Decision 14: if CI green, no HIGH from the reviewer, survivors triaged and baseline
   recorded, squash-merge and tag `v0.8.0` on `main`; otherwise stop and tell the user.

## Open
- Old mutation-checker for Phase 7 never reported.
- Not verified: example limit 1000 live, 8B and `--parallel`, slow flow test, no baseline yet.
