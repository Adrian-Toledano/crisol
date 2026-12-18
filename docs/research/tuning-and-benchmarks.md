# Research: benchmarks (Phase 6) and constrained tuning (Phase 7)

Retrieved: 2026-12-17. Scope: facts to decide the design of Phases 6 and 7.
Hardware per `docs/plan.md` §10: RTX 4060 8 GB, i7-8700, 64 GB DDR4, PCIe 3.0.

Confidence tags: `[verified-primary]` = read in official docs, source code or on
this machine. `[secondary]` = blog, forum, news or a search summary of a paper.
`[unverified]` = could not confirm.

Source links are listed at the end of each section as `S<n>`; the full list is in
the "Sources" section.

## 0. Desktop or laptop? (plan §10 is silent)

The plan does not say. Evidence from this machine (read-only queries, no GPU load):

- `/sys/class/dmi/id/chassis_type` = 3 (Desktop) and `/sys/class/power_supply` is
  empty (no battery). [verified-primary, local]
- `nvidia-smi` reports `NVIDIA GeForce RTX 4060`, driver 595.112.07,
  power limit 115 W (min 90 W, max 115 W, default 115 W). A laptop part would show
  a different, lower range. [verified-primary, local]
- `temperature.memory` returns `N/A`. [verified-primary, local]
- PCIe reads gen 1, x8 at idle (the link downshifts when idle; re-check under load).
  [verified-primary, local]

Conclusion: desktop. The 90 C figure below therefore applies (NVIDIA publishes none
for laptop chips, per a secondary summary).

## 1. Tuning search space (llama.cpp / llama-server)

Source for names and defaults: current `master` `tools/server/README.md` and
`tools/llama-bench/README.md` (S1, S2) [verified-primary]. Flag names change between
releases (see "Disagreements" below), so pin a build and read that build's `--help`.
"Effect" columns are my reading of the docs plus the community evidence in S3, S10;
numeric effects are NOT measured on your card.

| Parameter | What it does | Speed | VRAM | Quality | Range to search |
|---|---|---|---|---|---|
| `-ngl / --gpu-layers` (`auto`, `all`, N) | Layers kept in VRAM | Big: each layer left on CPU costs speed | Linear in layers | None | `all` for dense; computed for MoE |
| `-ncmoe / --n-cpu-moe N` | MoE expert weights of first N layers stay on CPU | Biggest lever for MoE on 8 GB (plan §Q&A cites 4-9 to 33-40 tok/s, secondary) | Lowers VRAM as N rises | None | 0 to n_layers, step 2-4 |
| `-cmoe / --cpu-moe` | All experts on CPU | Slower than partial | Lowest | None | on/off |
| `-ot / --override-tensor PAT=TYPE` | Pin tensors by regex to a buffer type | Finer control than n-cpu-moe | Yes | None | Presets only (llama-optimus uses presets, S12) |
| `-ncffn / --n-cpu-ffn N` | Dense FFN of first N layers on CPU | Trade speed for VRAM | Lowers | None | 0..N (new, niche) |
| `--moe-cache-mib`, `--moe-cache-cpu-share`, `--moe-cache-fit` | GPU cache for CPU-resident experts (new in master README) | Possibly large for MoE | Uses VRAM | None | 0 to ~1000 MiB. New; verify exists in your pinned build |
| `-c / --ctx-size` | Context window | Slight (attention cost grows) | KV cache linear in ctx | Too small truncates | 4k, 8k, 16k, 32k (fixed by use case, not a free knob) |
| `-ctk / -ctv` (`f16`, `q8_0`, `q4_0`, ...) | KV cache element type | Small; can help at long ctx | q8_0 about half of f16 | Small loss at q8_0; larger at q4 (not measured here) | f16, q8_0, q4_0. V-cache quantization needs flash attention |
| `-fa / --flash-attn on/off/auto` | Fused attention | Faster at depth; 4060 Ti row: pp512 3394 to 3803 (S3) | Less compute buffer | Same maths | on/off |
| `-b / --batch-size` | Logical batch (default 2048) | Prompt speed | Compute buffer | None | 512-4096 |
| `-ub / --ubatch-size` | Physical batch (default 512) | Prompt speed, esp. with offloaded experts | Compute buffer grows | None | 256-2048 |
| `-t / --threads` | CPU threads for decode | Matters when weights are on CPU. Plan uses 6 (physical cores) | None | None | 4-6 (maybe 12). Hyperthreads usually do not help (unverified here) |
| `-tb / --threads-batch` | CPU threads for prompt | Prompt speed on CPU path | None | None | 6-12 |
| `-C/--cpu-mask`, `--cpu-strict`, `-Cb` | CPU affinity | Minor, noisy | None | None | Skip at first |
| `--prio N` (-1..3) | Process priority | Minor | None | None | 0; do not use 2-3 (system stalls) |
| `--poll 0..100` (default 50) | Busy-wait vs sleep for worker threads | Lower latency vs more CPU burn | None | None | 0, 50, 100 (0 saves CPU heat) |
| `--numa` | NUMA mode | None on a single-socket desktop | None | None | Skip |
| `-lm / --load-mode` (`mmap`, `mlock`, `mmap+mlock`, `dio`, `none`) | How weights are loaded (replaces older `--no-mmap`/`--mlock` in master) | Load time, page-fault stalls for offloaded experts | RAM pinned with mlock | None | mmap vs mlock. With 64 GB, mlock is feasible |
| `-np / --parallel` | Server slots (default auto) | Throughput under concurrency, not single-stream speed | Each slot adds KV | None | 1 (plan) |
| `-cb / --cont-batching` | Continuous batching (default on) | Only matters with parallel > 1 | None | None | leave on |
| `-kvo / -nkvo` (`--no-kv-offload`) | Keep KV cache in RAM | Slower | Saves VRAM | None | Last resort |
| `--no-op-offload` | Do not offload host ops to GPU for big batches | Prompt speed on offloaded models | None | None | on/off test (PCIe 3.0 relevant) |
| `--repack / --no-repack` | Weight repacking for CPU | CPU speed | None | None | default |
| `--swa-full` | Full-size cache for sliding-window attention | Slower | Much more VRAM | None | off |
| `-cram / --cache-ram`, `--cache-reuse`, `--cache-prompt` | Prompt cache | Big for chat/agent loops that repeat a prefix | RAM only | None | Defaults are fine; measure with repeated-prefix workload |
| `--ctx-checkpoints`, `--checkpoint-min-step` | Checkpoints for recurrent/SWA models | Reuse speed | RAM | None | default |
| `--fit [on/off]`, `-fitt/--fit-target MiB` (default 1024), `-fitc/--fit-ctx` (default 4096) | Auto-adjusts UNSET args (ctx, ngl, tensor overrides) to fit memory | Gets a working config without search | Targets margin | Lowers ctx if needed | See section 6 |
| Speculative: `-md` draft model, `--spec-type`, `--spec-draft-n-max` (3), `--spec-draft-n-min`, `--spec-draft-p-min`, `-ngld`, `-ctkd/-ctvd` | Draft tokens verified by main model | Can raise tok/s on a single stream; can hurt if acceptance is low | Draft model + its KV | Output identical to main model (greedy verification) | on/off; n-max 2-8. Needs 8 GB room: dubious for 8B Q4 plus draft. [no measurement found] |
| `--spec-type ngram-*` (no draft model) | N-gram lookup speculation | Helps on repetitive text and code edits | Almost none | Same | on/off |
| `--rope-*`, `--yarn-*` (not read in this pass) | Context extension | Slower at depth | KV | Can degrade quality | Do not tune; use model defaults [unverified] |
| `--no-warmup`, `--perf` | Warmup / timings | Measurement hygiene | None | None | llama-bench warms up by default |
| `-sm / --split-mode`, `-ts`, `-mg`, `-dev` | Multi-GPU | None with one GPU | None | None | Skip |
| `--threads-http` | HTTP threads | None | None | None | Skip |

Sampling parameters that change speed (temperature, top-k, top-p, min-p, repeat
penalty, grammar, `--backend-sampling`): llama-bench excludes sampling time
(S2). Server sampling cost is small next to decode. Samplers change output
quality, not tuning outcome; keep them OUT of the tuning space and fix them per
model. [verified-primary for the llama-bench statement; the "small" claim is
unverified]

Thinking-model effect: thinking tokens inflate generated tokens, so wall-clock
per answer depends on model behavior, not only tok/s. Measure tok/s and
tokens-per-answer separately. [reasoning, not a source]

Not in the table but relevant: build flags (`GGML_CUDA`, `CMAKE_CUDA_ARCHITECTURES`,
`GGML_CUDA_FORCE_MMQ`, `GGML_CUDA_GRAPHS`) change speed; they belong in the
benchmark fingerprint, not the tuner (S3 notes CMake flags). The CUDA architecture
for the 4060 is Ada, compute capability 8.9 [secondary].

Sources: S1, S2, S3, S4, S12.

## 2. GPU wear: evidence versus folklore

What is solid:

- Official max temperature for the RTX 4060 desktop card: 90 C (NVIDIA product page,
  total graphics power 115 W, GDDR6 128-bit, PCIe Gen 4). [verified-primary, S5]
  Third-party sites say this is a throttle point, not a damage threshold and that
  NVIDIA publishes no hotspot limit. [secondary, S6]
- The driver itself throttles for heat. `nvidia-smi` exposes thermal and power
  throttle reasons; "HW Thermal Slowdown" and "SW Thermal Slowdown" are documented.
  [verified-primary, S7 and local]

What is physics-based but not measured on consumer GPUs:

- Higher steady temperature accelerates electromigration, dielectric breakdown and
  similar mechanisms (Arrhenius model; the "halves per 10 C" rule depends on an
  assumed activation energy). A source disputes using Arrhenius blindly for
  everything. [secondary, S13, S14]
- Thermal cycling (the swing between idle and load) fatigues solder joints. This is
  modelled by Coffin-Manson, tested with JEDEC cycling. [secondary, S13]
- Board components (GDDR, VRM, solder) can run 10-30 C away from the core reading,
  so a single temperature is a weak proxy. [secondary, S13]

What is field evidence, and its limits:

- Meta's Llama 3 run (16,384 H100): 419 unexpected interruptions in 54 days; GPU
  and HBM3 faults were about half. Tom's Hardware attributes this to heat and 700 W
  power; that is the article's inference, not the paper's finding. Mid-day
  temperature swings changed throughput 1-2%. [secondary, S15] Datacenter GPUs,
  continuous load, not comparable to a 115 W GeForce.
- Titan supercomputer: failures correlated with temperature and age; root cause was
  a manufacturing issue on the SXM board. [secondary, S16]
- Delta (A40/A100/H100) memory-error study: could not draw a conclusive link
  between temperature or cooling design and error rates. [secondary, S17]
- I found no peer-reviewed field study comparing consumer GPU lifetime by
  temperature, power limit or duty cycle. The mining versus gaming debate is
  anecdotal. [secondary, S14]

Honest verdict: "keep it cooler, avoid big swings, avoid pegging at the limit" is
plausible engineering practice. The size of any lifetime gain on an RTX 4060 is
UNKNOWN. A design that promises "reduced wear" should call the bounds "conservative
operating envelope", not "proven lifetime extension". Fan failure and thermal-paste
or pad aging are time-driven and are not controlled by tuning. [unverified as
numbers]

Proxies that software CAN bound:

| Proxy | How | Needs root? |
|---|---|---|
| Temperature ceiling (core) | Poll `temperature.gpu`; pause or stop trials above N C | No (read) |
| Power limit | `nvidia-smi -pl W` or NVML set | Yes (S7, S8) |
| Clock cap | `nvidia-smi -lgc min,max` (lock graphics clock) | Yes (listed with root-only commands in S7) |
| Duty cycle | Cooldown between trials; stop when temp > target; ttl unloads model (plan §7) | No |
| Thermal cycling count | Count transitions of a temperature band per hour from the 1 Hz log; delta-T per trial | No (derived) |
| Fan | `fan.speed` is readable; setting it needs `nvidia-settings` with Coolbits/X [unverified here] | Read: no |
| Memory temperature | Not readable: `temperature.memory` = N/A on this card [verified-primary, local]. nvidia-smi doc says "only available on supported devices" (S7) | n/a |
| Utilization | `utilization.gpu`, `utilization.memory` | No |

Memory-temperature answer: not readable on this GeForce under Linux. Core temp
and board power are the best available stand-ins.

## 3. Power limiting for inference

Valid range here: 90 W to 115 W (default 115 W). `-pl` "needs to be between Min and
Max Power Limit" and requires root (S7). NVML `nvmlDeviceSetPowerManagementLimit`
needs root/admin, takes milliwatts, and the limit does not survive reboot or driver
unload (S8, via search summary of the NVML manual). [verified-primary for nvidia-smi
on root; secondary for NVML details] The setting also resets when the driver unloads
unless persistence mode is on (`-pm 1`, root, Linux only, S7).

Note the range is narrow (about 22% below default). Large savings seen in the
literature came from GPUs with big headroom (A100 250 W to 175 W).

Evidence on speed and energy (nothing tested on an RTX 4060):

- RTX 3090, llama.cpp, Llama 2 7B Q4_0: at 250 W, generation about 11-13% lower
  and prompt processing about 26-29% lower than stock (350 W class). [secondary,
  scoreboard contributor summarised by search; thread S3]
- Same guide claims under 3% generation loss and a cliff below about 250 W.
  [secondary, S9; disagrees with the line above]
- RTX 4090 at 70% power: about 94% performance (Tom's Hardware, general graphics,
  not llama.cpp). [secondary]
- H200 vLLM: memory-bound decode rarely reaches the cap; throughput stays within a
  few percent; locking SM clock instead recovered up to 32% of decode energy.
  [secondary: abstract only, S18, arXiv 2605.11999]
- Blackwell profiling: a 300 W cap cut system energy per token 7.6-8.5% with almost
  unchanged throughput, only when GPUs drew well above the cap. [secondary, S19]
- Phase-decoupled power control: +19-24% tokens/J for -8 to -12% tokens/s, with the
  caveat that its result favours a calibrated cap over clock locking, while S18
  favours clock locking. [secondary, S19b]. Sources disagree on cap vs clock lock.
- Community data point on a 4060: Qwen3.5-9B, pp512 1828.8 t/s, tg128 37.7 t/s with
  `nvidia-smi` showing 79 W of an 80 W limit (this was probably a laptop or a
  restricted card; limit was not varied). [secondary, S20]
- Same thread: an unnamed GPU showed about 29 tokens/J on pp512 and 0.63 tokens/J
  on tg128 (decode is far less energy-efficient per token than prefill).
  [secondary, S3]

Mechanism (consistent across sources): prefill is compute-bound and follows the
power cap. Decode is memory-bandwidth-bound and often draws less than the cap, so
a cap barely changes it. That predicts: a cap in the 90-115 W band costs little
decode speed and some prompt speed. You must measure this on your card, not assume
it. For MoE with CPU experts, the GPU is often waiting on CPU/RAM, so GPU power
may already be far below 115 W; the cap may do nothing. [reasoning]

Design implication: do not hard-code a fixed watt number. Sweep power limit
(for example 90, 100, 115 W) as one more factor and log tok/s, W and J/token.

Sources: S3, S7, S8, S9, S18, S19, S20.

## 4. What can be sampled at 1 Hz

`nvidia-smi --help-query-gpu` on this machine (driver 595) lists these fields;
non-root queries of the fields below worked in my check. [verified-primary, local]

| Field | Meaning | Root? | Note |
|---|---|---|---|
| `power.draw` (and `power.draw.instant`, `.average`) | Board power, W | No | Compare with `power.limit` |
| `power.limit`, `power.min_limit`, `power.max_limit`, `power.default_limit` | Limits | No to read | Range 90-115 W here |
| `temperature.gpu` | Core temperature, C | No | |
| `temperature.memory` | Memory temp | No | `N/A` on this card |
| `clocks.sm`, `clocks.mem`, `clocks.max.sm` | Clocks MHz | No | |
| `clocks_throttle_reasons.active` (alias `clocks_event_reasons.active`) | Bitmask of why clocks are reduced | No | Newer drivers rename to "event reasons"; the old name still works (help text lists both) |
| `clocks_event_reasons.sw_power_cap`, `.hw_thermal_slowdown`, `.sw_thermal_slowdown`, `.hw_slowdown` | Individual flags | No | Use to detect throttling |
| `clocks_event_reasons_counters.*` | Microseconds spent per reason | No | Better than 1 Hz polling for short throttles |
| `utilization.gpu`, `utilization.memory` | Percent | No | |
| `fan.speed` | Percent of max | No | Reading is non-root; setting is not via nvidia-smi |
| `memory.used`, `memory.total` | MiB | No | Track VRAM headroom |
| `pcie.link.gen.current`, `pcie.link.width.current` | Link state | No | Gen drops at idle; read under load |
| `pstate` | Performance state | No | |
| Energy (`nvmlDeviceGetTotalEnergyConsumption`) | Joules since driver load | No (NVML) | Not confirmed for this card [unverified] |

Root is needed only for SETTERS: `-pl`, `-pm`, `-lgc`, `-lmc`, `-rgc`, `-rmc` and
similar (S7). `nvidia-smi` docs also warn that non-Titan GeForce gets "very limited
information" (S7); on this card most fields above do work.

`nvidia-smi --query-gpu=... --format=csv -l 1` is zero-dependency and fits plan P3.
Python NVML bindings (`nvidia-ml-py`) are an alternative, but they add a
dependency. `nvidia-smi` per-call process start is acceptable at 1 Hz.

## 5. Benchmarks for cross-machine comparison

### 5.1 Speed (llama-bench)

- The llama-bench README does not define pp512/tg128 as a standard; those are the
  defaults (`-p 512`, `-n 128`) and appear in examples. Each repetition count
  default is 5. Output formats: md, csv, json, jsonl, sql; every record includes
  build commit and number, CPU/GPU info, model details and all test settings.
  Timing excludes tokenization and sampling. [verified-primary, S2]
- The community scoreboard that exists: llama.cpp Discussion #15013 "Performance of
  llama.cpp on Nvidia CUDA" (started 2025-08-01). Model: Llama 2 7B Q4_0. Command:
  `llama-bench -m llama-2-7b.Q4_0.gguf -ngl 99 -fa 0,1`. Columns: chip, memory,
  pp512, tg128, commit, contributor. Driver and CUDA version are NOT required
  columns. The author notes results vary with driver, OS and board maker even for
  one chip. [verified-primary, S3] Sister threads exist for Apple Silicon, ROCm,
  Vulkan (same source).
- No plain RTX 4060 row found (I only read the first 100k characters of the page).
  Closest: RTX 4060 Ti 8 GB, build 89d1029 (6002): `-fa 0` pp512 3394.63, tg128
  63.86; `-fa 1` pp512 3803.45, tg128 64.03. [verified-primary, S3] The 4060 has
  the same 128-bit GDDR6 bus type but lower memory clock/bandwidth class than the Ti
  [reasoning; bandwidth not verified], so expect lower tg128.
- Aggregators exist (llamabuilds.ai, llamaperf.com); they mirror community data and
  were not audited. [secondary, S3 search]

Metadata needed so two numbers are comparable (union of the sources and common sense):

| Field | Why | Source of the value |
|---|---|---|
| llama.cpp commit and build number | Kernels change speed a lot | llama-bench record (S2) |
| Backend/CMake flags, CUDA arch | Same | build config (S3 mentions) |
| GPU name, VRAM, PCIe gen and width, power limit, clocks | Power limit and PCIe change results | nvidia-smi |
| Driver and CUDA runtime version | Poster-provided in S3 | nvidia-smi |
| CPU, RAM speed, thread count | Matters once weights spill to CPU | llama-bench record (CPU info); RAM speed manual |
| Model file SHA-256, quant, size, parameters | A same-named GGUF can differ | compute hash |
| `-ngl`, `-fa`, `-b`, `-ub`, `-ctk/-ctv`, `-t`, `-ncmoe`, `-ot`, `-d` (depth) | All affect numbers | llama-bench record |
| Depth (`-d`), pp and tg lengths | Speed falls with context | llama-bench `-d` |
| Repetitions, warmup, ambient/start temperature, throttle flags during run | Thermal state changes clocks | 1 Hz log |

Cross-machine rule: compare only the exact S3 recipe (Llama 2 7B Q4_0, `-ngl 99
-fa 0,1`) against others' rows, same or nearby commit. For your own models, compare
only runs with the same fingerprint (plan §7 already stores one).

### 5.2 Quality (llama-perplexity and KL)

- Perplexity default context is 512 (`params.n_ctx = 512`); only the second half of
  each window is scored; input needs at least 2*n_ctx tokens. [verified-primary,
  `perplexity.cpp`, S21]
- Dataset: run `scripts/get-wikitext-2.sh`; it fetches
  `https://huggingface.co/datasets/ggml-org/ci/resolve/main/wikitext-2-raw-v1.zip`
  into `wikitext-2-raw/wiki.test.raw`. [verified-primary, S22]
- Historical procedure (Discussion #406): `wiki.test.raw`, 655 chunks at 512 ctx
  for LLaMA-1 tokenization. Numbers from different tokenizers are not comparable.
  A contributor found wiki.test gives "somewhat optimistic" scores; relative
  comparisons are still valid. Perplexity is a weak measure for instruct/chat
  models. [verified-primary for the thread contents, S23]
- KL divergence: run `llama-perplexity` on the highest-precision model with
  `--kl-divergence-base FILE` to save logits, then on the quantized model with the
  same file plus `--kl-divergence`. Output includes KLD, PPL ratio, mean change in
  correct-token probability, Pearson correlation, RMS change and "same top p".
  Base logits file is huge: about 11 GiB for LLaMA 2 and 37 GiB for LLaMA 3 on
  wikitext-2. [verified-primary, S24] The page does not list the chunk defaults.
- For an 8 GB GPU, KL base logits from FP16 of an 8B model do not fit on the GPU
  (16 GB weights) but can run through CPU offload slowly. Use a Q8_0 reference
  instead and state it in the fingerprint. [reasoning]
- Other built-in modes: `--hellaswag`, `--winogrande`, multiple-choice (ARC, MMLU,
  TruthfulQA listed in code comments) exist in `perplexity.cpp`; exact CLI spellings
  were not in the file I read. [verified-primary for existence, S21]

Use: PPL/KLD measure damage from quantization or KV-cache quantization of the SAME
model. They do not rank different models against each other (different
tokenizers, different training).

### 5.3 Task accuracy (lm-evaluation-harness)

- Install `lm_eval[api]`. Types: `local-completions`, `local-chat-completions`;
  `--model gguf` with `base_url` for llama.cpp (needs a llama.cpp release from Dec
  2024 or later). [verified-primary, S25]
- `local-chat-completions` + `--apply_chat_template` formats few-shot as multi-turn;
  for reasoning models set `think_end_token` (the server must return that delimiter
  in the content). `--limit` is "for testing only"; `--log_samples` needs
  `--output_path`. [verified-primary, S26]
- Logprob limits: chat-completions endpoints support `generate_until` tasks only.
  Loglikelihood tasks (MMLU-style multiple choice, HellaSwag, ARC) need a
  completions endpoint with prompt logprobs. [verified-primary, S25]
- The `gguf` model class sends one HTTP request per continuation token (with a
  +100 logit-bias trick), so loglikelihood scoring is slow. `loglikelihood_rolling`
  (perplexity) is not implemented. [verified-primary, source code, S27]
- The README mentions `think_end_token` is supported for hf, vllm, sglang; the
  interface doc example uses it with `local-chat-completions`. The two pages do not
  say identically which backends support it. [flag: sources partly disagree/unclear]
- Chat-template handling is the main pitfall: with `--apply_chat_template` vs
  without, scores change a lot. Record the flag in the fingerprint. For thinking
  models, thinking tokens consume `max_gen_toks` and can truncate answers; either
  disable thinking in the template (Qwen3 `/no_think` or `enable_thinking=false`)
  or raise the budget. [reasoning from S26; not measured]

Feasibility on 8 GB in 1-2 hours (my estimate; no source gives wall-clock):

- Generative tasks work through the chat endpoint: IFEval (541 prompts), GSM8K
  (1319 problems, with chain of thought, long outputs), HumanEval (164 problems).
  At 30-40 tok/s decode, IFEval non-thinking is roughly 541 x 200 tokens = about
  1 h; GSM8K with CoT of 300 tokens is about 3 h for the full set. Use `--limit` or
  a fixed random subset with a fixed seed and report it as "subset". [unverified
  estimates; compute from your tok/s]
- Multiple-choice loglikelihood tasks (MMLU, ARC, HellaSwag) via `gguf`: one
  request per continuation token, slow; prefer `llama-perplexity --multiple-choice /
  --hellaswag` for these if you need them. [reasoning from S21, S27]

### 5.4 Other benchmarks and pitfalls

| Benchmark | Measures | Fit here | Pitfall |
|---|---|---|---|
| IFEval | Verifiable instruction following | Good: generative, programmatic scoring, small | Prompt/template sensitive; strict vs loose metrics differ |
| GSM8K | Grade-school math | OK with subset | Contamination known; format sensitivity (answer extraction regex); long outputs |
| MMLU-Pro | Harder 10-option MMLU | Good if loglikelihood or generative is available; large | Slow through gguf class; chat vs base prompt differences |
| HumanEval | Python function synthesis | Needs code execution sandbox; 164 problems | Saturated and contaminated; unsafe code execution |
| LiveCodeBench | Contamination-resistant coding | Fresh problems by date | Heavy, needs execution harness [not read] |
| BBH, MuSR, GPQA, MATH-L5 | Open LLM Leaderboard v2 set | GPQA/MATH-L5 too hard for small models (floor effect) | |
| Open LLM Leaderboard | Retired by Hugging Face on 2025-03-13; used the Eleuther harness with IFEval, BBH, MATH-L5, GPQA, MuSR, MMLU-Pro and normalised scores | Reuse its method, not its site [secondary, S28] | |

General pitfalls (common knowledge; I did not source each): contamination of public
sets, prompt-format sensitivity, small-subset noise (standard error on 100 items is
about 5 points), differing harness versions, sampling temperature, quantization
effects. Model quality is measured by the project's own eval harness (CLAUDE.md:
never assert on model content in unit tests); lm-eval should be an optional
external step run through the server, results stored with the fingerprint.

## 6. Existing auto-tuning and fit tools

| Tool | Exists? | License | Maturity | What it does | Reuse? |
|---|---|---|---|---|---|
| llama.cpp `--fit` / `llama-fit-params` (PR #16653, merged 2025-12-15) | Yes, built in | MIT (llama.cpp) | Official, default on | Estimates memory with `no_alloc` dummy contexts; lowers ctx down to `--fit-ctx` (default 4096), then moves weights (dense first for MoE) to RAM; margin default 1024 MiB. Does not touch values you set. | Use as the starting point and as a baseline to beat. [verified-primary, S29, S1] |
| `llama-bench -fitt/--fit-target`, `-fitc` | Yes | MIT | Official | Fit inside llama-bench | Use [verified-primary, S2] |
| llama-optimus (BrunoArsioli; apalazzi fork) | Yes, PyPI 0.1.9 | MIT (BrunoArsioli repo) | 60 stars, 79 commits; README inconsistent (trials 35 vs 45, n-tokens 60 vs 128) | Optuna TPE over batch, ubatch, threads, ngl; then grid over override-tensor presets and flash-attn; calls llama-bench; needs build b5706+ | Learn only. It optimizes tok/s with no thermal, power or quality guard. [verified-primary for README, S12] |
| llama-bench-tuner (kennel-org) | Yes | MIT | 0 stars, 13 commits | Grid (`llama-tune`) and Optuna (`llama-tune-optuna`) over ngl, batch, flash-attn; SQLite resume; plots | Learn only. Very young. [verified-primary for README, S30] |
| LocalDeploy (oney-erge) | Yes | MIT | 0 stars, 215 commits; I did not confirm PyPI (plan says PyPI) | Model recommender, deploy, optional speed/quality check; no sign of llama.cpp flag tuning | Reference only (plan already says so). [verified-primary, S31] |
| llmfit (AlexsJones) | Yes | MIT | 41.5k stars, 1,501 commits | Ranks models by fit; speed from a memory-bandwidth MODEL, not measurement; `llmfit bench` measures a running provider. Accuracy not quantified | Reference for the "will it fit" step; do not trust its tok/s. [verified-primary, S32] Several forks exist; use the AlexsJones repo only |
| gguf-parser-go (gpustack) | Yes | MIT | Mature, listed in llama.cpp README | Estimates VRAM/RAM for a GGUF given ctx, ngl, flash-attn, parallel; cannot detect host GPUs | Candidate to prune impossible trials before running them. [verified-primary for the facts above, S33] It is Go, so a subprocess dependency |
| Optuna | Yes | MIT [license not re-checked] | Mature | Samplers and pruners | Library option (section 7); adds a dependency, needs an ADR |

All GitHub star counts come from the page at fetch time. Nothing found does what
Phase 7 needs: joint search with a temperature cap, power limit, cooldown and a
quality gate. That gap is the project's original contribution.

## 7. Search method for the optimizer

Budget: tens of trials, minutes each.

Facts: Optuna's sampler table recommends TPE for 100-1000 trials, GP for up to ~500
and says BoTorch fits 10-100; it also offers QMC, Grid and NSGA-II. [verified-primary
for the table, S34] llama-optimus uses TPE on a handful of numeric flags (S12). One
llama-bench run is noisy (S12 advises re-running the winner).

Recommendation (my reasoning, not from a source):

1. Do not use full grid. The space is mostly categorical with hard feasibility walls
   (VRAM), so many cells crash.
2. Stage 0: prune with arithmetic. Use `--fit`/`llama-fit-params` or gguf-parser to
   drop configs that cannot fit with 0.8-1 GB headroom (plan §7).
3. Stage 1: coordinate descent on the one or two flags with the largest known
   effect (`-ncmoe` for MoE, `-ngl` for dense), as a short 1-D sweep with a cheap
   probe (`-r 1` pp512/tg128, then `-r 3` for finalists).
4. Stage 2: successive halving over the small set of remaining categorical choices
   (flash-attn, KV type, ubatch, threads, poll, power limit): many cheap 1-repeat
   probes, keep the top half, re-measure with more repeats. This matches the noise
   problem and the minutes-per-trial budget.
5. Optuna TPE is optional; at about 30 trials it is mostly random search. Write the
   search as a plain interface so a TPE sampler can be added later.
6. Constraints are hard gates, not objective terms: abort a trial on temperature
   ceiling, on OOM, on throttle flags; apply cooldown between trials. Objective =
   tok/s (decode) with prompt tok/s as secondary, plus tokens/joule reported.
   Quality gate: KLD or PPL against the reference at the end only for KV-cache or
   quantization changes (they are the only flags that change numerics).

## Disagreements and uncertainties between sources

- Fit margin flag: PR #16653 text says `--fit-margin`; current master README says
  `-fitt/--fit-target` (default 1024 MiB). Flag was renamed; use your pinned build's
  `--help`. [S29 vs S1]
- Load options: master README shows `-lm/--load-mode`, older docs show `--no-mmap`
  and `--mlock`. Pin the build. [S1]
- Power cap effect: community 3090 data show 11-13% generation loss at 250 W; a
  guide says under 3%. [S3 vs S9]
- Cap vs clock lock: S18 recommends clock lock for decode energy; S19b says a
  calibrated cap beat clock locking. Both on datacenter GPUs.
- `think_end_token` backend support differs between lm-eval README and interface doc. [S25, S26]
- nvidia-smi docs state `-pl` as "Kepler-family"; that text is stale (it works on
  Ada here, local nvidia-smi reports a power limit range). [S7 vs local]
- llama-optimus README gives conflicting defaults (35 vs 45 trials; 60 vs 128
  tokens). [S12]

## Recommendations and open decisions for the user

1. Treat the machine as a desktop (verified locally); confirm.
2. Phase 6 speed: ship `crisol bench` as a thin wrapper over `llama-bench -o json`,
   keeping the raw record and adding the fingerprint in section 5.1 (commit, model
   SHA-256, driver, CUDA, PCIe gen/width, power limit, 1 Hz thermal summary).
3. Phase 6 cross-machine: reproduce the S3 recipe exactly (Llama 2 7B Q4_0,
   `-ngl 99 -fa 0,1`) and publish your row; compare to the 4060 Ti row only as a
   rough upper bound.
4. Phase 6 quality: use `llama-perplexity` with wikitext-2 and KL divergence for
   quant and KV-cache changes (same model only). Decide the reference: FP16 does not
   fit on the GPU; Q8_0 is the practical choice.
5. Phase 6 model-vs-model: use lm-eval generative tasks (IFEval first) through the
   chat endpoint on a fixed seeded subset; decide whether thinking is disabled for
   scoring. Record template flag and harness version.
6. Phase 7 gates: temperature ceiling and cooldown are cheap and unambiguous.
   Decide the ceiling (a conservative value such as 80 C is a design choice; NVIDIA's
   spec is 90 C) and whether to abort or pause.
7. Phase 7 power limit needs root. Decide: sudoers rule for a single `nvidia-smi -pl`
   command, a documented manual step, or measuring but not setting it. The allowed
   range is only 90-115 W.
8. Make the power-limit sweep a Phase 7 experiment (90/100/115 W, log W and tokens/J)
   rather than assuming a number; for CPU-offloaded MoE it may change nothing.
9. Wording: do not claim proven lifetime gain. Say "bounded temperature, power and
   thermal cycling"; the lifetime effect on an RTX 4060 is not quantified anywhere I
   found.
10. Optimizer: stage 0 fit arithmetic, then sweep of -ncmoe/-ngl, then successive
    halving; Optuna only if you accept a dependency (needs an ADR; CLAUDE.md forbids
    new dependencies without asking).
11. Reuse `--fit`/`llama-fit-params` as the baseline config generator and for
    feasibility pruning; learn from llama-optimus and llmfit but do not adopt them.
12. Pin the llama.cpp build in the fingerprint; flags are changing fast (fit,
    load-mode, spec-*, moe-cache).

## What I could not verify

- Any measured RTX 4060 tokens/s versus power-limit or tokens/joule data. None found.
- Any GeForce lifetime study linking temperature, duty cycle or power limit to
  failures. None found; datacenter studies only.
- GDDR6 temperature limits for this card (NVIDIA does not publish; not readable).
- NVML function-level "supported on" notes for power constraints, fan speed, energy
  counter on Ada: the NVML docs pages I fetched were truncated or 404; the NVML
  claims come from a search summary (secondary).
- Whether fan speed can be set without X/Coolbits on this setup.
- A plain RTX 4060 row in Discussion #15013 (I read only the first 100k of 109k
  characters; the last 9k were unread).
- Speculative-decoding gains on an 8 GB card, KV-cache q8_0/q4_0 quality loss
  numbers, `--moe-cache-*` effect, rope/yarn flags: not read or not measured.
- Exact CLI spellings of the `llama-perplexity` task flags; default chunk count for
  KL mode.
- Wall-clock of lm-eval tasks on this card (my estimates only).
- Whether LocalDeploy is on PyPI; Optuna license text; lm-eval gguf model type
  behavior beyond the source file I read.
- Some arXiv IDs came from search results with unusual numbering; I read only one
  abstract (2605.11999) directly. Treat the other paper figures as secondary.

## Sources (retrieved 2026-12-17)

- S1 https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/server/README.md (first 100k of 161k chars read)
- S2 https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/llama-bench/README.md
- S3 https://github.com/ggml-org/llama.cpp/discussions/15013 (first 100k of 109k chars read)
- S4 https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/quantize/README.md (no ppl tables)
- S5 https://www.nvidia.com/en-us/geforce/graphics-cards/40-series/rtx-4060-4060ti/
- S6 Third-party RTX 4060 temperature pages from search (gpuspoint.com, fpsgen.com, techfuelhq.com)
- S7 https://docs.nvidia.com/deploy/nvidia-smi/index.html (first 100k of 192k chars read) and local `nvidia-smi --help-query-gpu`
- S8 https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceCommands.html (via search summary; direct fetch 404)
- S9 https://runaihome.com/blog/gpu-power-limit-local-ai-tokens-per-second-2026/ (via search summary)
- S10 https://docs.bswen.com/blog/2026-03-15-llamacpp-optimization-speed/ (listed, not read)
- S12 https://github.com/BrunoArsioli/llama-optimus and https://github.com/ggml-org/llama.cpp/discussions/14191
- S13 vlsi.kr aging-physics article and HN thread 26215335, df.com "Hotspots are Evil" (search summaries)
- S14 https://www.researchgate.net/publication/410954223 and changelly.com mining article (search summaries)
- S15 Tom's Hardware, "Faulty Nvidia H100 GPUs and HBM3 memory caused half of failures during Llama 3 training" (search summary; Meta paper not read directly)
- S16 https://www.osti.gov/servlets/purl/1489583 and https://christian-engelmann.de/publications/ostrouchov20gpu.pdf (search summaries)
- S17 https://arxiv.org/html/2508.03513v1 and https://arxiv.org/pdf/2503.11901 (search summaries)
- S18 https://arxiv.org/abs/2605.11999 (abstract read)
- S19 https://arxiv.org/html/2609.29707v1 ; S19b https://arxiv.org/pdf/2609.11133 (search summaries)
- S20 https://www.nidhiyashwanth.com/blog/local-ai-benchmark (search summary)
- S21 https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/perplexity/perplexity.cpp
- S22 https://raw.githubusercontent.com/ggml-org/llama.cpp/master/scripts/get-wikitext-2.sh
- S23 https://github.com/ggml-org/llama.cpp/discussions/406
- S24 https://raw.githubusercontent.com/ggml-org/llama.cpp/master/tools/perplexity/README.md
- S25 https://raw.githubusercontent.com/EleutherAI/lm-evaluation-harness/main/README.md
- S26 https://raw.githubusercontent.com/EleutherAI/lm-evaluation-harness/main/docs/interface.md
- S27 https://raw.githubusercontent.com/EleutherAI/lm-evaluation-harness/main/lm_eval/models/gguf.py
- S28 Open LLM Leaderboard retirement summary from search (huggingface.co/OpenEvals)
- S29 https://github.com/ggml-org/llama.cpp/pull/16653 (first 100k of 129k chars read)
- S30 https://github.com/kennel-org/llama-bench-tuner
- S31 https://github.com/oney-erge/LocalDeploy
- S32 https://github.com/AlexsJones/llmfit
- S33 https://github.com/gpustack/gguf-parser-go (search summary)
- S34 https://optuna.readthedocs.io/en/stable/reference/samplers/index.html
- Local machine queries (nvidia-smi, /sys/class/dmi/id/chassis_type, /sys/class/power_supply), 2026-12-17.
