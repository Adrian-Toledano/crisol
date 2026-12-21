# crisol

A local AI platform on llama.cpp and llama-swap: chat in the terminal or in
Open WebUI, with a GPU idle policy so no model holds the GPU forever.

> Demo GIF: deferred (not recorded yet; there is no image here).

Status: v0.6.1 is prepared (Phase 6, `crisol bench eval`; its full real run is deferred, see docs/runtime.md). v0.6.0 is released (Phase 6, bench hardening and `crisol bench report`; before it Phase 5a, released as v0.5.0, VS Code through Continue.dev and Copilot
Chat), on top of Phase 4 (model management, v0.4.0, with a fix in v0.4.1) and
Phase 3 (v0.3.0): chat, `doctor`, `bench`, the thinking switch, a model
registry in `config/models.yaml`, Open WebUI on llama-swap (`crisol ui`),
and the `crisol model` and `crisol runtime` commands. v0.4.1 adds the
wait in `crisol ui` for Open WebUI before opening the browser.

Phase 4 was run end to end once by hand on 2026-12-18 on a throwaway
llama-swap with Qwen3-0.6B (add, pull, apply, chat with a preset id,
runtime, doctor, remove). Phase 3 was verified live on an RTX 4060 (8 GB)
with llama-swap v280 and Qwen3-1.7B and Qwen3-8B, and Open WebUI v0.14.0
once (login, the 8B model in the picker, a reply from the model). The
reflection loop is dropped (ADR-0034) and `crisol server` is deferred (ADR-0022). Phase 5a, VS Code through Continue.dev and Copilot Chat (`crisol connect
continue`, `crisol connect copilot`, plan §4, ADR-0029, guide:
[docs/editor.md](docs/editor.md)); both commands print
their settings, or with `--write` merge them into the editor's file (with a
backup). The doctor also checks the editor entries of `/v1/models`, `doctor
--deep` sends the requests an editor sends, and `--model` tab-completes.
Copilot Chat was tried in a real VS Code session on 2026-12-19 (Agent mode
answers with `Qwen3 1.7B · agent`); Continue is not installed and untested, and
tool-call quality is unverified. The guide ends with the checklist.

Not verified or not done yet:

- On a real server, not yet run: `model_download: hub`, a gated repo with a
  token, `model pull --force`, larger models and a ttl expiring (see
  `docs/backlog.md`).
- The onboarding has not been timed on a clean machine yet. The goal is the
  setup excluding downloads (under 2 minutes), with downloads reported and
  not capped (ADR-0023); that definition-of-done item stays open, see
  "Quickstart".
- `crisol ui stop` was run once but its result was not checked in detail, and
  the effect of Open WebUI's background-task switches on the ttl is unmeasured.
- `ttl: 0` and model ids containing "/" have not been checked against a live
  server.
- The demo GIF is deferred, and there is no license.

## What it does, and what it does not

Today:

- `crisol chat` streams a reply from any OpenAI-compatible server (one
  prompt, or a conversation when you give none).
- `crisol doctor` checks the server, the GPU idle policy, Open WebUI, the
  pinned image tags and the editor entries of `/v1/models`; `doctor --deep`
  also sends the requests an editor sends (loads a model).
- `crisol bench` measures speed, load time and VRAM (one reading of GPU 0 per
  prompt, not a true peak) per model, preset and flag set, with repeats and a
  median; `crisol bench report` shows the results side by side.
- `crisol bench eval` scores models on small public quality sets (IFEval,
  GSM8K, BFCL) and prints pass counts with a 95 percent range; it appends to
  its own `eval.csv`. `bench eval report` and `bench eval compare` read it.
- `crisol perf` times Crisol's own commands, the stack and the memory it uses,
  stores the rows in `perf.csv` and the slowest functions in `profile.csv`,
  and compares two commits (`perf run`, `report`, `compare`, `profile`).
- `crisol model` manages the models of `config/models.yaml` (list, show, add,
  set, remove, pull with a VRAM fit check) and `crisol model apply` generates
  `deploy/runtime/llama-swap.yaml` from it. Presets (`<base>:<preset>`) give a
  model variants that share one GGUF.
- `crisol runtime` shows and unloads the models llama-swap has loaded.
- `crisol ui` starts Open WebUI on llama-swap, waits until it answers (up to
  30 s) and opens the browser.

Deliberately not:

- No custom UI: Open WebUI is the UI
  ([ADR-0004](docs/adr/0004-integrate-open-webui.md)).
- No model stays loaded forever: every model has a ttl
  ([ADR-0005](docs/adr/0005-finite-ttl-one-resident-model.md)).
- No Ollama and no router mode: the engine is llama.cpp behind llama-swap
  ([ADR-0003](docs/adr/0003-llama-cpp-llama-swap-runtime.md)).

## Requirements

- Linux, Python 3.12 and [uv](https://docs.astral.sh/uv/).
- For the real server: an NVIDIA GPU and driver, Docker with the
  nvidia-container-toolkit, and the GGUF files named in
  `deploy/runtime/llama-swap.yaml` (`qwen3-1.7b-q8_0` is Qwen3-1.7B Q8_0, the
  first-run default; `qwen3-8b-q4_k_m` is Qwen3-8B Q4_K_M). An MoE model
  (see `docs/examples/models-moe.yaml`) also needs enough system RAM for its
  offloaded experts.
- No GPU needed for the fake provider (see "No GPU?").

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
guides. More detail: "Docker setup" in [docs/runtime.md](docs/runtime.md). The model commands, the id grammar and presets are
there too ("Model management").

Problems:

- `permission denied ... /var/run/docker.sock`: the group is not active yet;
  log out and back in.
- `could not select device driver "nvidia"`: the toolkit step was not
  applied; run `make docker-setup ARGS=--yes` again.

## Quickstart

Step times are the plan's estimates, except where a measured number is
given. Measured (warm cache, 2026-12-13, fresh clone on the maintainer's
machine, Docker and the model already present, llama-swap already running):
`make setup` 0.7 s (uv cache warm), `crisol --help` 1.0 s, `crisol ui
--help` 0.4 s, `crisol doctor` 0.6 s, `crisol chat "hello" --no-think` 1.0 s
(model already loaded). Downloads are reported, not capped (ADR-0023); on the
maintainer's connection (16.9 Mbit/s, about 2.1 MB/s):

| Download | Size | Time |
|---|---|---|
| `Qwen3-1.7B-Q8_0.gguf` (first run) | 1.83 GB | about 15 min, measured (not timed to the second) |
| `Qwen3-8B-Q4_K_M.gguf` (optional upgrade) | 5.03 GB | 2380.75 s (about 40 min), measured |
| Docker images (llama-swap, open-webui) | 7.19 GB and 5.75 GB on disk | not timed |

The clean-machine timed run of the whole path is still to do.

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
   [docs/runtime.md](docs/runtime.md#models)):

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

5. Check the setup (1 min). Every line should be PASS; a WARN or FAIL comes
   with a fix hint (see Troubleshooting):

   ```bash
   uv run crisol doctor
   ```

6. Talk to the model (1 min). The first request waits for the model to load:

   ```bash
   uv run crisol chat "hello"
   ```

7. Optional: measure it with
   `uv run crisol bench --model qwen3-1.7b-q8_0 --provider openai_compat`. Real
   runs also need `runtime: llamaswap` and `hardware: nvidia-smi` in the
   settings, or `bench` warns that the numbers are not real. See
   [docs/runtime.md](docs/runtime.md).

### Upgrade to the 8B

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
[docs/runtime.md](docs/runtime.md).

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
   chats. `crisol server` is deferred (ADR-0022). Coming from v0.3.x: run
   `crisol ui start` once so the llama-swap container is recreated with the
   new config folder mount (see "Model management" in
   [docs/runtime.md](docs/runtime.md#model-management)).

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
uv run crisol model pull qwen3-8b-q4_k_m    # checks the fit, then downloads
uv run crisol model apply                    # writes llama-swap.yaml (asks first if a model is running)
uv run crisol model list                     # files on disk, and whether the config is up to date
uv run crisol runtime status                 # what llama-swap has loaded
```

The two files, the id grammar and presets are explained in
[docs/runtime.md](docs/runtime.md#model-management). The bundled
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

## Usage

| Command | What it does |
|---|---|
| `crisol chat [PROMPT]` | Streams a reply; without a prompt it starts a conversation. `--think/--no-think` is the thinking switch. |
| `crisol doctor [--deep]` | Checks the setup; exit 1 on a FAIL. `--deep` loads a model ([table](docs/runtime.md#how-doctor-relates)). |
| `crisol bench` / `bench report` | Times the fixed prompts and appends to `bench.csv`; shows the CSV ([runtime.md](docs/runtime.md)). |
| `crisol bench eval` / `eval report` / `eval compare` | Scores models on IFEval, GSM8K and BFCL, shows and compares the results ([runtime.md](docs/runtime.md)). |
| `crisol perf run\|report\|compare\|profile` | Times the CLI, stack and memory probes ([runtime.md](docs/runtime.md#measuring-performance)). |
| `crisol tune plan\|noise\|run\|report\|choose\|confirm\|apply` | Finds server settings with a designed experiment ([runtime.md](docs/runtime.md)). |
| `crisol ui` / `ui start\|stop\|open` | Starts or stops Open WebUI on llama-swap and opens the browser. |
| `crisol model list\|show\|add\|set\|pull\|remove\|apply` | Manages the models in `config/models.yaml` and generates `llama-swap.yaml` ([runtime.md](docs/runtime.md)). |
| `crisol connect continue\|copilot [--write]` | Prints or writes the VS Code settings for the local models ([docs/editor.md](docs/editor.md)). |
| `crisol runtime status` / `unload <id>\|--all` | Shows the loaded models and the GPU memory; unloads models. |

Every command has `--help` with its options.

Deferred (ADR-0022): `crisol server`. Dropped (ADR-0034): `crisol loop run`, `crisol loop eval`.
Tab completion: `crisol --install-completion` installs it for your shell (restart the shell). Then
`crisol chat --model <TAB>` (also `bench`, `bench eval`, `model show|pull|set|remove`, `runtime unload` and
`connect continue|copilot --model`) completes aliases and runtime ids, and `<id>:<TAB>` the presets. In
bash, `:` splits words, so after the colon nothing completes unless you add
`COMP_WORDBREAKS=${COMP_WORDBREAKS//:}` to `~/.bashrc` before the completion script (Crisol does not edit
it).

## GPU idle policy

Each model has a ttl: after that many idle seconds llama-swap terminates the
`llama-server` process, so no GPU memory is held. One model is resident at a
time. Details, the tuning procedure with `bench`, and a known gap with Open
WebUI background requests are in [docs/runtime.md](docs/runtime.md).

## Troubleshooting

Run `crisol doctor`. Every WARN or FAIL, what it means and its fix are in one table:
[docs/runtime.md, "How `doctor` relates"](docs/runtime.md#how-doctor-relates).
A check reported as "skipped: server not reachable" or "no GPU detected": fix the
server first, and set `hardware: nvidia-smi` and check the driver.

## Extending

To add a provider, a registry, a CLI command or a port, follow the recipes
in [docs/architecture.md](docs/architecture.md#how-to-add-a-new-x).

## Roadmap and changelog

- Roadmap: deferred ideas are in [docs/backlog.md](docs/backlog.md) and the
  phases in [docs/plan.md](docs/plan.md).
- Changelog: [CHANGELOG.md](CHANGELOG.md).

## Development

```bash
uv run pytest            # unit and contract tests
uv run pytest -m slow    # needs a GPU, llama-swap or Docker
make check               # ruff, mypy --strict, import-linter, tests
```

Commits follow Conventional Commits, one behavior per commit; the workflow
is in [ADR-0018](docs/adr/0018-development-workflow.md). CI runs
`make check`.

## Architecture

The code is four layers (`domain`, `application`, `infrastructure`,
`entrypoints`) plus `config` and `bootstrap`; `make check` enforces them with
import-linter, so a forbidden import fails the build. The layer diagram, the
ports and adapters, one `crisol chat` call and the recipes to add a provider,
command or port are in [docs/architecture.md](docs/architecture.md). Why the
layers are enforced: [ADR-0002](docs/adr/0002-clean-architecture-enforced.md).
The full plan and the phases: [docs/plan.md](docs/plan.md).
