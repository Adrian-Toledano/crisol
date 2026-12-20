# Phase 7 spikes (S1 to S7)

Run on 2026-12-20 on the owner's GPU, with a throwaway llama-swap
container (same image as the stack, `v280-cuda-b13119`) on port 18081, a
copy of the config in a scratch folder, the models directory read-only and
only the 1.7B Q8_0 model. The container was removed afterwards. S5, S6
and S7 were run later the same day (see their sections). After the
reload fix (50c3283) the slow live test passed on the real GPU in 16 s.

`nvidia-smi` shows `power.draw` as `[N/A]` on this machine. Fields that
work: `clocks.sm`, `clocks.mem`, `temperature.gpu`, `memory.used`,
`utilization.gpu`. This matters for the `power_w` and
`energy_j_per_token` responses of the example experiment: they cannot be
measured from `power.draw` here; spike S2b found a working source.

## S1 Cost of one setting change

**Done.** The config copy was replaced by rename (new inode, as Crisol
does) with a changed `--ctx-size` and `--ubatch-size`. After each change
the time was taken from the rename to the first streamed content chunk of
a new request. The "reload seen" time is until llama-swap logs
"configuration reloaded".

llama-swap was started with `-watch-config` (the image flag used by the
stack). It reloads the file by polling every 2 s, with no restart of the
container. After a reload the running model is restarted with the new
command (a new health check follows), and `/props` showed the new
`n_ctx` each time (2048, 8192, 4096).

| Change | Reload seen (s) | First token from rename (s) |
|---|---|---|
| ctx 2048, ubatch 128 | 1.72 | 3.02 |
| ctx 8192, ubatch 1024 | 0.76 | 2.07 |
| ctx 4096, ubatch 256 | 0.60 | 1.91 |

The reload wait is the poll (0 to 2 s); the model reload plus the first
token adds about 1.3 s. A cold load from an unloaded state took 1.3 s.

**Conclusion:** about 2 to 3 s per setting change for the 1.7B, far under
the 60 s cut. The block keeps its planned number of runs. The applier
needs no restart, but must wait for the reload (poll the log or `/running`
and `/props`) before the first request, because a request sent right after
the rename is served by the old process.

**Not verified:** the 8B model; a change in a flag the model cannot load
with (failure path); page cache effects after a long idle time.

## S2 Cost of one sensor read

**Done.** One `nvidia-smi --query-gpu=clocks.sm,clocks.mem,temperature.gpu,memory.used,utilization.gpu,power.draw --format=csv,noheader,nounits`
call timed 20 times, then 2 x 20 streamed requests without reads and 2 x
20 with a read between chunks (at most one per 0.25 s). Short prompt,
`max_tokens` 64, thinking off, tokens/s from the `timings` of the last
chunk (`predicted_per_second`).

- One call: mean 19.4 ms, sd 0.2 ms, range 19.1 to 20.1 ms.
- Without reads: 115.2 (sd 1.4) and 116.1 (sd 1.0) tokens/s.
- With reads: 115.7 (sd 0.8) and 115.7 (sd 0.7) tokens/s.

**Conclusion:** no visible change; the difference between the means (0.5
tokens/s) is smaller than the spread within each group. A read every 0.25
s costs about 8 % of one core's time while the stream runs and does not
move tokens/s. The plan's sample period holds.

**Not verified:** each request lasted about 0.5 s, so each got only one
read (20 in total). A long request (512 tokens, about 4.5 s, about 18
reads) was not tested; the effect should be no larger, but it is
unmeasured. Reads were made from a Python subprocess call, not from
Crisol code.

## S3 Which of two repeated flags wins

**Done.** `--ctx-size 2048 --ctx-size 4096` gave `n_ctx` 4096;
`--ctx-size 4096 --ctx-size 2048` gave 2048 (read from `/props`).

**Conclusion:** the last one wins, with no error or warning. An
applier that appends a flag after the base command overrides it, but the
invalid-pair check should still avoid duplicates, since the winner is
silent.

**Not verified:** flags with several values or the `--cache-type-k`
aliases (`-ctk`). Only `/props` was read; the "n_ctx" log line was not
(llama-server logs were not shown in the llama-swap log).

## S4 Flag names and defaults of b13119

**Done.** `llama-server --help` inside the container.

| Flag | Default | Note |
|---|---|---|
| `-b, --batch-size N` | 2048 | logical batch |
| `-ub, --ubatch-size N` | 512 | physical batch |
| `-c, --ctx-size N` | 0 (from the model) | env `LLAMA_ARG_CTX_SIZE` |
| `-fa, --flash-attn [on\|off\|auto]` | auto | takes a value |
| `-ctk, --cache-type-k TYPE` | f16 | |
| `-ctv, --cache-type-v TYPE` | f16 | |
| `-t, --threads N` | -1 | `-tb` for prompt processing, same as `-t` |
| `-ngl, --n-gpu-layers N` | auto | accepts a number, `auto` or `all` |
| `-lm, --load-mode MODE` | auto | `auto`, `none`, `mmap`, `mlock`, `mmap+mlock`, `dio` |

Cache types allowed for K and V: f32, f16, bf16, f8_e4m3, q8_0, q4_0,
q4_1, iq4_nl, q5_0, q5_1.

There is no `--mlock` or `--no-mmap` flag in this build: they became
`--load-mode`. Factor definitions for them must use `--load-mode`.

Factor names of `config/tune/ctx-kv-batch.yaml`: `--ubatch-size` and
`--cache-type-k` / `--cache-type-v` are valid with the levels `f16` and
`q8_0`; `context_length` is a Crisol key (the flag is `--ctx-size`);
`--batch-size` (design example) is valid. Note that quantized V cache
needs flash attention on (the stack sets `--flash-attn on`); this was not
tested here.

**Not verified:** which pairs fail to load (the invalid-pair table needs
runs); `--help` lists only the main section, so rarely used flags were not
checked.

## S2b Where to read the real GPU power

**Done.** `power.draw`, `power.draw.instant` and `power.draw.average` are
`[N/A]` on the RTX 4060 laptop GPU (driver 595.112.07, limit 115 W). Each
candidate was read at idle and during about 10 s of generation (1.7B Q8_0,
throwaway llama-swap on port 18082, removed afterwards; GPU 96 % busy,
SM clock 2745 MHz under load). No root was used.

| Candidate | Moves with load? | Idle / load (W) | Cost per read | Verdict |
|---|---|---|---|---|
| `nvidia-smi -q -d POWER`, "Power Samples" block (Avg) | Yes | 53.7 / 89 to 98 (Max up to 100.9) | about 20 ms | Real. Use it. |
| `nvidia-smi -q -x -d POWER` | no samples in the XML | n/a | n/a | No data. |
| `--query-gpu=power.draw*` | n/a | `[N/A]` | about 20 ms | Not available here. |
| `nvidia-smi dmon -s p` | n/a | `-` | n/a | Not available here. |
| NVML `nvmlDeviceGetSamples(TOTAL_POWER)` | Yes | 53.9 / 89.3 mean (Max 100.0) | 0.4 to 1.5 ms | Same numbers as the block; needs a new dependency, so not used. |
| NVML `nvmlDeviceGetPowerUsage` | n/a | Not Supported | n/a | No. |
| NVML `nvmlDeviceGetTotalEnergyConsumption` | n/a | Not Supported | n/a | No. |
| hwmon / `/proc/driver/nvidia` | n/a | no GPU power entry (hwmon: acpitz, nvme, iwlwifi, coretemp) | n/a | No. |

The "Power Samples" block is what NVML reports as the total power
samples: about 119 samples over a 2.4 s window, so `Avg` is a moving mean
with a lag of about 1.2 s. In a few seconds it went from 54 W to 89 W
(first read after the load began) and settled at 91 to 98 W; after the load
it fell back to 56 to 64 W within 3 s. The magnitude is plausible (idle
about half of the 115 W limit, load near it). The block needs no root and
the call takes 0.02 s. Reading it at the 0.25 s sample period costs one more
call per sample.

**Conclusion:** the sensor uses the `Avg` of "Power Samples" when
`power.draw` is `[N/A]`. Short peaks are smoothed out, and the early part of
a run reads lower than the true draw, so the energy per token of a very
short request is biased low; the runner's warm-up samples reduce this.

**Not verified:** other GPUs or drivers; whether the lag matters for 0.5 s
requests (it does: a request shorter than the 2.4 s window never shows its
own full power).

## S7 Context size that `/props` reports

**Done (recorded 2026-12-20, 12:20 to 12:22).** A throwaway container
(image of the stack, `--entrypoint /app/llama-server`, port 18090, models
read-only, 1.7B Q8_0, `--n-gpu-layers 99 --parallel 1 --jinja`, K and V
f16) was started once per row, `n_ctx` read from
`default_generation_settings.n_ctx` of `/props`, then the container was
removed. The log line `llama_context: flash_attn = disabled` confirmed
that `--flash-attn off` took effect.

| `--ctx-size` asked | `/props` n_ctx, fa on | `/props` n_ctx, fa off |
|---|---|---|
| 2048 | 2048 | 2048 |
| 2896 | 3072 | 3072 |
| 3000 | 3072 | 3072 |
| 4096 | 4096 | 4096 |
| 4100 | 4352 | 4352 |
| 8000 | 8192 | 8192 |

**Conclusion:** the server rounds up to a multiple of **256** with flash
attention on **and** off. The earlier inference (32 with flash attention
off) was wrong: 2896 gives 3072, not 2912. `context_matches` in
`reload_check.py` accepts the asked size or the size rounded up to 256, so
it accepts every value in the table. No change to `src/` is needed for
this. (The KV cache is allocated for the rounded size: the log said 3072
cells for 2896.)

**Not verified:** the rounding with `--parallel` above 1 (the server may
split the context per slot and report a different `n_ctx`); the 8B model
(the padding comes from the llama.cpp context, not the model).

## S5 KV cache size, formula against the server log

**Done (recorded 2026-12-20, 12:21 to 12:22).** Same throwaway server as S7
(1.7B Q8_0, flash attention on, `--ctx-size` a multiple of 256). The
"measured" value is the `CUDA0 KV buffer size` line of the load log
(`--log-verbosity 4` is needed: the default log does not print it). The
"formula" value is `kv_bytes` of `kv_estimate.py` fed with the GGUF header
of the same file (224 KV heads over 28 layers, key and value length 128).
Both in MiB.

| K / V type | ctx | Formula | Measured | Error |
|---|---|---|---|---|
| f16 / f16 | 2048 | 224.0 | 224.00 | 0.00 % |
| f16 / f16 | 4096 | 448.0 | 448.00 | 0.00 % |
| f16 / f16 | 16384 | 1792.0 | 1792.00 | 0.00 % |
| q8_0 / q8_0 | 2048 | 119.0 | 119.00 | 0.00 % |
| q8_0 / q8_0 | 4096 | 238.0 | 238.00 | 0.00 % |
| q8_0 / q8_0 | 16384 | 952.0 | 952.00 | 0.00 % |
| q4_0 / q4_0 | 2048 | 63.0 | 63.00 | 0.00 % |
| q4_0 / q4_0 | 4096 | 126.0 | 126.00 | 0.00 % |
| q4_0 / q4_0 | 16384 | 504.0 | 504.00 | 0.00 % |
| q8_0 / f16 (mixed) | 4096 | 343.0 | 343.00 | 0.00 % |

The same size appeared with flash attention off (f16, 4096: 448 MiB).
Whole-process VRAM (`nvidia-smi memory.used`, includes the 705 MiB the
rest of the desktop holds) went from 2837 to 4417 MiB between 2048 and
16384 with f16, a rise of 1580 MiB against 1568 MiB of KV; with flash
attention off the same 4096 run used 100 MiB more than with it on (compute
buffer), so the KV formula is not the whole VRAM bill.

**Conclusion:** the formula is exact (0 % error) for the K and V types
tried, mixed types included, as long as the context is the one the server
allocates. The server allocates the context rounded up to 256 (S7): asked
2896 it logged 3072 cells and a 336 MiB buffer, while the formula with 2896
gives 316.75 MiB (-5.7 %). The error is at most 255 tokens of cache (at
most 255 / ctx of the total: 12 % at 2048, 1.6 % at 16384).

**Finding (fixed in 0.7.1: `padded_context` is shared):** `kv_estimate` and the
fit check should round the context up to 256 before the formula, with the
same rule as `padded_context` in `reload_check.py` (move it to a shared
place), or label the estimate as a lower bound for sizes that are not
multiples of 256.

**Not verified:** the 8B model (a different geometry, same formula), models
with sliding-window layers or a different K/V length (the log lists the
buffer per cache), other cache types (`q5_0`, `q5_1`, `q4_1`, `iq4_nl`,
`bf16`, `f32`).

## S6 Noise of this machine

**Done (recorded 2026-12-20, 12:24 to 12:33).** `crisol tune noise` as
shipped, four times in a row with the shipped example
`config/tune/ctx-kv-batch.yaml` (the name changed per repeat so each
repeat started its own folder; the model is the 1.7B Q8_0), against a
throwaway llama-swap on port 18091 (`-watch-config`, flash attention on,
K and V q8_0, scratch `models.yaml`, nothing of the user's stack touched).
Each repeat is 5 baseline runs (the setting of the model, 16384 context),
each restarting the server, with 512 tokens, 3 requests and 1 warm-up
request. 20 runs in all, 16 degrees of freedom for the pooled
pure-error estimate. The desktop held 640 to 700 MiB of VRAM.

| Response | Mean | Pooled sd | CV | Range of the 4 repeat means |
|---|---|---|---|---|
| gen_tps (tokens/s) | 109.0 | 1.06 | 1.0 % | 108.8 to 109.3 |
| vram_used_mb | 3596 | 8.0 | 0.2 % | 3590 to 3603 |
| power_w | 102.4 | 0.40 | 0.4 % | 101.9 to 102.7 |
| gpu_temp_c | 65.8 | 2.8 | 4.3 % | 62.4 to 67.8 |
| energy_j_per_token | 0.937 | 0.0089 | 0.9 % | 0.932 to 0.942 |

The smallest effect the design can see, as `tune noise` printed it for each
repeat of 5 runs: tokens/s 0.82 to 1.83 (0.8 to 1.7 % of the mean), VRAM 3
to 18 MiB, power 0.35 to 0.70 W, energy 0.007 to 0.016 J/token (0.7 to
1.7 %), temperature 2 to 6 C.

First-token time, warm (model already loaded, short prompt, 8 tokens):
three sets of 8 requests gave means of 26.6, 26.7 and 26.8 ms with an sd of
1.0 to 1.4 ms. The tune runner does not record first-token time as a
response, so this was measured by a separate script, not by `tune`.

Cost of a setting change, repeated (a script of this spike, not `tune`):
the config file was replaced by rename with a new `--ctx-size` eight times
(2048, 4096, 8192, 3072, 6144, 2560, 5120, 3584) and the clock stopped when
`/props` reported the new size and a streamed request returned its first
chunk. Mean 2.90 s, sd 0.27 s, range 2.24 to 3.11 s. The "reload seen"
part was 2.84 to 3.04 s (the first change 2.2 s) and the first token after
it took 20 to 80 ms more. This matches S1 (2 to 3 s).

**Conclusion:** on this machine an effect must exceed about **1.4 tokens/s
(1.3 %)** to be told from noise with one 5-run baseline (use 2 sd of the
pooled 1.06 as a rule: about 2 tokens/s for a single comparison of two
means of 3 runs), about 8 MiB of VRAM, 0.6 W of power, 0.015 J/token of
energy and 6 C of temperature. Within a repeat the means agreed to 0.5
tokens/s, so the drift between repeats was no larger than the noise. The
temperature is a poor response: it climbed from 56 to 69 C inside each
repeat (the next run starts at the cooldown limit), so its sd is mostly
drift.

**Finding (fixed in 0.7.1: the baseline is read before the scratch model
loads):** with the shipped example
(`abort_if_foreign_gpu_mb_over: 300`) **every run is marked dirty** and
`tune noise` fails with "fewer than two baseline runs measured a response".
`start_state.py` reads the total used VRAM (`reading.mem_used_mb`) after
`wait_for_reload` has already loaded the scratch model, so the run's own
3.5 GB counts as foreign use (the dirty record showed `foreign_gpu_mb`
3594). A limit of 1000 was dirty too; only a limit above the model's size
(8000 here, as the slow live test uses) lets runs through. The shipped
example needs a limit that works, or the check must subtract the model's
own use (read the memory before the load, or ask the server's process).
The numbers above are from runs with the limit at 8000, the one change to
the shipped file. The desktop held 640 to 700 MiB, so the limit did not
hide a foreign program.

**Not verified:** the 8B model; first-token time under a long prompt;
the noise of settings far from the baseline (noise may grow with ctx or
with quantized cache); runs started from a cold machine (the GPU was 39 C
at the start); `power.draw` sources other than the S2b block.
