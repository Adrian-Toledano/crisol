### Phase 10: Performance measurement of the whole project → `v0.8.0`

Status: **PLAN APPROVED by the user (2026-12-20, all open questions answered); built and released as `v0.8.0` (2026-12-20); the first baseline is in `docs/perf-baseline.md`. Two gaps stay open: `cli.ui_start` has no row (refused) and the tooling `check`, `mutate` and CI timings are not taken.** Execution order
(user, 2026-12-20): this phase runs FIRST after Phase 7 and is tagged `v0.8.0`, so the
baseline is the "before" of the consolidation; Phase 9 runs after it and is tagged
`v0.9.0`. Commit numbers (207-239) are stable slots that continue Phase 9's range; they
do not follow the execution order. Commit titles are proposals.

#### Goal

Find where the time and memory go, with numbers, so later improvements are aimed at a real
bottleneck. It measures the project as a system and its tooling, not the models: Phase 6
measures models (tok/s, TTFT, quality) and Phase 7 tunes server settings; Phase 10 times
Crisol's own commands, the load, unload and swap of a model through the real stack, the
memory of the CLI process and the GPU, and the time of `make check`, `make mutate` and CI.
It optimizes nothing; it writes a baseline and a report.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** a platform whose speed is known, not guessed (the backlog item
  "Execution-time measurement" and "Per-call timeouts: revisit with the timing data").
- **Use case or feature:** a platform feature plus a developer tool. It needs nothing
  from another project.
- **Smallest capability:** one CSV of timings, one command to fill it, one report that
  compares a run with the baseline. No tracing, no profiler UI, no dashboard.
- **Existing tools considered:** `python -X importtime` (import time, used as is),
  `time`, `hyperfine` (an external binary, rejected: not installed everywhere and one more
  thing to explain; our probe is a loop of `subprocess` calls with `time.perf_counter`),
  `cProfile` (kept as a manual step after the report points at a command), `py-spy` and
  `scalene` (rejected: new tools; manual use only), `llama-bench` (a manual cross-check, it
  bypasses llama-swap), and the Phase 6 harness for tokens/s and first token.
- **Spikes needed (need the user's GPU; listed under "Spikes"):** P1 the cost of one model
  swap, P2 how much `nvidia-smi` itself costs per call, P3 run-to-run spread of the CLI
  startup.
- **Definition of done:** below ("Phase 10 DoD").
- **What would make us cut it:** if the spread of a probe is larger than any difference we
  could act on, report that and stop; if a probe needs root or a restart of the user's
  stack without asking, it is dropped.

#### Decisions already made (user, 2026-12-19/20)

1. Order (2026-12-20): after Phase 7 comes this phase (`v0.8.0`), then Phase 9
   (`v0.9.0`), then a backlog review. The first baseline is taken on the Phase 7 code,
   before any consolidation, and Phase 9 re-runs it as its "after".
2. The PC is the user's personal machine: FAST runs only. A sitting is at most about 20
   minutes, says how long it will take and asks first; the GPU sitting is separate from
   the sittings that need no GPU.
3. CLI only, sync code, standard library only. No new dependency without an ADR.
4. It reuses Phase 6's harness and CSV conventions (header is the schema, append-only,
   `read` by column name) instead of a second harness.

#### What we measure

| Group | Probe | How | GPU |
|---|---|---|---|
| CLI | startup of `crisol --help` and `crisol --version` | N subprocess runs, wall time | no |
| CLI | import time per module | one `python -X importtime` run, parsed to the top 15 | no |
| CLI | `doctor`, `doctor --deep`, `connect continue`, `model apply`, `model list`, `ui start` (to ready, then stop) | subprocess wall time against the real stack, one at a time | stack up, model not needed |
| Stack | model load, unload, swap between two models | `RuntimeControl` and one tiny chat request through the provider, timed | yes |
| Stack | first token (wall) and tokens/s | the Phase 6 `bench` runner, read back from `bench.csv`; not re-implemented | yes |
| Memory | RSS peak of the `crisol` process per command | `resource.getrusage` of the child | no |
| Memory | VRAM before, after load, after unload | `HardwareDetector` | yes |
| Tooling | `make check` (lint, types, imports, tests), `make mutate` for one fixed module | wall time of a subprocess, 3 runs | no |
| Tooling | the slowest 20 tests (`pytest --durations=20`) and the total of the fast and the slow suite, so test speed is measured as a first-class part of the project (user, 2026-12-20) | wall time of a subprocess, 3 runs | no |
| Tooling | CI time per job | `gh run list --json` of the last 20 runs on `main`, read only | no |

Every probe reports N, min, median and max. The median is the figure; the range says
whether a difference is real. A probe never runs the first time without one warmup run
discarded, and it says so.

#### How: a command or a script? (decision, justify)

Decision: TWO entry points, split by who needs them.

- `crisol perf` (a CLI group: `perf run`, `perf report`, `perf compare`) for everything
  about Crisol at run time: CLI timings, load, swap, first token, memory. A user can time
  their own stack with it, so it belongs in the product, and it reuses the ports
  (`RuntimeControl`, `LLMProvider`, `HardwareDetector`) and the bench runner.
- `scripts/perf_tooling.py` (stdlib, run by `make perf-tooling`) for `make check`,
  `make mutate` and CI time. These measure the developer's tools, mean nothing to a user
  of the CLI, and need `make`, `uv` and `gh`; shipping them in the CLI would be dead code
  for everyone but us. It writes rows in the SAME CSV with `group=tooling`.

Alternative not chosen: everything as scripts. It is simpler, but the runtime probes then
duplicate the wiring that `bootstrap.py` already builds and are untested like the rest of
the code. In one sentence: the script times the developer's tools (`make check`,
`make mutate`, CI) and `crisol perf` times the product, and both write the same
`perf.csv`. Alternative not chosen: everything in the CLI; it would put `make` and `gh` calls
in the shipped package.

#### The CSV (`~/.local/share/crisol/perf/perf.csv`, header is the schema)

Columns: `timestamp, git_sha, crisol_version, machine (cpu, ram, gpu, driver), llama_swap
build, group, probe, n, warmup, min_s, median_s, max_s, rss_peak_mb, vram_mb, status,
note`. Append-only; a missing column reads as unknown (the rule of `results_csv.py`);
appending to an older file rewrites it with the current header. A baseline is a set of rows
tagged by `git_sha`; `perf compare A B` prints median and range of each probe for two
commits and marks a change only when the ranges do not overlap.

#### Baselines and the report

`crisol perf report` prints one table per group, sorted by median, with the range, and
writes `docs/perf-baseline.md` ONLY when told (`--write-doc`); the baseline file records the
machine, the build and the date. Reports never say "slow" or "fast"; they give numbers and
the ratio to the baseline. The first baseline is taken before any optimization and is the
reference of the phase.

#### Pieces for parallel build

One branch `phase-10`, one worktree per piece off it after the foundation, `git merge
--no-ff`, one PR (the method of Phase 6 Step 2 and Phase 7). A piece touches ONLY its
files; `bootstrap.py`, `main.py`, `fakes/__init__.py`, `CHANGELOG.md`, `domain/ports.py`,
`pyproject.toml` and every `__init__.py` belong to F or I or Z. No new port is expected.

| Piece | Commits | Files (owned) | Depends on | Can run with |
|---|---|---|---|---|
| F Foundation | 207-208 | `domain/perf.py` (probe, sample, summary records), `application/perf/__init__.py`, `entrypoints/cli/perf.py` (empty group shell), `tests/unit/domain/test_perf.py` | none | nothing (first) |
| T Timing core | 209-211 | `application/perf/{timer,stats}.py` (injected clock, warmup, min/median/max, parse of `-X importtime`) and tests | F | C, P1, P2, P3, W |
| C CSV | 212-214 | `application/perf/perf_csv.py` (header is the schema, append, read, upgrade) and tests | F | T, P1, P2, P3, W |
| P1 CLI probes | 215-218 | `application/perf/cli_probes.py` (subprocess startup, import time, doctor, connect, model apply, ui start) and tests with a fake runner | F, T | C, P2, P3, W |
| P2 Stack probes | 219-222 | `application/perf/stack_probes.py` (load, unload, swap through `RuntimeControl` and `LLMProvider`; first token and tok/s read from the bench runner result) and tests on the fakes | F, T | C, P1, P3, W |
| P3 Resource probes | 223-225 | `application/perf/resource_probes.py` (RSS of a child, VRAM before and after through `HardwareDetector`) and tests | F, T | C, P1, P2, W |
| W Tooling script | 226-228 | `scripts/perf_tooling.py`, `tests/unit/scripts/test_perf_tooling.py`, `Makefile` target `perf-tooling` (only this file edits the Makefile) | F (record shape) | all |
| R Report and compare | 229-231 | `application/perf/{report,compare}.py` and tests | F, C | T, P1-P3, W |
| K CLI | 232-234 | `entrypoints/cli/{perf_run,perf_report,perf_compare}.py` and tests (against fake tools) | F | all |
| Q Profile and tooling extras | 240-246 | `application/perf/{profile,profile_csv}.py`, `scripts/mutate_progress.py`, `entrypoints/cli/perf_profile.py` and tests; the profile record is added to `domain/perf.py` by Q after F merges | F, C | T, P1-P3, W, R, K |
| I Integration | 235-237 | `bootstrap.py`, `entrypoints/cli/{main,perf}.py`, `infrastructure/fakes/__init__.py`, `tests/unit/test_bootstrap.py`, `tests/integration/test_perf_flow.py` | every piece | nothing |
| Z Release | 238-239 | `README.md`, `docs/*`, `docs/perf-baseline.md`, `CHANGELOG.md`, `pyproject.toml`, `src/crisol/__init__.py` | I and the sittings | nothing |

Dependency graph: `F`, then `T C P1 P2 P3 W R K` in parallel, then `I`, then the baseline
sittings, then `Z`. Practical number of coders: four to six; W, C and P3 are small and
go to whoever finishes first.

#### Spikes (the user's GPU free, one sitting of about 20 minutes; docs-only commits)

Recorded in `docs/research/phase-10-spikes.md` before P2 merges.

- **P1** One swap between the 1.7B and the 8B (and back): seconds to the first token,
  and whether the first call after a swap differs from the second. Cut: if a swap takes
  over 60 s the swap probe runs once per sitting and says so.
- **P2** The cost of one `nvidia-smi` call (20 reads), so the VRAM probe's own time is
  subtracted or at least reported.
- **P3** Startup of `crisol --help`, 20 runs, to see the spread before choosing N.
- **P4** The cost of profiling: `crisol --help` and `tune plan`, 10 runs each with and
  without `cProfile`, to report the overhead factor beside every profile table (no GPU).

#### Per-function profile (user, 2026-12-20)

Goal: know which functions take the most time and which are called most often, so the total
execution time can be cut by aiming at the slowest or at the most recurring one.

- Tool: the standard library `cProfile` and `pstats` (no dependency). A command runs in the
  same process under `cProfile.Profile()`; the stats give, per function, `ncalls`,
  `tottime` (own time) and `cumtime` (with its callees).
- What is profiled (no GPU): `crisol --help`, `doctor`, `connect continue`, `tune plan` and
  `tune report` on the shipped example and a recorded fixture, `bench report` and the eval
  scorers on recorded results, and the fast test suite once (`python -m cProfile` around
  pytest), which shows which application functions dominate the suite time. A load or swap
  profile (GPU) shows mostly time waiting in `httpx`; that is reported as such.
- Output: `perf profile <command>` and `perf report --profile` print two tables, the top 20
  by own time and the top 20 by call count, each row `module:function:line`, `ncalls`,
  `tottime`, `cumtime`, share of the total. Rows go to `profile.csv` next to `perf.csv`
  (header is the schema).
- Honesty rule: profiling slows the run (spike P4 measures by how much), so the table ranks
  functions and is never read as real seconds; the real seconds come from the timing probes.
- Slowest tests: `pytest --durations=20` of the fast suite and the suite total, in `perf.csv`
  with `group=tooling`.
- Mutation progress: `scripts/mutate_progress.py` wraps `make mutate`, prints modules done
  of total, mutants tested of total, elapsed time and the time left from the rate so far,
  and writes a per-module timing log.

#### Sittings (what needs the user and how long)

| Sitting | Needs | Length | What runs |
|---|---|---|---|
| 1, no GPU | nothing special | about 10 min | CLI startup, import time, memory, `make check` x3 |
| 2, stack up, no model load | Docker stack running | about 5 min | `doctor`, `doctor --deep`, `connect`, `model apply`, `ui start` |
| 3, GPU | free GPU, the 1.7B (and the 8B for swap) | at most 20 min | load, unload, swap, first token and tok/s via the bench runner with `--repeats 3` |
| 4, tooling, no GPU | `gh` logged in | about 10 min | `make mutate` of one fixed module, CI times |

Each sitting says its length and asks before it starts; a stopped run resumes by appending
and the report ignores a partial probe (it shows N). Nothing long runs unless the user
schedules it.

#### Commits (numbering continues Phase 9's range, 207-239, although this phase runs first; titles are proposals)

*Built titles differ from the proposals (the commit titles below are the plan's; see `git log` for the built ones).*

*F Foundation:*

207. `feat(domain): perf probe, sample and summary records`
208. `chore(perf): empty package and an empty perf command group`

*T Timing core:*

209. `feat(perf): timer with an injected clock and a discarded warmup`
210. `feat(perf): min, median and max of repeated timings`
211. `feat(perf): parse python -X importtime output into per-module times`

*C CSV:*

212. `feat(perf): perf.csv, header is the schema, append one row per probe`
213. `feat(perf): read perf.csv by column name, missing columns read as unknown`
214. `feat(perf): upgrade an older perf.csv header and pad its rows`

*P1 CLI probes:*

215. `feat(perf): time the startup of crisol --help and --version in a child process`
216. `feat(perf): import-time probe, the 15 slowest modules`
217. `feat(perf): time doctor, doctor --deep and connect against the running stack`
218. `feat(perf): time model apply and ui start to ready`

*P2 Stack probes:*

219. `feat(perf): time a model load through RuntimeControl and one tiny chat request`
220. `feat(perf): time a model unload`
221. `feat(perf): time a swap between two models`
222. `feat(perf): first token and tokens/s read from a bench runner result`

*P3 Resource probes:*

223. `feat(perf): peak resident memory of a child crisol command`
224. `feat(perf): VRAM before load, after load and after unload`
225. `feat(perf): refuse a GPU probe when other programs hold GPU memory`

*W Tooling script:*

226. `feat(scripts): time make check three times, per step`
227. `feat(scripts): time make mutate for one fixed module`
228. `feat(scripts): CI time per job from gh run list, read only; make perf-tooling`

Candidate additions (user, 2026-12-20; not numbered yet, the numbers 207-239 may shift when they are
planned in detail): a probe of the slowest tests and the suite totals, and a progress line with a
remaining-time estimate and a per-module timing log for `make mutate` and the mutation checker (a
run took over an hour with no way to tell slow from stalled). Tests are part of the project, and a
faster suite means faster iteration, so their speed belongs in the baseline that Phase 9 re-runs.

*R Report and compare:*

229. `feat(perf): report one table per group with median and range`
230. `feat(perf): compare two commits, a change only when the ranges do not overlap`
231. `feat(perf): write docs/perf-baseline.md on request`

*K CLI (against fake tools):*

232. `feat(cli): perf run asks first, says the length and whether the GPU must be free`
233. `feat(cli): perf report`
234. `feat(cli): perf compare`

*I Integration:*

235. `feat(bootstrap): build the perf tools from the pieces`
236. `feat(cli): register the perf group`
237. `test: whole perf flow on fakes (run, report, compare)`

*Z Release:*

238. `docs: runtime.md performance section, perf-baseline.md from sittings 1 to 4, README, backlog`
239. `chore: CHANGELOG and version 0.8.0`

*Q Profile, slow tests and mutation progress (added 2026-12-20; numbered after 239 so the
slots 207-239 stay stable):*

240. `feat(domain): function profile record with calls, own time and cumulative time`
241. `feat(perf): run a command in process under cProfile and read the stats, runner injected`
242. `feat(perf): top functions by own time and by call count, with the profiling overhead`
243. `feat(perf): profile.csv, header is the schema, append and read by column name`
244. `feat(perf): slowest tests and suite totals from pytest durations`
245. `feat(scripts): mutate progress line, remaining-time estimate and per-module timing log`
246. `feat(cli): perf profile and perf report --profile`

#### Tests

Per commit, test first. No test measures real time: the clock is injected and scripted,
subprocesses are a fake runner, `RuntimeControl`, `LLMProvider` and `HardwareDetector` are
the existing fakes. Hand-computed medians and ranges, a fixed `-X importtime` text sample,
a CSV file written by an older header, the refusal when foreign GPU memory is held, and
`perf run` refusing without the user's yes. The slow tests (marked `@pytest.mark.slow`)
run one probe of each group on the user's stack, only in sitting 3, never in CI.

#### Checkpoints

- **A:** 207-234 (foundation, pieces, CLI shells). CI green on GitHub, `crisol-reviewer`,
  `mutation-checker`, `make mutate FILES=<changed modules>`, `docs-auditor`, walkthrough.
- **B:** 235-237 (integration), same checks. Then sittings 1 to 4 with the user.
- **C:** 238-239 (baseline and release `v0.8.0`). The baseline `perf.csv` rows (tagged
  with the `git_sha`) are the input Phase 9 needs before it starts.

#### ADRs

One ADR at the start of F: "Performance measurement: a `perf` command for the runtime and a
script for the tooling, one CSV" (the decision above). No other.

#### Phase 10 DoD

The template in `docs/dod.md`, plus:
- [x] Spikes P1-P4 recorded in `docs/research/phase-10-spikes.md`
- [x] No new port and no new dependency (`uv.lock` unchanged apart from the version)
- [x] No unit test depends on real time; the clock and the runner are injected
- [x] `perf.csv` header is the schema, an older header is upgraded (tested)
- [x] `perf run` asks first and refuses a GPU probe with foreign GPU use (tested)
- [ ] A baseline for every probe group exists in `docs/perf-baseline.md` with machine,
      build, date, N and range. PARTLY: cli, stack, swap, memory and the fast-suite
      tests have rows (N 1 to 7); `cli.ui_start` has no row (refused) and the
      tooling `check`, `mutate` and CI timings are not taken.
- [ ] `perf profile` ranks functions by own time and by call count (stdlib `cProfile`),
      with the overhead factor from spike P4; the fast test suite is profiled once PARTLY: the command exists and is tested; no profile of the fast suite is recorded in the baseline.
- [x] Slowest tests and the mutation progress line exist and are documented
- [x] `docs/runtime.md` says how to run each sitting and how long it takes
- [x] The backlog items "Execution-time measurement" and "Per-call timeouts" are updated
      with the numbers
- [x] `make check` green, CI green on GitHub, mutation and docs checks at each checkpoint

#### Risks

- **Noise larger than the change we look for.** Mitigation: warmup discarded, N and range
  shown, `compare` marks only non-overlapping ranges, spike P3 sets N.
- **The user's other work on the PC** disturbs timing and the GPU. Mitigation: a GPU
  probe refuses when foreign GPU memory is held; sittings are scheduled; each row keeps
  the note.
- **Measuring changes the measurement** (`nvidia-smi` calls, subprocess start). Mitigation:
  spike P2 and the cost is reported beside the VRAM figure.
- **First call after a swap is cold** (page cache). Mitigation: the swap probe records the
  first and the second call apart.
- **The tooling script depends on `make`, `uv`, `gh`.** Mitigation: it checks each is
  present and says what is missing; it is not part of `make check` or CI.
- **Scope growth into optimizing.** Mitigation: the phase ends with a baseline and a
  ranked list of bottlenecks; every fix is a later plan.

#### Out of scope

Optimizing anything, tracing and external profilers (the stdlib `cProfile`
per-function profile is in scope, see above), a dashboard or web UI, model quality (Phase 6), setting tuning (Phase 7),
long runs, CPU-only or other GPU vendors, remote machines, `llama-bench` in tests, a second
CSV harness, and any dependency.

#### Open questions for the user

Answered 2026-12-20:

1. **Order:** this phase first (`v0.8.0`), then Phase 9 (`v0.9.0`).
2. **`crisol perf` plus a script:** both, same `perf.csv` (see "How: a command or a
   script?").
3. **Models for load and swap:** the 1.7B and the 8B for now (a swap needs two); lighter
   models are the backlog item "Lighter models for measurement runs".

Answered 2026-12-20 (the user accepted every recommendation):

4. **N per probe:** 7 for CLI probes, 3 for load and swap, 3 for `make check`; spike P3 may
   change it.
5. **Where the baseline lives:** `docs/perf-baseline.md` in the repository (small, dated,
   with machine); the CSV rows stay in `~/.local/share/crisol/perf/`.
6. **CI time:** read from `gh run list`; skipped silently when `gh` is absent.
7. **Version:** `v0.8.0` (a new command).
8. **Code of the baseline:** the latest `main` (v0.7.1 plus this phase's `perf` code); each
   row keeps the git SHA.
9. **Per-function timing (user, 2026-12-20):** measure the time per method and function, to
   find the slowest and the most called ones. See "Per-function profile" below.
10. **Two additions:** the slowest-tests probe and the mutation progress line are in this
    phase (commits 240-246 below).
11. **Stack for the load, swap and `ui start` probes:** the real stack on port 8080, only
    inside the GPU window, restoring `config/models.yaml` and the generated llama-swap
    config afterwards; never the user's own `open-webui` container on port 3000.
12. **CPU runs** (`make check` x3, `make mutate` of one small fixed module, the profile of
    the fast test suite): `nice -n 19`, each capped at 10 minutes.
13. **GPU window:** once this plan is merged, 40 minutes (spikes and sitting 3) plus 5
    minutes for the live `tune noise` run left open in 0.7.1 (status, 2026-12-20: the live
    run at limit 300 was done and every run was dirty; the example now sets 1000, which
    should not mark runs dirty on a desktop session; a re-run at 1000 is still open),
    hard stop, the stack left idle. Nothing else on the GPU may be running; the desktop
    (about 700 MiB) is fine.
14. **Autonomy while the user is away:** when the build is done, the coordinator merges the
    PR and tags `v0.8.0` without asking if CI is green, the reviewer has no HIGH finding,
    the mutation survivors are triaged and the baseline is recorded; otherwise it stops and
    waits. When a stop condition fires, independent pieces continue and the blocked one is
    parked and reported.
15. **Parallel coders:** at most 4, six only for small independent pieces; the coordinator
    cannot see the token budget, so it stays frugal unless told the reset is near.

