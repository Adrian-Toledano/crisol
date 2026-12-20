# Phase 7 spikes (S1, S2, S3, S4)

Run on 2026-12-20 on the owner's GPU, with a throwaway llama-swap
container (same image as the stack, `v280-cuda-b13119`) on port 18081, a
copy of the config in a scratch folder, the models directory read-only and
only the 1.7B Q8_0 model. The container was removed afterwards. S5 and S6
were not run.

`nvidia-smi` shows `power.draw` as `[N/A]` on this machine. Fields that
work: `clocks.sm`, `clocks.mem`, `temperature.gpu`, `memory.used`,
`utilization.gpu`. This matters for the `power_w` and
`energy_j_per_token` responses of the example experiment: they cannot be
measured here.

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
