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

No speed-up is implemented here; this note only records the measurement.
