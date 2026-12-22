# Mutation testing timing (measured 2026-12-22)

One small real run (263 + 25 mutants), the first numbers for the speed-up release. Command:
`nice -n 19 make mutate FILES=src/crisol/application/model_remove.py,src/crisol/infrastructure/fakes/ui.py`,
then `make mutate-times` on the `mutants/` folder, on a 12-core machine.

| Number | Value |
| --- | --- |
| Mutants run | 288 (263 in `model_remove.py`, 25 in `fakes/ui.py`) |
| Mutant seconds, summed | 81.3 s (0.275 s and 0.358 s per mutant) |
| Fastest and slowest mutant | 0.137 s and 2.07 s |
| Stats phase (`stats_time`) | 32.2 s |
| Tests per mutated function | min 2, median 42, max 90 (5866 tests in the suite) |
| Time by result | killed 73.1 s (90%), survived 8.0 s (10%), timed out 0 s |
| Wall time of the whole command | 65 s (started 13:20:39, stats file 13:21:32, last result 13:21:44) |

## Reading

What was measured is in the table. Everything below is an inference or a
hypothesis; none of it was measured separately, and one small run does not
settle it. The recommendations are hypotheses to measure.

- The wall time is mostly before the first mutant. The 288 mutants took
  about 12 s of wall time (stats file 13:21:32, last result 13:21:44), so
  about 53 s of the 65 s came before them. The stats phase took 32.2 s of
  those; the remaining 21 s (mutant generation, the forced-fail check) are
  inferred, not measured. Mutmut ran the mutants in parallel: 81 s of
  summed time in 12 s of wall time is roughly 6 to 7 at once, if the
  durations are per-worker wall time (the clock readings have a resolution
  of 1 s). For a small file the fixed cost then dominates; for a large run
  the summed mutant time would.
- The stats phase runs the whole suite once (5866 tests) and cannot be
  skipped unless mutmut reuses its stats file.
- Per mutant there is a floor of about 0.14 s (the fastest mutant). That it
  is pytest start-up, import and collection is possible, not measured. The
  median is 0.27 s.
- Mutmut runs only the tests that cover the mutated function (median 42
  covering tests, not 5866). That killed mutants stop at the first failing
  test is an inference; the run does not show it. The 8.0 s (10%) of
  survivor time is in the table, but the number of survivors was not
  recorded, so no conclusion about stopping at the first failure follows.
- Parallel runs across modules: mutmut already uses several cores inside
  one command (roughly 6 to 7 at once), so a second command at the same
  time would mostly compete. It helps only if one command leaves cores
  idle, which these numbers cannot show.
- Skipping text-only mutants: the two slowest mutants (about 2 s each) are
  in `x_plan_preset`; slow mutants are few, so skipping a class of mutant
  saves time only in proportion to how many there are. This run does not
  count text-only mutants, so the idea is neither supported nor ruled out.

## Hypotheses to measure

- Cutting the fixed per-mutant cost (the 0.14 s floor) and the stats phase
  on repeated runs may save the most time.
- A second measurement with a larger module and the CSV
  (`ARGS="--csv <path>"`) would show whether the 0.14 s floor stays the
  same.

## Speed-up measurements (release 1.0.3)

Fixed benchmark: `make mutate FILES=src/crisol/application/model_remove.py,src/crisol/infrastructure/fakes/ui.py`
under `nice -n 19`, `rm -rf mutants` before each run, 12 logical cores (6
physical, i7-8700), mutmut with its own incremental stats cache. Wall time
is the whole command. Each variant ran at least twice. The machine drifts
by about 10 percent between sessions (the unchanged baseline took 65.3,
65.6 and 67.0 s earlier in the day and 59.7 and 60.0 s later), so the
saving of a variant is read against the baseline of its own session.
The survivors list (`mutmut results`, 11 survivors) was compared with the
baseline's after every run and was identical every time.

Where the baseline time goes (phase start offsets of one run, measured by
polling the output): generating mutants 12.5 s (it generates all 241 files
of `src/`, not only the two asked for), stats 42 s (the whole suite, 5947
tests, serial; `stats_time` in the JSON is the CPU seconds of mutmut's main
process, 33 s here, not the wall time), clean tests 2.4 s, forced-fail check
1.2 s, the 288 mutants 8 s. The copy of the tree is inside the generation
phase (0.9 s in total once only two files are generated), so it is not worth
trimming.

| Variant | Wall s (runs) | Saving | Decision |
| --- | --- | --- | --- |
| Baseline, session 1 | 65.3, 65.6, 67.0 | none | reference |
| Baseline, session 2 | 59.7, 60.0 | none | reference for the rows below |
| (b) `--max-children` 6 or 9 (default 12) | 31.9 and 32.7 (6 and 9, one run each, on top of the generation change) against 30.2 to 31.7 for the default | none; the mutant phase got 1 s slower | dropped |
| (d) pytest options per mutant | not run | none expected | dropped, see below |
| (c) trim the copy of the tree | not run separately | none, copy is under 1 s | dropped |
| (a) stats on pytest-xdist, 12 workers | 56.3, 53.5 | 14 to 18 % against session 1 | dropped for 6 workers |
| (a) stats on xdist, 8 workers | 47.8 | | dropped for 6 |
| (a) stats on xdist, 6 workers | 45.8 (session 1); 37.6, 41.6 (session 2) | 31 % against session 1; 31 to 37 % against session 2 | kept (commit `perf: run the mutmut stats phase on 6 xdist workers`) |
| (a) stats on xdist, 4 and 3 workers | 46.5, 48.1 | | dropped for 6 |
| (a) xdist 6 workers with `--dist worksteal` | 31.5, 32.5 (with the generation change) against 30.2 and 31.7 for plain 6 | none | dropped |
| (a2) generation limited to FILES (`scripts/mutate_run.py`), on top of 6 workers | 28.1, 28.4 (session 2); 31.2, 30.2, 31.7 earlier in session 1 | 53 % against the baseline of its session (59.7, 60.0), about 10 s from generation and 7 s from stats on fewer traced functions | kept (commit `perf: limit mutmut mutant generation to the files being tested`) |
| (a3) reuse of the stats of an earlier run (a repeated `make mutate`, no `rm -rf mutants`) | 16.3, 16.2 | mutmut already does it: a repeat run with nothing changed skips generation work, stats and the mutants | nothing to change; it applies only when `mutants/` is kept |
| (e) two parallel `make mutate` copies | not run | (b) gave nothing, so cores are not idle in the mutant phase; the mutant phase is 8 s of 28 | dropped |

Reading, and what is inference. The two kept changes cut the wall time of
the benchmark from about 60 s to about 28 s (session 2), a 53 percent
saving, with the same 11 survivors. What is left is stats 12 to 14 s, clean
tests 2.4 s, the forced-fail check 3 s and the mutants 8 to 10 s. Stats on
more than 6 workers is slower, not faster, which fits 6 physical cores but
is not proven here. The stats phase did not shrink to the 13 s that the
plain suite takes on 12 xdist workers outside mutmut; why is not measured
(mutmut records the hits of each traced call and merges them in the main
process). (d): mutmut already runs each mutant in a forked child that
imports pytest once and passes `-x -q -p no:randomly`; the mutant phase is
8 s for 288 mutants, so even a large cut per mutant is a few seconds and no
variant was run. A bigger module has more mutants and the mutant phase would
weigh more; that was not measured.

Not measured: a larger module than the benchmark; a run of the whole of
`src/` (where the generation saving no longer applies, because FILES is then
everything); other machines (the 6 workers are the physical cores of this
one).

Side effects of the generation change (observed, one run each): after a run
for FILES A, a run for FILES B with `mutants/` kept leaves the results of A
listed in `mutmut results` and in `make mutate-status`, but the mutated code
of A is replaced by the original, so `mutmut show` of an A mutant has
nothing to show. Run one set of FILES per `mutants/` folder, or delete the
folder between sets. The wrapper uses a private function of mutmut; if a
later mutmut lacks it, it prints a note and runs unrestricted (slower, same
result).
