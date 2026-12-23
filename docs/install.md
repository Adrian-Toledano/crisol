# Install and quickstart

The full steps to run Crisol. The short version is in the
[README](../README.md#quickstart).

## Requirements

- Linux, Python 3.12 and [uv](https://docs.astral.sh/uv/). On a clean
  machine install uv first (`curl -LsSf https://astral.sh/uv/install.sh | sh`);
  uv fetches Python 3.12 itself when it is missing.
- For the real server: an NVIDIA GPU and driver, Docker with the
  nvidia-container-toolkit, and the GGUF files named in
  `deploy/runtime/llama-swap.yaml` (`qwen3-1.7b-q8_0` is Qwen3-1.7B Q8_0, the
  first-run default; `qwen3-8b-q4_k_m` is Qwen3-8B Q4_K_M). An MoE model
  (see [examples/models-moe.yaml](examples/models-moe.yaml)) also needs enough system RAM for its
  offloaded experts.
- No GPU needed for the fake provider (see "No GPU? Try it anyway" below).
- Optional, no NVIDIA GPU: the CPU backend, which needs Docker only (see
  "CPU backend (opt-in)" below).

## Install the system software (Docker and GPU support)

For Ubuntu, Debian-family distributions and Linux Mint with an NVIDIA driver
already installed. Skip it if `docker run --rm --gpus all ubuntu nvidia-smi`
already works.

1. Check the driver: `nvidia-smi` must print your GPU. The script never
   installs drivers.
2. Preview, which changes nothing:

   ```bash
   make docker-setup
   ```

3. Install. It asks for your sudo password, removes conflicting
   `docker.io`, `containerd` and `runc` packages (images are kept), installs
   Docker CE and the Compose plugin, installs the NVIDIA container toolkit,
   configures the GPU runtime and adds you to the `docker` group:

   ```bash
   make docker-setup ARGS=--yes
   # same thing, direct form:
   ./deploy/runtime/install-prereqs.sh --yes
   ```

   Run it as your normal user. Do not use `sudo ./...`: the script refuses
   to run as root and calls sudo itself where needed.
4. Log out and back in so the `docker` group applies (or run
   `newgrp docker` for the current terminal only). Check with `groups`.
5. Verify:

   ```bash
   docker compose version
   docker run --rm --gpus all ubuntu nvidia-smi
   ```

6. Update later (Docker and toolkit packages only, never the driver):

   ```bash
   make docker-setup ARGS="--upgrade --yes"
   ```

   Python libraries: `make setup`.

Linux Mint and other Ubuntu derivatives work: the script uses the Ubuntu
codename from `/etc/os-release` (`noble` on Mint 22). On a distribution that
is not Ubuntu or Debian based, install by hand from the
[Docker](https://docs.docker.com/engine/install/) and
[NVIDIA container toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)
guides. More detail: "Docker setup" in [runtime.md](runtime.md). The model commands, the id grammar and presets are
there too ("Model management").

Problems:

- `permission denied ... /var/run/docker.sock`: the group is not active yet;
  log out and back in.
- `could not select device driver "nvidia"`: the toolkit step was not
  applied; run `make docker-setup ARGS=--yes` again.

## Quickstart

Step 0, only on a clean machine: install
[uv](https://docs.astral.sh/uv/) (the official installer; it needs `curl`):

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then clone and run two scripts. They do the steps of the manual path below,
except the system software (Docker and the GPU toolkit:
`make docker-setup ARGS=--yes`, run by you). Neither uses sudo or overwrites
a file you have; both take `--dry-run`.

```bash
git clone https://github.com/Adrian-Toledano/crisol.git && cd crisol
./install.sh      # update the checkout, uv sync --locked, create the settings
                  # (real server if an NVIDIA GPU and Docker compose are found,
                  # fake provider otherwise), ~/models and deploy/runtime/.env
./quickstart.sh   # download the default model if missing, start the server
                  # (docker compose up -d may also pull the llama-swap and
                  # Open WebUI images, several GB), doctor, first chat.
                  # One question covers both; --yes skips it
                  # (it then waits for Open WebUI, 2 s per poll, up to
                  # CRISOL_WAIT_SECONDS, default 60)
                  # --mirror downloads the model from ModelScope instead of
                  # Hugging Face (off by default; same pinned sha256)
crisol model pull <id> --provider modelscope
                  # download a model from ModelScope; see "A second
                  # provider" in docs/runtime.md
```

Compose names the project after the folder (`runtime`). If a project with
that name already exists on the machine, set `COMPOSE_PROJECT_NAME` (for
example `COMPOSE_PROJECT_NAME=crisol`) to avoid a collision.

Run `./install.sh` again any time to update; when the environment is already
in sync it lists `uv sync --locked` under "Skipped".

Tested so far: the two scripts ran in a clean container with no GPU and no
Docker on 2026-12-22 and passed (the fake provider path). The real path also
ran on 2026-12-22 on the maintainer's PC (fresh clone, the 1.8 GB download
with its sha256 check in about 76 s at 24 MB/s, `compose up`, a chat on the
GPU, `crisol ui stop` and `start`) and passed. Not tested: a first-time pull
of the Docker images (they were already local), Docker-in-Docker, and a
machine without any earlier Crisol state.

Measured times (warm cache, 2026-12-13, fresh clone on the maintainer's
machine, Docker and the model already present, llama-swap already running):
`make setup` 0.7 s (uv cache warm), `crisol --help` 1.0 s (0.26 s since v0.8.1, see [perf-baseline.md](perf-baseline.md)), `crisol ui
--help` 0.4 s, `crisol doctor` 0.6 s, `crisol chat "hello" --no-think` 1.0 s
(model already loaded). Downloads are reported, not capped (ADR-0023); on the
maintainer's connection (16.9 Mbit/s, about 2.1 MB/s):

| Download | Size | Time |
|---|---|---|
| `Qwen3-1.7B-Q8_0.gguf` (first run) | 1.83 GB | about 15 min, measured (not timed to the second) |
| `Qwen3-8B-Q4_K_M.gguf` (optional upgrade) | 5.03 GB | 2380.75 s (about 40 min), measured |
| Docker images (llama-swap, open-webui) | 7.19 GB and 5.75 GB on disk | not timed |

### What the scripts do, by hand

The same steps without the scripts. Step times are the plan's estimates.

1. Install Docker and the nvidia-container-toolkit, if missing (3 min): see
   "Install the system software" above.
2. `git clone <repo> && cd crisol && make setup` (2 min).
3. Copy the settings (1 min):

   ```bash
   mkdir -p ~/.config/crisol
   cp config/crisol.example.yaml ~/.config/crisol/config.yaml
   ```

   Then set `provider: openai_compat`, `runtime: llamaswap`,
   `hardware: nvidia-smi` and `registry: yaml` in that file. The last one
   makes Crisol read its models (alias, llama-swap id, role) from
   `config/models.yaml` instead of the one-model fake registry. Add a model
   with `crisol model add` (see "Add a model" below) or by editing that
   file.
4. Download the default GGUF (Qwen3-1.7B Q8_0, 1,834,426,016 bytes, sha256
   `061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a`;
   network-bound, about 15 minutes measured at about 2 MB/s, see "Models" in
   [runtime.md](runtime.md#models)):

   ```bash
   mkdir -p ~/models
   curl -L -C - -o ~/models/Qwen3-1.7B-Q8_0.gguf https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf
   sha256sum ~/models/Qwen3-1.7B-Q8_0.gguf
   ```

   Then set `MODELS_DIR` (an absolute path to that folder) in
   `deploy/runtime/.env` (start from `.env.example`) and start the server:

   ```bash
   docker compose -f deploy/runtime/compose.yaml up -d
   ```

   Compose names the project after the folder (`runtime`). If a project with
   that name already exists on the machine, set `COMPOSE_PROJECT_NAME` (for
   example `COMPOSE_PROJECT_NAME=crisol`) to avoid a collision.

5. Check the setup (1 min). On a first run expect a few WARN lines: the
   default 8B model is not downloaded by the quickstart, and Open WebUI may
   still be starting. A WARN or FAIL comes with a fix hint (see Troubleshooting in the [README](../README.md#troubleshooting)):

   ```bash
   uv run crisol doctor
   ```

6. Talk to the model (1 min). The first request waits for the model to load:

   ```bash
   uv run crisol chat "hello" --no-think
   ```

7. Optional: measure it with
   `uv run crisol bench --model qwen3-1.7b-q8_0 --provider openai_compat`. Real
   runs also need `runtime: llamaswap` and `hardware: nvidia-smi` in the
   settings, or `bench` warns that the numbers are not real. See
   [runtime.md](runtime.md).

**Optional: upgrade to the 8B.**

`qwen3-8b-q4_k_m` (Qwen3-8B Q4_K_M, 5.03 GB, about 40 minutes measured)
answers better and needs more VRAM. Download it next to the first file:

```bash
curl -L -C - -o ~/models/Qwen3-8B-Q4_K_M.gguf https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf
sha256sum ~/models/Qwen3-8B-Q4_K_M.gguf
```

The hash must be `d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785`.
Then use it for one chat with `uv run crisol chat --model qwen3-8b-q4_k_m
"hello"`, or make it the default with `default_model: qwen3-8b-q4_k_m` in
`~/.config/crisol/config.yaml`. Coming from an older checkout: the alias
`chat-dense` is now `qwen3-8b-q4_k_m`.

A smaller alternative (Qwen3-1.7B Q4_K_M by Unsloth, 1.11 GB) is documented
but not configured; see "Alternative first-run model" in
[runtime.md](runtime.md).

Qwen3 thinks before it answers. `crisol chat` shows that text dimmed, above
the reply, and a short question can spend hundreds of tokens on it. Use
`--no-think` (or `think: false` in the settings, which `bench` also honors)
for short, fast replies. `--think` sends nothing: it only cancels
`think: false` from the settings, and the server default applies.

8. Open the chat UI (2 min). This starts llama-swap (if it is not running)
   and Open WebUI, which listens on `http://127.0.0.1:3001`, waits until it
   answers (up to 30 s) and opens the browser:

   ```bash
   uv run crisol ui
   # the same, in two steps:
   uv run crisol ui start
   uv run crisol ui open
   ```

   Run `crisol ui` from the root of the checkout. Port 3001 must be free:
   stop any other Open WebUI container first. The first account you create
   is the admin. `uv run crisol ui stop` stops Open WebUI and keeps your
   chats. Coming from v0.3.x: run
   `crisol ui start` once so the llama-swap container is recreated with the
   new config folder mount (see "Model management" in
   [runtime.md](runtime.md#model-management)).

   The first `crisol ui start` pulls the Open WebUI image (about 5.75 GB on disk) and the
   first start can take a minute or two before the page answers. A fresh
   clone has no `deploy/runtime/.env` until you copy `.env.example`, so
   `crisol doctor` WARNs "Image pinned" and, before `ui start`, "Open WebUI
   reachable"; both clear after those steps.

### Add a model

`config/models.yaml` is the source of truth for the models; `crisol model`
edits it and generates the llama-swap config from it (a hand edit of
`deploy/runtime/llama-swap.yaml` is overwritten by the next `apply`). Needs
`registry: yaml` and, for the fit check, `hardware: nvidia-smi` (or pass
`--vram 8GiB`):

```bash
uv run crisol model add qwen3-8b-q4_k_m --repo Qwen/Qwen3-8B-GGUF --file Qwen3-8B-Q4_K_M.gguf --ctx-size 16384
uv run crisol model pull qwen3-8b-q4_k_m    # checks the fit, shows the licence and asks (--yes skips), then downloads
uv run crisol model apply                    # writes llama-swap.yaml (asks first if a model is running)
uv run crisol model list                     # files on disk, and whether the config is up to date
uv run crisol runtime status                 # what llama-swap has loaded
```

The two files, the id grammar and presets are explained in
[runtime.md](runtime.md#model-management). The bundled
`config/models.yaml` has no download source for its two models, so use the
`curl` commands above for them, or `crisol model set <id> --repo <owner>/<repo>` to give one.

## No GPU? Try it anyway

The default settings use fake adapters, so this needs no server and no GPU.
The reply is canned text, not a model answer. With the fake runtime the
doctor WARNs "skipped: fake runtime" for every check that needs a server
(Open WebUI, the image tags and the editor checks; nothing is probed or
read) and "skipped: no GPU detected" for the GPU one:

```bash
uv run crisol chat "hello" --provider fake
uv run crisol doctor --provider fake
```

## CPU backend (opt-in)

The default stays the fake provider, and the CUDA backend when a GPU is
there. The CPU backend runs a light model on the processor of a machine with
no NVIDIA GPU. Nothing selects it for you; you turn it on:

1. Set `backend: cpu` in the settings file (or `CRISOL_BACKEND=cpu`).
2. Keep `LLAMA_SWAP_CPU_TAG` in `deploy/runtime/.env` at a pinned tag
   (`install.sh` writes `.env` from `.env.example`).
3. Register the light model, Qwen3.5-0.8B Q4_K_M (0.53 GB), and apply:
   the commands are in
   [runtime.md](runtime.md#light-models-on-the-cpu-not-shipped-as-defaults).
4. Start the server: `docker compose -f deploy/runtime/compose.cpu.yaml up -d`.
5. `uv run crisol doctor` checks the tag and skips the GPU checks.

On an i7-8700 with 6 threads the 0.8B decodes at about 41 tokens per second.
It is for short, simple answers and can invent details. Integrated graphics
(Vulkan) is a later option.

## GPU idle policy

Each model has a ttl: after that many idle seconds llama-swap terminates the
`llama-server` process, so no GPU memory is held. One model is resident at a
time. Details, the tuning procedure with `bench`, and a known gap with Open
WebUI background requests are in [runtime.md](runtime.md).
