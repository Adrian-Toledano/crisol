# Light models without an NVIDIA GPU: decision note

Status: **waiting for the owner's decision** (2026-12-21). Nothing is
implemented. This note is for a reader who is not an expert in GPUs; each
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

Sizes are Q4_K_M files (4-bit with mixed precision; a good default size/quality
trade). RAM is file size plus KV cache (the memory of the conversation so far)
plus overhead, a rule of thumb of file size x 1.3 to 1.5 at a few thousand
tokens of context. All speeds are **estimates**, not measurements on the
owner's machine.

| Model | Params | Q4_K_M size | RAM about | Licence | Notes |
|---|---|---|---|---|---|
| Qwen3-0.6B | 0.6B | 0.4 to 0.5 GB | 1 GB | Apache-2.0 | Weak at following instructions and tools; fine for autocomplete-level or routing. |
| Qwen3-1.7B | 1.7B | 1.1 to 1.2 GB | 2 GB | Apache-2.0 | Already in Crisol (`Qwen3 1.7B`). Good first default: no new download for the owner. |
| Qwen3-4B | 4B | 2.5 GB | 3.5 GB | Apache-2.0 | Clearly smarter; slow on CPU (about half the 1.7B speed). |
| Llama 3.2 1B / 3B | 1.2B / 3.2B | about 0.8 / 2.0 GB | 1.5 / 3 GB | Llama 3.2 Community Licence (not Apache; use limits and naming terms) | Not verified in this pass. |
| Gemma 3 1B / 4B | 1B / 4B | about 0.8 / 2.5 GB | 1.5 / 3.5 GB | Gemma Terms of Use (not Apache) | Not verified in this pass. |
| Phi-4-mini | 3.8B | about 2.5 GB | 3.5 GB | MIT | Not verified in this pass. |
| SmolLM2 1.7B | 1.7B | about 1.1 GB | 2 GB | Apache-2.0 | Not verified in this pass. |

Verified this pass (web search): Qwen3 sizes and Apache-2.0. Rows marked "Not
verified" come from my general knowledge; check the model card before
choosing. Sources for Qwen3 sizes and speeds:
https://github.com/QwenLM/Qwen3, https://huggingface.co/ggufvault/Qwen3-0.6B-GGUF,
https://www.zxo.com/gguf/qwen/qwen3-4b-gguf/, https://tecadmin.net/models/qwen/.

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

Suggested default light model: **Qwen3-1.7B Q4_K_M** (Apache-2.0, already in
Crisol, about 1.2 GB, about 15 to 30 tok/s estimated on CPU), with Qwen3-0.6B
as the "super light" option for older machines. Switch to Qwen3-4B only for
machines with a fast CPU. This is a recommendation; the owner picks the model.

## 5. Questions the owner must answer

Decisions:

1. CPU only, iGPU only, or both? (Recommendation: CPU first, Vulkan later.)
2. On which one does the light model run by default?
3. Which model is the default: Qwen3-1.7B (recommended), 0.6B or 4B? Are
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
