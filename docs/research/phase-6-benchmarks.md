# Research: Phase 6 benchmarks, spikes and decisions

Date: 2026-12-19. Status: DRAFT for the user's review, nothing built.
Plan section: `docs/plan.md`, "Phase 6". Earlier, wider research (tuning search
space, GPU wear, power, llama-bench, lm-eval): `docs/research/tuning-and-benchmarks.md`.
Hardware: `docs/plan.md` section 10 (RTX 4060 8 GB, i7-8700, 64 GB).

Tags: `[verified-local]` = run on this machine on 2026-12-19. `[from earlier
research]` = read in `tuning-and-benchmarks.md`. `UNVERIFIED` = not checked.

## 1. The question

Which model and which preset should be the default on this machine, and how do the
presets change speed and memory? The answer must come from numbers that can be
repeated and compared later, not from one run.

## 2. What exists today (read-only survey of the code)

Line numbers were read on 2026-12-19 and will drift; re-read before editing.

- `src/crisol/domain/bench.py`: `BenchCase` (name, prompt, max_tokens) and
  `BenchResult` (model, case, timings, peak_vram_mb, flags_fingerprint, at).
- `src/crisol/application/bench/runner.py`: `BenchRunner.run` runs each case once,
  with no warmup and no repeats. `_measure` takes the timings of the final stream
  chunk. `_vram_used_mb` reads `hardware.detect().gpus[0].vram_used_mb` after the
  case. `unload_all` runs at the end, so every bench run starts cold. The
  fingerprint is the first 12 hex digits of a SHA-256 of the whitespace-normalized
  launch command.
- `src/crisol/application/bench/results_csv.py`: `COLUMNS` = at, model, case,
  prompt_tps, gen_tps, ttft_s, peak_vram_mb, flags_fingerprint. The header is
  written only for a new or empty file. An old file is not migrated, so any new
  column needs an additive migration. `read_results` needs every column.
- `src/crisol/entrypoints/cli/bench.py`: only `--model/-m` and `--provider`. The
  thinking switch comes from the settings (`think_option(settings.think)`).
- Consumers of the CSV: `src/crisol/application/model_show.py` and
  `src/crisol/entrypoints/cli/model.py` (`crisol model show`).
- `config/bench/prompts.yaml`: two fixed cases, `short` (a two-sentence question,
  128 tokens) and `long` (about 2000 tokens in, 128 out).
- Known gaps: `ttft_s` is llama-server's prompt-processing time, not the wall time
  to the first token, and it excludes load time. `peak_vram_mb` is one reading
  after the case and includes 450-650 MiB of desktop use. One sample per case. The
  CSV does not record think, context, preset or build. `bench <base>:<typo>` goes
  to the server unchecked (backlog).

## 3. Spikes (all `[verified-local]`, 2026-12-19)

The scratch CSV from these runs is not in the repository. Numbers below are the
record.

### S1. Tool calls through llama-swap

`qwen3-1.7b-q8_0`, 2 tools, temperature 0, 5 prompts. Well-formed `tool_calls` came
back in streamed and non-streamed mode, and `timings` was present in every reply.
The right tool with valid JSON arguments: 4 of 5 in each mode. The miss was the
same prompt both times ("what is in README.md?" went to `search_web`). Five prompts
is a hint only, not a measurement. It shows the endpoint passes native `tools`.

### S2. VRAM: is polling worth it?

Idle baseline: 448 MiB (nothing loaded). Polling at 10 Hz during a 700-token
reply and between stream chunks: the maximum equals the reading after the case to
within about 5 MiB (1.7B: 3375-3381 MiB; 8B: 6387 MiB). No overshoot was seen
during the cold load. Decision: no polling. Record the idle baseline before the
run and one reading after each case, and name the column honestly (a reading after
the case, not a peak).

### S3. Variance through `crisol bench`

Each run was cold (bench ends with `unload_all`).

| Run | Runs | Generation tok/s | Long-case prompt tok/s | ttft_s (long) | VRAM MiB |
|---|---|---|---|---|---|
| 1.7B Q8_0 | 5 | 108.9-116.7 (spread about 1%, except one 108.9 outlier with VRAM 3403, unexplained) | 9157-9609 | 0.170-0.178 | 3374-3381 |
| 8B | 3 | 43.8-48.4 (first run about 5% above the next two) | 2164-2194 | 0.743-0.754 | 6397-6408 |
| 1.7B `agent` preset | 3 | 110-116.6 | not recorded here | not recorded here | 4936-4941 |

Short case: prompt speed 347-807 tok/s and ttft 0.024-0.055 s. The prompt is a few
tokens, so the short-case prompt speed is meaningless.

Conclusions:
- Three repeats are enough for generation speed.
- Report prompt speed from the long case only; drop or flag the short-case value.
- The `agent` preset used about 1.5 GB more VRAM than the base (40960-token window),
  and its flags fingerprint differs (`1110779ecc5e` against `e0fb4d343f2f`).
- Presets route correctly through the real server. This closes spike S5 of the
  earlier plan.

### S4. Hardware for the deferred integrated-graphics idea

`lspci` and `vulkaninfo` (2026-12-19): this machine has an Intel UHD Graphics 630
with a working Mesa Vulkan driver. It is not measured whether it beats the CPU for
inference. See "Deferred" below.

### Server build

Replies carry `system_fingerprint`, for example `b13119-d26407674`. It looks like
the llama.cpp build number and commit. UNVERIFIED that it is the build id; verify
against `llama-server --version` inside the container before relying on it.

## 4. Why not our own authored test set

The user asked (2026-12-19) that no tests be written by the assistant. The reasons
that stand on their own:

- Speed, memory and presets need no prompts of quality: they are measured through
  the real endpoint with the two fixed prompts that already exist.
- For quality, public sets have known licenses, published scoring rules and
  numbers others have published for the same models, so a result can be checked
  against the outside world. A set written by the assistant has none of that, and
  would carry the assistant's own blind spots about what to test.
- Public sets still carry known weaknesses (contamination, prompt-format
  sensitivity); those are recorded in section 6 and reported with the results.

If copying fails (license, format), the plan asks the user before authoring
anything.

## 5. Existing tools considered

| Tool | What it gives | Verdict |
|---|---|---|
| `llama-bench` | Prompt and generation speed per repetition, with build info and every flag in the record `[from earlier research]` | Manual cross-check only. It runs the model without the server, so it does not exercise llama-swap or presets. Never in tests. |
| `lm-evaluation-harness` (`api` extra) | IFEval, GSM8K and more through `local-chat-completions`; needs `think_end_token` or thinking off for Qwen3 `[from earlier research]` | Optional external cross-check in its own environment. Not a dependency of Crisol. |
| `llama-perplexity` (perplexity, KL) | Damage from quantization of the same model `[from earlier research]` | Cut to backlog: it does not rank different models, and Crisol's question is which default to ship. |
| IFEval | Verifiable instruction following, 541 prompts, programmatic checkers | Step 2: copy a subset of about 60-100 prompts and port the easy checkers. Apache 2.0 per the user; read the license text first (first commit of Step 2). |
| GSM8K | Grade-school math, 1319 test problems | Step 2: a sample of about 50. License UNVERIFIED; check before any copy. |
| BFCL (Berkeley Function-Calling Leaderboard) | Function-call correctness items | Step 2: copy items from its simple and multiple categories if the format and license fit. UNVERIFIED: item counts, license, and whether items map to native `tools`. |
| Community scoreboards (llama.cpp discussion #15013, llamaperf.com) | Other people's speed numbers | Reference only. Different build, driver and model file. |

## 6. Quality evaluation design (Step 2, if it happens)

- Small samples are noisy. The 95 percent half-width of a pass rate near 50 percent
  is 1.96 x sqrt(p(1-p)/n): n=30 about 18 points, n=50 about 14, n=100 about 10,
  n=541 about 4. A difference under about 10 points between two models on 100 items
  is noise unless the comparison is paired (the same item scored for both models and
  the disagreements counted).
- Report counts with the interval ("37 of 50, 74 percent, 61 to 87") and never a
  bare percentage.
- Temperature 0 and a fixed seed for every quality run; record both.
- Thinking models: record `--think/--no-think`. Thinking tokens eat `max_tokens` and
  can truncate the answer, so the answer length is reported separately and a
  truncated answer is counted as a failure, labeled.
- Contamination of public sets is possible; results are for comparing local models
  with each other on this machine, not for ranking against published scores.
- Quality results go to their own CSV, never into `bench.csv`, which `crisol model
  show` reads.

## 7. Deferred and cut (recorded in the backlog)

- Integrated graphics: needs a Vulkan llama-swap image, device access in the
  container, and a second `HardwareDetector` adapter beside `nvidia_smi.py`. It is
  not measured whether the iGPU beats the CPU. Merged into the backlog item "small
  model for PCs without a GPU".
- A real MoE model: needs a model and license choice from the user.
- Quality measures through lm-eval and perplexity or KL: cut to backlog; lm-eval is
  an optional external cross-check only.
- An authored tool or format test set: only if the user decides after Step 2 copying
  fails.

## 8. Results storage

Append-only CSV under `~/.local/share/crisol/`, never overwritten. Each row carries
the model, a preset id (`model` or `model:preset`), think, ctx, the date and the
llama.cpp build, so runs stay comparable. Summaries are written by hand in
`docs/runtime.md`. Phase 10 may reuse the harness and the CSV.

## 9. Open items to verify before or during the build (all UNVERIFIED)

1. Whether `system_fingerprint` is the llama.cpp build id.
2. Whether model load time can be measured from the client (a first call after
   `unload_all` includes the load; separating it from prompt processing is not
   shown).
3. Whether the wire mapping already exposes completion tokens (answer length) in
   `Timings` or needs a field.
4. The license text and item formats of IFEval, GSM8K and BFCL, and the BFCL item
   counts. Answered in
   `phase-6-eval-sources.md`.
5. The cause of the one 108.9 tok/s outlier in S3.
