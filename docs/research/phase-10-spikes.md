# Phase 10 spikes (P1 to P4)

Run on 2026-12-20 between 14:03 and 14:10 local time on the owner's
machine: Intel Core i7-8700 (12 threads), NVIDIA GeForce RTX 4060, Linux
6.8.0, Python 3.12 from the worktree environment. The stack on port 8080
(`runtime-llama-swap-1`) was used for P1; CPU timings ran with
`nice -n 19`. Timings are wall clock from `time.perf_counter()`.

## P1 Swap between the 1.7B and the 8B

**Done.** Chat requests (stream, `max_tokens` 16, thinking off, short
prompt) sent in the order 1.7B, 1.7B, 8B, 8B, 1.7B, 1.7B, 8B, 8B through
llama-swap on port 8080. Time is from sending the request to the first
streamed content chunk. The stack was idle (nothing loaded) at the start.

| Request | Model | First token (s) | Note |
|---|---|---|---|
| 1 | 1.7B | 1.30 | cold load from unloaded |
| 2 | 1.7B | 0.03 | warm, second call |
| 3 | 8B | 4.46 | swap 1.7B to 8B, 8B read from disk for the first time this session |
| 4 | 8B | 0.06 | warm |
| 5 | 1.7B | 1.46 | swap 8B to 1.7B |
| 6 | 1.7B | 0.03 | warm |
| 7 | 8B | 2.44 | swap 1.7B to 8B (files in the page cache) |
| 8 | 8B | 0.06 | warm |

**Conclusion:** a swap takes 1.5 to 4.5 s, far under the 60 s cut, so the
swap probe keeps its planned N. The first call after a swap is 20 to 100
times slower than the second (0.03 to 0.06 s), so the probe must report
the first call and the second call as separate figures, never pooled. The
largest swap (4.46 s) included a cold read of the 8B file; the same swap
with the file cached took 2.44 s, so a swap probe that wants a cold number
needs a page cache drop, which needs root and is not done; report it as
"warm page cache".

**Not verified:** swap with the page cache dropped; N of repeats (only
2 swaps in each direction here).

## P2 Cost of one `nvidia-smi` call

**Done.** `nvidia-smi --query-gpu=<fields> --format=csv,noheader,nounits`
run 20 times as a subprocess, the stack idle.

| Query | Median (ms) | Min | Max | Mean | sd |
|---|---|---|---|---|---|
| `clocks.sm,clocks.mem,temperature.gpu,memory.used,utilization.gpu` | 20.7 | 20.2 | 25.1 | 21.2 | 1.2 |
| `memory.used` only | 18.2 | 17.8 | 29.3 | 18.9 | 2.5 |

**Conclusion:** one call costs about 20 ms (18 ms for the memory field
alone); the cost hardly depends on the fields. Reading the VRAM once
before and once after a probe adds about 40 ms of wall time, but it is
taken outside the timed region of the probe, so it is not subtracted from
the probe's seconds; it is reported in `perf.csv` notes as "VRAM read
about 20 ms". It would matter only for a probe that reads between
requests, and even then is under 1 % of a 3 s swap. A probe that is
itself shorter than about 200 ms must not read VRAM inside its timed
region.

## P3 Startup of `crisol --help`

**Done.** `.venv/bin/crisol --help` as a subprocess, 20 runs after 2
warm-up runs, output discarded, `nice -n 19`. Two sets were taken, the
second just before the GPU window.

| Set | Median (ms) | Min | Max | Mean | sd | (max-min)/median |
|---|---|---|---|---|---|---|
| 1 | 491.5 | 466.1 | 530.7 | 496.0 | 18.5 | 13.2 % |
| 2 | 465.8 | 435.0 | 516.3 | 467.7 | 21.3 | 17.5 % |

**Conclusion:** the spread inside a set is 13 to 18 % of the median, and
the medians of two sets differ by 5 %. With a spread this small a median
of 7 runs is stable to a few percent, so the plan's N for CLI probes
stays at 7 (3 would let one slow run move the median; 20 gives little
more). Report median, min and max, never the mean.

## P4 Cost of profiling

**Done.** Each command run 10 times (after 2 warm-up runs) plain and
under `python -m cProfile -o /dev/null <path to .venv/bin/crisol> <args>`
(the console script is a Python file, so `cProfile` wraps the whole
process, startup and imports included). The `tune plan` form is
`crisol tune plan config/tune/ctx-kv-batch.yaml`.

| Command | Plain median (ms) | cProfile median (ms) | Factor |
|---|---|---|---|
| `crisol --help` | 461.1 | 699.3 | 1.52 |
| `crisol tune plan config/tune/ctx-kv-batch.yaml` | 468.6 | 657.9 | 1.40 |

**Conclusion:** `cProfile` adds 40 to 52 % on these two commands (the
time is mostly imports, many small calls). Every profile table is
printed with "profiled, about 1.4 to 1.5 times slower than plain" beside
it; the factor is measured per command by the same plain-versus-profiled
comparison and stored with the table, not assumed. The `tune plan` run
costs about the same as `--help`, so nearly all of its time is startup.

## Live check of the v0.7.1 foreign-memory fix

**Done, and the runs are still marked dirty.** `crisol tune noise
config/tune/ctx-kv-batch.yaml --yes` with the shipped file as written
(`abort_if_foreign_gpu_mb_over: 300`, not raised), against the real stack
(through `CRISOL_PROVIDER=openai_compat CRISOL_RUNTIME=llamaswap
CRISOL_REGISTRY=yaml CRISOL_HARDWARE=nvidia-smi` and the stack's own
`llama-swap.yaml` and `models.yaml`), results in a temporary
`CRISOL_TUNE_DIR`, at 14:07 on 2026-12-20. The command always runs 5
baseline runs (`NOISE_RUNS`); it has no replicate option. All the models
were unloaded first. `llama-swap.yaml` and `models.yaml` had the same
checksum before and after.

| Run | Status | Foreign MiB read before the load | Time (s) |
|---|---|---|---|
| 19 | dirty | 375 | 3.15 |
| 20 | dirty | 377 | 2.04 |
| 21 | dirty | 375 | 2.06 |
| 22 | dirty | 376 | 2.04 |
| 23 | dirty | 375 | 2.04 |

The command ended with "fewer than two baseline runs measured a
response". No response was measured.

What this shows:

- The fix works as designed: the foreign figure is now the memory in use
  before our model loads (375 to 377 MiB, steady), not a figure that
  includes the scratch model.
- The shipped limit of 300 MiB is still too low for this machine: with no
  model loaded and no compute process listed by `nvidia-smi`, the card
  already holds 376 MiB (the desktop session). 375 is over 300, so every
  run is dirty and the shipped example cannot run here as written.
- The settle wait behaves: the first run took about 1 s longer (3.15 s)
  because the sensor was read again until the value stopped falling; the
  next runs stopped after one extra read (2.04 s each). The value was
  already stable, so it did not wait the full 5 s.
- Each run stopped at the start check (about 2 s), so no model was
  measured and the GPU use of this check was under 1 minute.

Not changed: nothing in `src/` or `config/` (the task was to check and
report). Options for the owner: raise the example's limit above the idle
use of the desktop (for example 600 on this machine), or make the limit
relative to the reading at the start of the sitting; the second needs a
plan decision.

Resolved: the example now sets 1000 (`config/tune/ctx-kv-batch.yaml`); a
re-run at 1000 on the GPU has not been done.
