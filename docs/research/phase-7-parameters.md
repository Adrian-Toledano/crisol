# Research: Phase 7 inputs and outputs (what we can change, what we can measure)

Date: 2026-12-19. Status: DRAFT for the user's review. Nothing built, no code proposed.
Plan: `docs/plan.md`, "Phase 7" (placeholder). Earlier research this builds on:
`docs/research/tuning-and-benchmarks.md` (search space, power, nvidia-smi fields) and
`docs/research/phase-6-benchmarks.md` (bench spikes). ADR-0032 fixes the bench CSV schema.

Tags: `[verified-local]` = run or read on this machine on 2026-12-19. `[verified-doc]` = read in
the cited page. `[earlier]` = taken from `tuning-and-benchmarks.md`, not rechecked.
`UNVERIFIED` = not checked. Machine: RTX 4060 8 GB (desktop, power limit 115 W, range 90 to
115 W `[verified-local]`), i7-8700 (6 cores, 12 threads), 62 GB RAM, Linux. Runtime:
llama-swap `v280-cuda-b13119` in Docker `[verified-local]`. Models: `qwen3-1.7b-q8_0`
(default), `qwen3-8b-q4_k_m`.

## 0. How a setting reaches the server today

| Path | What it holds | Edited with | Takes effect |
|---|---|---|---|
| `config/models.yaml` `shared.base` | Flags for every model: `--n-gpu-layers 99 --flash-attn on --cache-type-k q8_0 --cache-type-v q8_0 --parallel 1 --jinja --threads 6` | by hand, then `crisol model apply` | next load of each model |
| `config/models.yaml` model `flags`, `context_length`, `ttl` | Per-model raw flags, `--ctx-size`, idle unload time | by hand or `crisol model` commands | next load |
| `presets:` under a model | Name to `{flags, context_length, ttl}`. Served as `<id>:<name>`. Flags are appended after the base flags | by hand, then `crisol model apply` | next load of that preset id |
| Per-request body | Sampling, `max_tokens`, think switch, `cache_prompt` | the client (`crisol bench` sets `think`, `max_tokens`, `cache_prompt: false`) | per call, no reload |
| `deploy/runtime/llama-swap.yaml` | Generated from the above. Do not edit | generated | n/a |

Facts from the code `[verified-local]`: a preset accepts only the keys `flags`,
`context_length`, `ttl` (`PRESET_KEYS` in `registry/fields.py`). `flags` is a list of raw
llama-server flag lines, so any llama-server flag a preset appends can be set today. The base
`--ctx-size` is not allowed inside `flags`; use `context_length`. A flag that already appears in
`shared.base` (for example `--threads 6`) is repeated, not replaced, when a preset adds it. Which
value wins depends on llama-server's parser: UNVERIFIED. A Phase 7 run would need to change the
base flag or know the rule.

## 1. INPUTS (factors we can change)

Cost classes: **R** = needs a model reload (about 3 to 15 s for the 1.7B, longer for the 8B;
`load_s` in the CSV), **Q** = per request, no reload (cheap).

### 1a. Server flags (llama-server in the llama-swap `cmd`)

"Today" says whether a preset or `crisol model apply` can already set it. Everything here is
reachable today by writing it as a preset `flags` line, with the caveat in section 0.

| Factor | Type | Levels for this card | Cost | Mainly affects | Today |
|---|---|---|---|---|---|
| `--ctx-size` (preset `context_length`) | integer, by hand | 4096, 8192, 16384 (current), 32768, 40960 (agent) | R | VRAM (KV cache grows linearly); small effect on speed at depth | preset field exists |
| `--n-gpu-layers` | integer | 99 (all) for both models. 1.7B Q8 and 8B Q4 fit in 8 GB. Lower values only to measure the offload cost | R | Speed (big drop for each layer on CPU), VRAM | flag in preset |
| `--flash-attn` | categorical on/off/auto | on, off | R | Speed at depth, compute buffer. V-cache quantization needs it `[earlier]` | flag in preset |
| `--cache-type-k` / `--cache-type-v` | categorical | f16, q8_0 (current), q4_0 | R | KV VRAM (q8_0 is about half of f16), small speed effect, possible quality loss at q4 | flag in preset |
| `--batch-size` (`-b`) | integer | 512, 1024, 2048 (default), 4096 | R | Prompt speed, compute buffer | flag in preset |
| `--ubatch-size` (`-ub`) | integer | 128, 256, 512 (default), 1024, 2048 | R | Prompt speed, compute buffer VRAM | flag in preset |
| `--threads` (`-t`) | integer | 4, 6 (current), 12. Little effect when all layers are on GPU `[earlier]` | R | Decode speed only if weights are on CPU; CPU heat | base flag, edit shared |
| `--threads-batch` (`-tb`) | integer | 6, 12 | R | Prompt speed on CPU path | flag in preset |
| `--parallel` (`-np`) | integer | 1 (current), 2, 4 | R | Throughput under concurrency; each slot adds KV. The single-stream bench would not show a gain | base flag |
| `--poll` | integer 0..100 | 0, 50 (default), 100 | R | CPU burn vs latency `[earlier]` | flag in preset |
| Load mode (`--mlock`, `--no-mmap`; newer builds `-lm`) | categorical | mmap (default), mlock | R | Load time, page-fault stalls. RAM is ample. Name differs by build, check `--help` of b13119 | flag in preset |
| `--no-kv-offload` | boolean | off (default), on | R | Saves VRAM, slower | flag in preset |
| `--cache-reuse`, `--cache-ram`, `--cache-prompt` (server side) | integer / boolean | defaults | R / Q | Prompt re-use between requests. See risks | flag in preset |
| Speculative decoding: `--spec-type`, `-md` draft model, `--spec-draft-n-max`, `--spec-draft-n-min` | categorical + integer | off; n-gram type (no extra model); draft model only for the 8B (a small Qwen3 as draft) | R | Generation speed when text is predictable. Metrics exist: `llamacpp:spec_decode_*` `[verified-doc]` | flag in preset. Flag names changed between builds, check b13119 `--help`: UNVERIFIED |
| Rope / YaRN scaling | categorical | model default | R | Long-context quality | Out of scope: do not tune `[earlier]` |
| Multi-GPU, NUMA, CPU affinity, HTTP threads | n/a | n/a | n/a | None on this machine | Out of scope |

Not one of these needs sudo.

### 1b. Per-request sampling and generation (no reload)

| Factor | Type | Levels | Cost | Mainly affects | Today |
|---|---|---|---|---|---|
| `temperature` | continuous | 0, 0.3, 0.7 (Qwen3 default area) | Q | Quality, repeat spread. Not speed | Request body. Where the client takes it from: UNVERIFIED |
| `top_p`, `top_k`, `min_p` | continuous / integer | model defaults; a few variants | Q | Quality, diversity | Request body (names `[verified-doc]` for `/completion`) |
| `repeat_penalty` | continuous | 1.0, 1.1 | Q | Quality, loops | Request body |
| `max_tokens` (`n_predict`) | integer | 128 (bench cases), 256, 512 | Q | Length of the timed generation; truncation | Bench case field |
| `think` on/off | boolean | on, off | Q | Tokens per answer (thinking inflates them), quality, wall time | Bench option `--think/--no-think`, recorded in the CSV |
| `seed` | integer | fixed | Q | Repeatability | Request body. Whether Crisol sends one: UNVERIFIED |
| `cache_prompt` | boolean | false in bench | Q | Whether a repeat hits the prompt cache | Bench sets false (ADR-0032) |

Advice: sampling factors change quality, almost not speed (llama-bench even excludes sampling
time `[earlier]`). Keep them fixed per task and tune them only in a quality-focused study.

### 1c. Hardware knobs

| Factor | Needs root? | Status |
|---|---|---|
| GPU power limit (`nvidia-smi -pl`, 90 to 115 W) | Yes. Resets on reboot or driver unload unless persistence mode (also root) `[earlier]` | OUT of scope. Crisol will not use sudo. Only if the user sets it by hand before a run and writes the value in the run record. Then it is a recorded condition, not a factor Crisol controls |
| Graphics or memory clock lock (`-lgc`, `-lmc`) | Yes | OUT of scope, same rule |
| Fan speed | Setting needs X and Coolbits, not nvidia-smi | OUT of scope |
| Cooldown between runs (wait until `temperature.gpu` is under a target) | No | In scope as a controlled condition, not a factor |
| `--prio` of the server process | No up to 1; 2 and 3 can stall the desktop | Skip |

Consequence: power and temperature are OUTPUTS here, not inputs. The user's example "tokens/s
over power" is then answered by comparing configurations on watts and joules per token (section 2),
not by sweeping a power cap.

### 1d. Workload (block or noise factor, not tuned)

| Factor | Type | Levels | Cost | Notes |
|---|---|---|---|---|
| Prompt length (input tokens) | integer | the existing `short` (few tokens) and `long` (about 2000) cases | Q | Prompt speed is only meaningful on long prompts (S3 of phase-6 research). Hold fixed or treat as a block |
| Output length | integer | `max_tokens` 128 | Q | Hold fixed. Decode speed drops slightly with depth |
| Context fill at start | integer | empty (bench) | Q | KV size does not matter if the window is empty; a filled window is a different test |
| Task type (chat, tool call, code) | categorical | defined by the eval sets | Q | The "task" in "optimum preset for a task" |

## 2. OUTPUTS (responses we can measure)

Noise is from the Phase 6 spikes (`phase-6-benchmarks.md` S3) where measured, else marked.

| Output | Unit | How to measure | Noise | Cost | In bench CSV today? |
|---|---|---|---|---|---|
| Prompt eval speed | tok/s | `timings` of the final stream chunk (`prompt_per_second`). Long case only | Low (about 1% on 1.7B; 5% first-run effect on 8B) | Free | Yes: `prompt_tps`, `prompt_spread_pct` |
| Generation speed | tok/s | `timings.predicted_per_second`; median of repeats | Low (about 1% spread; one unexplained 7% outlier) | Free | Yes: `gen_tps`, `gen_spread_pct`, `repeats` |
| Server prompt time | s | `timings.prompt_ms` | Low | Free | Yes: `ttft_s` (name misleading, ADR-0032) |
| Time to first token (user wait) | s | Client clock, request to first chunk with text | Low to medium (network is local) | Free | Yes: `wall_ttft_s` |
| Model load time | s | Wall time of the warmup request when the model was idle | Medium; includes the warmup prompt and disk cache state (a second load reads from the page cache) | One reload | Yes: `load_s` (approximate) |
| VRAM in use after a case | MiB | `nvidia-smi --query-gpu=memory.used` (read through the hardware detector) | Low (about 5 MiB over a reply, S2) | Free | Yes: `vram_after_case_mb`; baseline `vram_baseline_mb` |
| Model's own VRAM | MiB | `vram_after_case_mb - vram_baseline_mb` (baseline includes 450 to 650 MiB of desktop) | Low, but the desktop moves | Free | Derivable from two columns |
| Free VRAM | MiB | `memory.total - memory.used` (`memory.free` also exists `[verified-local]`) | Low | Free | Not stored. Derivable from `vram_after_case_mb` and the card size (8 GB) |
| KV cache size (allocated) | MiB | Compute: layers x KV heads x head dim x 2 x bytes per element x ctx. Qwen3-1.7B: 28 layers, 8 KV heads, head dim 128; Qwen3-8B: 36, 8, 128 (from memory of the model cards: UNVERIFIED, read them from the GGUF). Check with the load log line "KV buffer size". Check against data: the 40960 vs 16384 `agent` preset used 1561 MiB more; the formula with q8_0 (34 bytes per 32 values) gives about 1428 MiB, the rest is the larger compute buffer `[verified-local]` for the VRAM numbers, formula UNVERIFIED | Deterministic | Free | No |
| KV cache in use / free KV fraction | fraction | `/slots` shows `n_ctx` and `is_processing` `[verified-doc]`, but `n_past` was not listed in the README text I read. The `/metrics` page (needs `--metrics`) lists no KV usage metric in the current README `[verified-doc]`; older builds had one: UNVERIFIED for b13119. Tokens in use can be computed instead: prompt tokens + generated tokens, from `usage` in the reply, divided by `ctx` | Deterministic when computed | Free | No. `ctx` is stored; token counts are not |
| Answer length | tokens | `usage.completion_tokens` or `timings.predicted_n` (open item 3 of phase 6: was whether it is in `Timings`) | Medium (model chooses) | Free | `crisol bench eval` reports answer length; the speed CSV does not store it: UNVERIFIED |
| GPU power draw | W | `nvidia-smi --query-gpu=power.draw` (also `power.draw.instant`, `power.draw.average`) polled while generating | Medium (varies in a reply: prompt phase near the cap, decode lower) | Background poll | No |
| GPU temperature | C | `temperature.gpu` polled. `temperature.memory` is N/A on this card `[earlier]`. `temperature.gpu.tlimit` also exists in the help text `[verified-local]` | Low per sample, but depends on the start state and room | Background poll | No |
| GPU clocks | MHz | `clocks.sm`, `clocks.mem` | Medium | Background poll | No |
| Throttle reasons | flags | `clocks_event_reasons.active` or the single flags (`sw_power_cap`, `hw_thermal_slowdown`, `sw_thermal_slowdown`, `hw_slowdown`); microsecond counters `clocks_event_reasons_counters.*` give totals without fast polling `[verified-local]` | Low | Poll, or read counters before and after a run | No |
| GPU utilization | % | `utilization.gpu`, `utilization.memory` | Medium | Background poll | No |
| Energy per token | J/token | Mean `power.draw` x generation time / tokens generated; for the whole case, mean power x wall time / (prompt + generated tokens) as a second figure. Prompt and decode phases should be reported separately because they draw differently `[earlier]`. NVML total energy counter would be exact, but it is UNVERIFIED for this card and needs a dependency | Medium (inherits the power noise; 1 Hz sampling on a 1 to 3 s reply is too coarse) | Derived | No |
| CPU use | % | `/proc/stat` or `psutil`-free read of `/proc` | Medium | Cheap, no root | No |
| CPU temperature | C | `/sys/class/thermal` or `/sys/class/hwmon`; on this machine whether the i7-8700 sensors are readable without root: UNVERIFIED | Low | Cheap | No |
| RAM use | MiB | `/proc/meminfo` or the container's RSS (`docker stats`, needs the Docker socket) | Low | Cheap | No |
| Speculative acceptance | ratio | `llamacpp:spec_decode_num_accepted_tokens_total` / `..._draft_tokens_total` (`--metrics` needed) `[verified-doc]` | Medium | Cheap | No. Only relevant if speculative decoding is a factor |
| Quality pass rate | count over n, with 95% Wilson range | `crisol bench eval` on IFEval, GSM8K, BFCL subsets | High: at n=20 the half-width is about 20 points near 50% (1.96 x sqrt(p(1-p)/n)) | Minutes per entry (about 20 min for three entries at `--limit 20`, plan Phase 7 note) | Separate quality CSV, not `bench.csv` |
| Paired difference in quality | sign test p-value | `crisol bench eval compare` on the same items | High at 20 items; only large effects show | Computed from two result sets | Yes, in `bench eval compare` |

Existing `bench.csv` columns `[verified-local]`: `at, model, case, prompt_tps, gen_tps, ttft_s,
peak_vram_mb` (legacy, now empty), `flags_fingerprint, think, ctx, preset, vram_baseline_mb,
server_build, repeats, gen_spread_pct, prompt_spread_pct, vram_after_case_mb, wall_ttft_s, load_s`.

### Which outputs need sampling during the run

| Output | Sampling method | Notes |
|---|---|---|
| Power, temperature, clocks, utilization, throttle flags | Background poll of one `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` call every 0.5 to 1 s, from request start to last token. Keep timestamps with each row | Process start cost per call is fine at 1 Hz. At 1.7B with 128 tokens a reply lasts about 1.2 s, so one 1 Hz sample is not enough. Options: longer replies (`max_tokens` 512 or more, about 5 s), several back-to-back requests in one window, or 0.2 to 0.5 s polling. Whether nvidia-smi loop mode `-lms` keeps up at 200 ms: UNVERIFIED |
| Energy counters | Read `clocks_event_reasons_counters.*` before and after | No fast polling needed |
| VRAM | One reading after the case (S2 showed polling adds nothing) | Already done |
| Tokens in use / KV fraction | From `usage` in the reply | No sampling |
| CPU, RAM | Same background poll window | Optional |

## 3. Trade-offs and interactions

### 3a. Outputs in tension

| Pair | Why (evidence) |
|---|---|
| Generation speed vs KV cache VRAM | A bigger `--ctx-size` or an f16 KV type raises VRAM. Speed barely changes at an empty window. The 40960 window cost 1561 MiB for no visible speed change (110 to 116 tok/s against 109 to 117) `[verified-local]` |
| KV type (q8_0, q4_0) vs quality | Lower precision frees VRAM; quality loss is small at q8_0 and larger at q4 `[earlier]`, not measured here |
| Prompt speed vs VRAM | A larger `--ubatch-size` grows the compute buffer; gain is on prompt speed, not decode `[earlier]` |
| Speed vs power and heat | Prefill is compute-bound and follows the power cap; decode is memory-bound and draws less `[earlier]`. So the tokens/s vs watts curve differs by phase. Nothing was measured on the 4060 |
| Speed vs energy per token | Decode is far less energy-efficient per token than prefill `[earlier, one forum figure]`; J/token is dominated by decode |
| Speculative decoding: speed vs VRAM and acceptance | Gains only if acceptance is high; costs a second model's VRAM. On 8 GB this is tight for the 8B `[earlier]` |
| Thinking on vs wall time and quality | More tokens per answer, usually better reasoning; tok/s is unchanged but time per answer rises |
| Quality vs everything | At 20 items, quality cannot detect a small loss, so a "cheap" change (smaller KV type) may look free when it is not. Report the range |
| `mlock` vs RAM and load time | Pins RAM; 62 GB makes it feasible. Faster steady state, little change in tok/s when all layers are on GPU |

### 3b. Input pairs that interact

| Pair | Interaction |
|---|---|
| `--ctx-size` x KV type | VRAM is their product: bytes per token x window |
| `--flash-attn` x `--cache-type-v` | A quantized V cache needs flash attention `[earlier]`; keep them linked (off with q8_0 V is invalid or slow) |
| `--batch-size` x `--ubatch-size` | `ubatch` must not exceed `batch`; both set compute-buffer size |
| `--n-gpu-layers` x `--threads` | Threads matter only when layers sit on CPU. At 99 layers on GPU a thread sweep will show an effect near zero. That is a result, but it is a wasted factor |
| `--ctx-size` x `--parallel` | Each slot gets its share of the window or its own KV, depending on the build: UNVERIFIED for b13119 |
| `--ctx-size` / `--n-gpu-layers` x model | The 8B Q4 already uses about 6.4 GiB; headroom for KV is small, so ctx and KV type interact strongly there and little for the 1.7B (3.4 GiB) |
| Prompt length x prompt speed | Short prompts give meaningless prompt tok/s; use the long case |
| `think` x `max_tokens` | Thinking eats the token budget and can truncate the answer |
| Temperature x repeat spread | A non-zero temperature changes output length, so tok/s over a fixed `max_tokens` is fine but time per answer is not |

## 4. Gaps, needs and risks

### 4a. What the bench does not measure yet

- Power draw, temperature, clocks, utilization, throttle state, energy per token (no background
  sampler exists; ADR-0032 rejected polling for VRAM only, for good reason).
- KV cache size, tokens in use, and free KV fraction.
- Answer length and tokens per answer in the speed CSV.
- CPU load, CPU temperature, RAM.
- Speculative acceptance rate (only if speculative decoding enters).
- Prompt speed on more than one prompt length.
- Where temperature and seed come from in the bench request, and the order flags win in a preset.

### 4b. What Phase 7 would need (no design here)

- A written list of factors with levels, and a list of responses, per task. This page is the first
  draft of both.
- A way to name a run's conditions (all the factor levels, plus start temperature and any
  power limit the user set by hand) in the result row.
- A power and temperature sampler running while a request streams.
- A way to apply a factor setting without hand-editing the YAML (presets already carry the flags).
- Quality runs kept to the fast mode the user chose (`--no-think --limit 20`), reported with ranges.

### 4c. Risks

| Risk | Why it matters | Mitigation seen in the evidence |
|---|---|---|
| Thermal throttling between runs | The card heats over a sequence of runs; later runs get lower clocks, which looks like a factor effect | Record `temperature.gpu` and throttle reasons per run; wait for a start temperature under a target; randomize run order rather than going in sequence |
| Run order and drift | Time trends (heat, background load) confound the factor | Randomize order; repeat the baseline at the end |
| Prompt cache effects | Chat keeps llama-server's prompt cache; repeats hit it and show near-zero prompt time | The bench sends `cache_prompt: false` (ADR-0032); keep it. Also check server-side `--cache-ram` and `--cache-reuse` are not factors by accident |
| OS file cache | A first load after boot reads from disk; later loads hit the page cache, so `load_s` shrinks | Discard the first load, or treat load time as noisy |
| Docker and llama-swap restarts | A restart changes the build, port and loaded state; `crisol model apply` unloads running models | Record `server_build` (exists); each run starts cold, as the bench does with `unload_all` |
| The user's other work on the PC | The desktop and other programs use 450 to 650 MiB of VRAM and GPU time, and CPU/RAM load | Record the idle baseline (exists); the user said fast runs only; a run is a hint, not proof. Flag a run when baseline VRAM or start temperature differs from the others |
| Short replies and slow sampling | A 128-token reply on the 1.7B lasts about 1.2 s | Longer outputs or faster polling, see section 2 |
| Small quality samples | n=20 cannot see small differences | Report the range; call a change better only if the sign test says so (the existing rule) |
| Flag names differ by build | Newer builds renamed several flags `[earlier]` | Read `--help` of the pinned build `b13119` before listing levels |
| Wear folklore | No field evidence for a consumer GPU lifetime gain from tuning `[earlier]` | Treat temperature as a measured output and a safety ceiling, not as a lifetime claim |

## 5. What I could not verify

- Whether `/metrics` in b13119 exposes any KV cache usage, and whether `/slots` reports tokens in
  use. The current README text I read lists neither (README read from `master`, not from b13119;
  the page was 163,000 characters and I read the first 100,000).
- The flag names and defaults of b13119 (needs `llama-server --help` inside the container).
- Which of two repeated flags wins when a preset repeats a base flag.
- Qwen3 layer, KV-head and head-dimension numbers (from memory; read from the GGUF).
- Whether CPU temperature sensors are readable without root on this machine.
- The llama-swap wiki page did not describe its own `/metrics`, `/running` or `/unload`
  endpoints; Crisol already uses the running and unload paths, so see the code and ADR-0028.
- Whether nvidia-smi can poll at 200 ms reliably; whether the NVML energy counter works on this card.
- Any effect size of power, temperature or flags on the RTX 4060; all effects above are
  mechanisms or other cards' data, not measurements here.

## Sources

- llama.cpp server README (flags, `/metrics`, `/slots`, request options, speculative flags):
  https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md
- llama-swap configuration wiki (macros, `cmd`, `ttl`, `healthCheckTimeout`):
  https://github.com/mostlygeek/llama-swap/wiki/Configuration
- nvidia-smi query fields: `nvidia-smi --help-query-gpu` run on this machine (driver 595.112.07),
  and the sources listed in `docs/research/tuning-and-benchmarks.md` section "Sources".
- Local files: `config/models.yaml`, `deploy/runtime/llama-swap.yaml`,
  `src/crisol/infrastructure/registry/fields.py`, `src/crisol/domain/bench.py`,
  `src/crisol/application/bench/results_csv.py`, `docs/adr/0032-bench-csv-schema-and-vram-method.md`.
