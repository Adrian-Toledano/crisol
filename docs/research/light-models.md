# Light models without an NVIDIA GPU: decision note

Status: **decided 2026-12-22** (ADR-0039 Accepted, v0.12.0); sections 1-5 are the pre-decision analysis, written
before the CPU backend was built. This note is for a reader who is not an expert in GPUs; each
technical term is explained the first time it appears.

Owner priority (2026-12-21):

1. Let Crisol run language models on **integrated graphics** (a small graphics
   unit inside the processor chip, no separate card) or on the **CPU** (the
   main processor), aimed at light models.
2. Choose one **light model** that runs on the CPU or integrated graphics and
   make it the project's default.

Before building anything, the owner decides: CPU only, integrated graphics
only, or both, and on which of them the light model runs (section 5).

## 1. How llama.cpp runs without an NVIDIA GPU

llama.cpp is the program that runs the model. It is built in variants called
**backends**; each backend talks to one kind of hardware. All of them read the
same model files (GGUF, the file format; a "Q4" file is a version squeezed to
about 4 bits per weight so it is small).

| Backend | Runs on | Notes |
|---|---|---|
| CPU | Any processor | Always works. Uses SIMD instructions (AVX2 on Intel/AMD, NEON on ARM) that do many numbers at once. |
| Vulkan | Almost any GPU, including Intel and AMD integrated graphics and NVIDIA | Vulkan is a cross-vendor graphics/compute interface. On Linux it needs only the Mesa driver (the open-source graphics driver most desktops already use). |
| SYCL | Intel GPUs (integrated Iris Xe, Arc) | Intel's compute stack (oneAPI). Needs Intel's runtime in the image. |
| OpenVINO | Intel CPU, iGPU, NPU | Intel's inference toolkit; the newest backend in llama.cpp. |
| ROCm | AMD GPUs | AMD's CUDA equivalent. Officially supports a limited list of cards; integrated AMD graphics often need workarounds. Vulkan is simpler for AMD integrated graphics. |
| Metal | Apple Silicon (Mac) | Built into macOS; not usable in Linux Docker. |
| CUDA | NVIDIA | What Crisol uses today. |

Docker images from llama.cpp itself (path `ghcr.io/ggml-org/llama.cpp:<tag>`,
each backend in `full`, `light` and `server` forms; `server` is the one that
matters here):

- CPU: `server` (linux/amd64, arm64)
- Vulkan: `server-vulkan` (amd64, arm64)
- Intel SYCL: `server-intel` (amd64)
- OpenVINO: `server-openvino` (amd64)
- AMD ROCm: `server-rocm` (amd64)
- NVIDIA: `server-cuda`, `server-cuda13`

Source: https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md
(fetched 2026-12-21). That page says the GPU images are built by CI but not
tested beyond building.

Images from llama-swap (what Crisol deploys; it wraps llama-server):

- Legacy tags `ghcr.io/mostlygeek/llama-swap:cpu`, `:cuda`, `:vulkan`,
  `:intel`, `:musa`, and pinned forms such as `v166-cuda-b6795` (llama-swap
  version, backend, llama.cpp build). Crisol pins `v280-cuda-b13119`, so the
  same naming should give `v280-vulkan-b13119` and `v280-cpu-b13119`.
- Newer "unified" tags: `unified-cuda13`, `unified-cuda`, `unified-vulkan`.
- Source: https://github.com/mostlygeek/llama-swap (README, fetched
  2026-12-21).

**Could not verify:** whether the pinned `v280-vulkan-b13119` and
`v280-cpu-b13119` tags actually exist (check with `docker manifest inspect`
or the package page https://github.com/mostlygeek/llama-swap/pkgs/container/llama-swap);
the llama-swap docs gave no device flags for the vulkan and intel tags; the
wiki Docker page was empty. Vulkan in a container normally needs the
`/dev/dri` device passed in (`devices: - /dev/dri:/dev/dri`) and the
container user in the `render`/`video` group. That is standard Docker/Mesa
practice, not confirmed from the llama-swap docs.

## 2. What changes in Crisol (no code, listing only)

Read in this pass: `deploy/runtime/compose.yaml`, `deploy/runtime/.env.example`,
`deploy/runtime/llama-swap.yaml`, `config/models.yaml`,
`src/crisol/infrastructure/hardware/nvidia_smi.py`, and a grep for GPU terms.

| Area | Files | Change | Effort |
|---|---|---|---|
| Container | `deploy/runtime/compose.yaml`, `.env.example` | The `deploy: resources: reservations: devices: driver: nvidia` block is NVIDIA only. Needs a variant per backend: CPU (no device block), Vulkan (`/dev/dri`), tag in `.env` (`LLAMA_SWAP_TAG` currently `...-cuda-...`). Likely a compose override file per backend plus a chosen file in `.env`. | Small to medium |
| Runner flags | `deploy/runtime/llama-swap.yaml`, `config/models.yaml`, config generation (`src/crisol/application/llama_swap_config.py`) | Flags use `--n-gpu-layers 99 --flash-attn on --cache-type-k q8_0`. CPU needs `--n-gpu-layers 0` and thread tuning (`--threads`); Vulkan may need flash attention off (one Iris Xe test, section 3). Needs a per-backend flag set. | Medium |
| Hardware detection | `src/crisol/domain/hardware.py`, `src/crisol/infrastructure/hardware/nvidia_smi.py`, `src/crisol/config/settings.py` (`hardware: fake or nvidia-smi`), `src/crisol/bootstrap/ports.py` | Only `nvidia-smi` and a fake exist. Add a detector for CPU/iGPU that reports system RAM (an iGPU shares system RAM, so there is no separate VRAM figure). A new adapter or a widened `HardwareDetector` result; the port may need a field saying "shared memory". Per CLAUDE.md a port change needs an ADR. | Medium |
| Memory fit check | `src/crisol/application/fit_check.py` | Compares weights plus KV cache against VRAM with a CUDA overhead constant. On CPU/iGPU the budget is free system RAM. | Small |
| Runtime status | `src/crisol/application/runtime_control.py` | Prints "GPU memory ... nvidia-smi" and an "unavailable" line. Needs a RAM line for the CPU case. | Small |
| Tune and perf | `src/crisol/bootstrap/tune.py` (raises `TuneError` when no GPU sensor answers), `src/crisol/infrastructure/sensors/nvidia_smi_sensor.py`, `src/crisol/application/tuning/*` (`measure.py`, `run_one.py`, `start_state.py`, `residuals.py` reference GPU), `src/crisol/application/perf/*` (`resource_probes.py`, `stack_probes.py`, `perf_probes.py`), `docs/perf-baseline.md` | Tuning reads GPU memory and power. The CPU case needs a different sensor (RAM, CPU load) or must skip the GPU measures. The baselines are NVIDIA numbers and do not transfer. Tune parameters like layers offloaded stop mattering on CPU. | Large (largest item) |
| Doctor | `src/crisol/application/doctor/residency_checks.py` (GPU residency), `ui_checks.py` (rejects the `cuda` tag for Open WebUI, unrelated), `server_checks.py` | The residency check asks whether GPU memory is released when idle; it needs a no-GPU path. Add a check that the chosen backend's image and device (`/dev/dri`) are present. | Small to medium |
| Models | `config/models.yaml`, `docs/licenses.md` | Add the light model entry and its licence line; make it the default. | Small |
| Docs | `docs/install.md`, `docs/runtime.md`, README, `CHANGELOG.md`, ADR | New install path per hardware, ADR for the decision. | Small |

Overall: a **CPU-only** path is the cheapest (no device passing, no new driver
stack). Tune is the expensive part in every option. Estimate in whole
checkpoints, not hours: CPU only about one batch; adding Vulkan about one more
batch plus a risk spike.

## 3. Candidate light models

Refreshed 2026-12-21 from the Hugging Face API (model files, licence tags) and
the model cards (benchmarks). Terms used below:

- **GGUF / Q4_K_M**: the model file format llama.cpp reads, and a 4-bit
  version with mixed precision that is the usual size/quality trade. Sizes are
  the real Q4_K_M file sizes from the Hugging Face API. RAM needed is about
  file size x 1.3 to 1.5 at a few thousand tokens of context (the KV cache is
  the memory of the conversation so far).
- **Tool calling**: the model answers with a structured request such as
  "call `web_search` with this query" instead of plain text, and the program
  runs it. In llama.cpp this works through `llama-server --jinja`, which
  uses the **chat template** (the text recipe, stored inside the GGUF, that
  turns messages and tool definitions into the prompt). llama.cpp's own docs
  say any model gets at least a "Generic" handler, so tool calling is possible
  for all; a model trained on a known format works better.
  Source: https://github.com/ggml-org/llama.cpp/blob/master/docs/function-calling.md
- **BFCL v4** (Berkeley Function-Calling Leaderboard): a test of choosing and
  filling in the right tool call; higher is better. **TAU2-Bench**: a test of
  multi-step tool use in simulated customer-service tasks. **IFEval**: a test
  of following formatting instructions. **MMLU-Pro**: general knowledge
  questions. Every number below is **reported by the model's maker on its own
  card, with their own settings**; the same model scores differently on
  different cards (for example Qwen3.5-4B BFCL v4 is 50.3 on Qwen's card and
  55.12 on Liquid's card), so compare only within one card.
- "Chat template has tools" means I checked that the GGUF's embedded template
  text mentions tools (Hugging Face API); it does **not** prove the calls
  parse correctly in llama-server. Nothing here was run on the owner's machine.

| Model | Params | Q4_K_M | Licence (HF tag) | Tool calling in llama.cpp | Reported benchmarks (maker card) |
|---|---|---|---|---|---|
| Qwen3.5-0.8B (Feb 2026) | 0.8B | 0.53 GB | Apache-2.0 | Template has tools; trained for tools; could not verify a llama-server run | BFCL v4 25.3, TAU2 11.6 (Qwen card) |
| Qwen3.5-2B | 2B | 1.28 GB | Apache-2.0 | Same as above | BFCL v4 43.6, TAU2 48.8; MMLU-Pro 55.3 or 66.5 and IFEval 61.2 or 78.6 (card lists two modes; which is which not checked) |
| Qwen3.5-4B | 4B | 2.74 GB | Apache-2.0 | Same as above | BFCL v4 50.3 (Qwen card), 55.12 (Liquid card) |
| Qwen3-0.6B / 1.7B / 4B (2025) | 0.6 / 1.7 / 4B | 0.40 / 1.11 / 2.50 GB | Apache-2.0 | Qwen2.5/Hermes-style tool format, in llama.cpp's native list | No BFCL on their cards; 1.7B BFCL 4 is "--" in Qwen3.5's table. Older generation. |
| LFM3-1.7B (Oct 2026) | 1.7B | 1.10 GB | LFM Open License v1.0 (not Apache/MIT; free only below a USD 10M annual revenue threshold) | Template has tools; card says use a GGUF with the current template, "LFM3-compatible llama.cpp builds" | BFCL v4 71.39, IFEval 96.66 (Liquid card, highest in its own table) |
| LFM2.5-1.2B-Instruct | 1.2B | 0.73 GB | Same LFM licence | Template has tools (LFM2); not checked | BFCL v4 for 2.6B: 55.89; 1.2B not checked |
| MiniCPM5-2B (Sep 2026) | 2B | 1.56 GB | Apache-2.0 | Card documents llama.cpp with `--jinja` but says SGLang is the recommended backend for tool calls (own XML format); could not verify llama-server parsing | BFCL v4 62.65 (Liquid card) / see MiniCPM card (own table, 66.6 is its best column, mapping not checked) |
| MiniCPM5-1B | 1B | 0.69 GB | Apache-2.0 | Same caveat | Could not verify |
| Granite 4.2 3B (Aug 2026) | 3B | 2.24 GB | Apache-2.0 | Tagged tool-calling; llama.cpp docs use Granite 4.1 as an example with `--jinja`; template has tools | BFCL v4 52.41, MMLU-Pro 67.84 (IBM card) |
| Granite 4.0 H-Micro | 3B | 1.94 GB | Apache-2.0 | Same family | Could not verify |
| SmolLM3-3B (Jul 2025) | 3B | 1.92 GB | Apache-2.0 | Card documents tool calling (XML or Python style) | BFCL 92.3 (card, no thinking); this score is far above every other card in this table and is likely a different or easier setup, treat as not comparable |
| Gemma 4 E2B (Apr 2026) | 2.3B effective / 5.1B total | 3.11 GB | Apache-2.0 (changed from the earlier Gemma terms) | Card: native function calling | MMLU-Pro 60.0, TAU2 24.5 (Google card) |
| Gemma 4 E4B | 4.5B effective | 4.98 GB | Apache-2.0 | Same | MMLU-Pro 69.4, TAU2 42.2; BFCL v4 48.25 (Liquid card) |
| Gemma 3 1B / 4B (2025) | 1 / 4B | 0.81 / 2.49 GB | Gemma Terms of Use (not Apache) | Generic handler only | Could not verify |
| Llama 3.2 1B / 3B (2024) | 1.2 / 3.2B | 0.81 / 2.02 GB | Llama 3.2 Community Licence (use limits, naming terms) | Native handler in llama.cpp | Could not verify here; old |
| Phi-4-mini-instruct (2025) | 3.8B | 2.49 GB | MIT | Generic handler (llama.cpp docs list a Phi-4 example) | Could not verify |
| Ministral 3 3B (Dec 2025) | 3B | 2.15 GB | Apache-2.0 | Could not verify | Could not verify |

"Effective parameters" (Gemma 4 E2B/E4B) means the part of the model used per
token; the file still holds all weights, which is why E2B is 3.11 GB. "Params"
means billions of weights; more weights mean smarter but slower and larger.

Sources: Hugging Face API for sizes, licences and chat templates
(https://huggingface.co/api/models/<repo>?blobs=true) on unsloth/Qwen3.5-*-GGUF,
unsloth/Qwen3-*-GGUF, ggml-org/SmolLM3-3B-GGUF, LiquidAI/LFM3-1.7B-GGUF,
ibm-granite/granite-4.2-3b-GGUF, openbmb/MiniCPM5-*-GGUF,
unsloth/gemma-4-E*-it-GGUF and others; benchmark tables from the model cards
https://huggingface.co/Qwen/Qwen3.5-2B, https://huggingface.co/Qwen/Qwen3.5-4B,
https://huggingface.co/LiquidAI/LFM3-1.7B,
https://huggingface.co/ibm-granite/granite-4.2-3b,
https://huggingface.co/google/gemma-4-E2B-it,
https://huggingface.co/openbmb/MiniCPM5-2B,
https://huggingface.co/HuggingFaceTB/SmolLM3-3B. A web search roundup
(https://www.turingpost.com/p/slmslist) was used only to find candidate names.
Not found: a Qwen3.6 model below 27B (the Qwen3.6 GGUFs seen are 27B and
35B-A3B), and no SmolLM4 or Phi-5 small models.

### Ranking for the owner's machine (i7-8700, AVX2, 62 GiB RAM, CPU only)

The owner's machine has plenty of RAM, so file size matters mostly for speed:
decode speed on a CPU falls roughly in proportion to file size, because every
token reads the whole model from RAM.

**(a) Lightest usable: Qwen3.5-0.8B (0.53 GB, Apache-2.0).** It is the
smallest model with a current-generation tool-calling training and a verified
Apache licence. Honest limit: its own card gives BFCL v4 25.3 and TAU2 11.6,
so it will often pick the wrong tool or fumble arguments; use it for simple
single-tool questions, rewriting and routing, not for multi-step work.
Runner-up: MiniCPM5-1B (0.69 GB, Apache-2.0), but its tool numbers and
llama.cpp tool parsing are unverified. LFM2.5/LFM3 are small and strong on
paper but carry the revenue-capped licence, so they cannot be the shipped
default if "Apache/MIT only" is the rule.

**(b) Best quality under 2.5 GB, Apache/MIT only: Qwen3.5-2B (1.28 GB)**,
with **Granite 4.2 3B (2.24 GB)** and **MiniCPM5-2B (1.56 GB)** as
alternatives. Reasons: Qwen3.5-2B has the clearest numbers on its own card
(BFCL v4 43.6, TAU2 48.8), a template that handles tools, a recent
generation and a size about as small as the 1.7B Crisol already uses. Granite
4.2 3B is built explicitly for tool calling and reasoning and shows BFCL v4
52.41, but it is about 1.75x the file size, so about 1.75x slower to decode on
a CPU. MiniCPM5-2B claims the best 2B-class scores (BFCL v4 62.65 on Liquid's
card) but its card steers tool calls to SGLang, so its llama-server behaviour
is the least certain. If the licence rule is relaxed, LFM3-1.7B (1.10 GB) has
the best published tool-calling number in this table (71.39) at a smaller size.

None of these picks has been run in Crisol. The pick must be confirmed with a
short tool-calling test through llama-server on the owner's CPU (one tool, ten
questions) before it becomes the default; the eval harness is the place for it.

Speed (tokens per second, "decode" = writing the answer; "prefill" = reading
the prompt):

- Decode is limited by **memory bandwidth**, so a CPU and an iGPU that share
  the same RAM end up close. Reported: Iris Xe iGPU 18 vs CPU 19 tok/s
  (same i7); 0.77x to 1.18x the CPU across three 13th-gen laptops; one
  Intel iGPU Vulkan benchmark showed the CPU 2.8x faster at decode (25 vs 9
  tok/s). Sources: https://dev.to/gde/gemma-4-e2b-on-an-intel-iris-xe-laptop-vulkan-sycl-openvino-or-the-cpu-437f,
  https://github.com/jsapede/llama-intel-igpu-bench.
- Prefill is where the iGPU wins: 3.7x to 5.2x faster than CPU on Iris Xe;
  2x to 3x reported on UHD 630 (anecdote, same sources).
- Qwen3-1.7B on a 6-core x64 Windows CPU: decode about 20 to 24 tok/s,
  prefill about 145 tok/s (source: the Qwen3 1.7B GGUF page above).
  Apple M3 Max CPU: about 80 tok/s (1.7B), 163 tok/s (0.6B).
- Estimated ranges for a typical 6-core desktop CPU with dual-channel RAM:
  0.6B 40 to 80 tok/s, 1.7B 15 to 30, 4B 6 to 12. An older iGPU (UHD 630) on
  Vulkan: about the same or slower decode, faster prefill. These are my
  estimates from the sources above, not measurements.
- Why prefill matters: editor autocomplete and chat send long prompts, so a
  faster prefill can make the first token appear sooner even when decode
  is equal.

## 4. Options

| Option | Pros | Cons | Effort | Risk |
|---|---|---|---|---|
| A. CPU only | Works on every machine, no driver or device passing, one extra image tag, simplest doctor and compose. Decode as fast as an iGPU in most reports. | Slower prefill; uses the CPU cores, so the PC feels busy while it answers. | Lowest: about one batch (compose variant, flags, RAM-based detector, tune without GPU) | Low |
| B. iGPU only (Vulkan) | Frees the CPU; fast prefill. | Needs `/dev/dri` in the container, a working Mesa Vulkan driver, can be slower at decode; results vary by chip and power profile; may need flash attention off. Fails on machines without Vulkan. Tune still needs new sensors. | Medium to high | Medium to high: driver and container access differ per machine |
| C. Both (backend chosen at install, with CPU as fallback) | Covers every owner's machine; lets us measure which wins on his hardware and keep that as the default. | Most code: two compose variants, a detector that chooses, two flag sets, two perf baselines, doubled docs and doctor checks. | Highest: about two batches | Medium: more combinations to keep working |

Recommendation: **build CPU first (option A), design the backend as a setting
so Vulkan can be added later (path to C), and run a short measurement of the
chosen light model on both, on the owner's machine, before deciding on
Vulkan.** Reasons: decode speed is about equal on CPU and iGPU, decode is what
the user feels while reading; the CPU path has no hardware prerequisite; it
fits the earlier decision that with no GPU Crisol falls back to the fake
provider (that rule would become "falls back to CPU"); the backlog notes it is
unmeasured whether the iGPU beats the CPU. If the measurement shows a
clear prefill win on the owner's chip for the autocomplete use, add Vulkan as
an opt-in.

Suggested default light model (updated 2026-12-21): **Qwen3.5-2B Q4_K_M**
(Apache-2.0, 1.28 GB, about the same size as the Qwen3-1.7B already in
Crisol, a newer generation with published tool-calling scores), with
**Qwen3.5-0.8B** as the "super light" option and **Granite 4.2 3B** or
Qwen3.5-4B for machines with a faster CPU. Qwen3-1.7B stays the zero-download
fallback. This is a recommendation; the owner picks the model, and it needs
the tool-calling test above first.

## 5. Questions the owner must answer

Decisions:

1. CPU only, iGPU only, or both? (Recommendation: CPU first, Vulkan later.)
2. On which one does the light model run by default?
3. Which model is the default: Qwen3.5-2B (recommended), Qwen3.5-0.8B, Granite 4.2 3B or the existing Qwen3-1.7B? Are
   non-Apache licences (Llama, Gemma) acceptable, or Apache/MIT only?
4. Should Crisol also run on machines **without Docker GPU access** (CPU
   image) as the standard install, replacing "falls back to fake provider"?
5. Is a measurement spike on your machine allowed (a short run of the light
   model; it uses the CPU and iGPU, not the NVIDIA GPU)?

Facts only the owner's machine can give. Run these (none needs sudo):

- `lscpu | grep -E "Model name|^CPU\(s\)|Flags"` (CPU model, cores; check
  that flags include `avx2`)
- `lspci | grep -i -E "vga|3d|display"` (which graphics chips exist)
- `free -h` (total and free RAM; an iGPU shares it)
- `vulkaninfo --summary` (is Vulkan working and which device it lists; package
  `vulkan-tools`). The backlog records that this machine had an Intel UHD
  Graphics 630 with a working Mesa Vulkan driver, which is an older chip
  whose generation speed is probably no better than the CPU.
- `ls -l /dev/dri` (the device the container would need) and `id` (is your
  user in the `render` or `video` group)
- `docker info | grep -i -E "runtimes|Server Version"` (Docker present)
- `dmidecode`-style RAM speed needs sudo, so skip it; just say if it is
  dual-channel DDR4/DDR5 if you know it (this drives decode speed).

## 6. Measurement on the CPU and the choice (commit 278, 2026-12-21)

Setup: i7-8700, 6 threads (`--threads 6`, container limited to 6 CPUs), CPU
only (no GPU device), `llama-swap` image `v280-cpu-b13119`, config generated
by `crisol model apply` with `backend: cpu` (`--n-gpu-layers 0`), context
8192, one request at a time. Files: unsloth Q4_K_M for the two Qwen3.5
models, the existing local `Qwen3-1.7B-Q8_0.gguf` for the baseline. Quality:
`crisol bench eval --quick --yes --no-think` (30 IFEval, 20 BFCL, 30 GSM8K;
a small sample, wide range, greedy). Run window 23:01 to 23:34 (UTC-6); the
GSM8K run was stopped at the 35 minute cap, so two cells were missing; they
were filled in a second 19 minute run (23:42 to 00:00) with only the GSM8K
suite.

| Model (file) | Size | Decode tok/s | Prompt tok/s | BFCL (20) | IFEval (30) | GSM8K (30) |
|---|---|---|---|---|---|---|
| Qwen3.5-0.8B Q4_K_M | 0.53 GB | 41.3 | 287.4 | 9 | 15 | 17 |
| Qwen3.5-2B Q4_K_M | 1.28 GB | 19.7 | 136.8 | 14 | 21 | 21 |
| Qwen3-1.7B Q8_0 (baseline) | 1.83 GB | 14.2 | 82.5 | 18 | 22 | 23 |

GSM8K on the CPU, 30 items each: the 2B passed 21 (7 truncated) in 598 s,
19.9 s per item; the 1.7B Q8_0 passed 23 (1 truncated) in 463 s, 15.4 s per
item. The 95 percent range of a 30 item sample is about 15 to 16 points, so
the two are not distinguishable and the 0.8B (17 of 30) is the only one
clearly lower.

Speed is one request of 343 prompt tokens and up to 128 generated, greedy,
thinking off. BFCL items where the model answered in plain text instead of a
tool call: 0.8B 10 of 20, 2B 6 of 20, 1.7B 0 of 20.

Reading it:

- The 1.7B Q8_0 is the best in quality on these items and the slowest; it
  needs no download, so it stays the zero-download fallback.
- The 2B is within one IFEval item of the 1.7B and 1.4 times faster at decode;
  it is the better-quality option among the new files.
- The 0.8B is the fastest (about 3 times the 1.7B decode, 3.5 times its prompt
  speed) and the smallest. It follows instructions about half the time on
  IFEval and gets 17 of 30 on the GSM8K sample; it is for short simple
  answers (the owner's check of 2026-12-22: 8 of 8 basic questions right,
  3 with invented details), not for tool calls or facts that matter.

**Choice (owner decision of 2026-12-22, confirmed by the numbers):
Qwen3.5-0.8B Q4_K_M is the light model.** The bar is "answers basic
questions", not tools, and it answers at 41 tokens per second with the
smallest file. Qwen3.5-2B Q4_K_M is the better-quality option;
Qwen3-1.7B Q8_0 the zero-download fallback.

Not run: GSM8K for the 2B and the 1.7B (cap reached). The files'
sha256 were computed locally and not compared with a published value:
0.8B `bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517`,
2B `aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223`.
Licence: Apache-2.0 for both (Hugging Face tag, checked 2026-12-21).
