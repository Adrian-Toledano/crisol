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
