# Mutation testing timing (measured 2026-12-22)

One real run, made to decide the speed-up release on numbers. Command:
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

- The wall time is mostly before the first mutant. About 53 s of the 65 s went
  to generating mutants, the forced-fail check and the stats phase (32 s of
  pure test time). The 288 mutants took only 12 s of wall time, because
  mutmut ran them in parallel: 81 s of summed time in 12 s is about 7 at once.
  So for a small file the fixed cost dominates; for a large run the summed
  mutant time dominates.
- The stats phase runs the whole suite once (5866 tests, 24 s of test body
  time) and cannot be skipped unless mutmut reuses its stats file.
- Per mutant there is a floor of about 0.14 s (fastest mutant) that does not
  depend on the tests: starting pytest, importing and collecting. The median
  is 0.27 s, so about half of an average mutant is this overhead.
- Running only the tests that cover the mutated function is already what
  mutmut does (the 42 median covering tests, not 5866). Covering tests of one
  function add up to 1.08 s on average, yet a mutant took 0.275 s, so killed
  mutants stop at the first failing test too. Only survivors (2 of 263 here)
  run every covering test. Stopping at the first failure therefore gives
  almost nothing more.
- Parallel runs across modules: mutmut already uses the cores inside one
  command (about 7 at once), so a second command at the same time would
  mostly compete. It helps only if one command leaves cores idle, which these
  numbers cannot show.
- Skipping text-only mutants: the two slowest mutants (about 2 s each) are in
  `x_plan_preset`; slow mutants are few, so skipping a class of mutant saves
  time only in proportion to how many there are. This run does not count
  text-only mutants, so the idea is not supported or ruled out by it.
- What the numbers support: cut the fixed per-mutant cost (the 0.14 s floor)
  and the stats phase on repeated runs. A second measurement with a larger
  module and the CSV (`ARGS="--csv <path>"`) would show whether the 0.14 s
  floor stays the same.

No speed-up is implemented here; this note only records the measurement.
