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
| `crisol chat [PROMPT] [--model ALIAS] [--provider P] [--think/--no-think]` | Streams a reply; without a prompt it starts a conversation. A model that thinks shows it dimmed first; `--no-think` (or `think: false` in the config) turns it off; `--think` cancels that setting and sends nothing. |
| `crisol doctor [--json] [--deep] [--provider P]` | Checks the setup; exit 1 on a FAIL. `--deep` is opt-in: it also sends the requests an editor sends, which loads a model and can swap the one that is loaded. |
| `crisol bench [-m M]... [--presets] [--repeat N] [--think/--no-think] [--provider P]` | Runs the fixed prompts (one warmup, then N repeats, median), appends rows to `~/.local/share/crisol/bench.csv`. |
| `crisol bench report [--csv F] [-m M]... [--all]` | Shows the bench CSV as a table, read only. |
| `crisol bench eval [-m M]... [--presets] [--suite S]... [--limit N] [--think/--no-think] [--provider P] [--csv F] [--yes]` | Scores models on IFEval, GSM8K and BFCL (BFCL needs `llama-server --jinja`); appends one row per item to `~/.local/share/crisol/eval.csv` (`CRISOL_EVAL_CSV`), prints a line per finished item and pass counts with a 95 percent range. A run with thinking on takes very long, so one of more than 60 items per model asks first; `--yes` skips the question (needed without a terminal). |
| `crisol bench eval report [--csv F] [-m M]... [--suite S]... [--all] [--wide]` | Shows the eval CSV as a table, read only. |
| `crisol bench eval compare A B --suite S [--csv F]` | Compares the newest runs of two ids item by item with an exact sign test. |
| `crisol perf run [--group cli\|stack\|memory]... [--repeats N] [--yes]` | Times the probes of the chosen groups (with no `--group`, only the probes that need neither the stack nor the GPU: `cli.help`, `cli.version`, `cli.imports`, `memory.rss_help`, `memory.rss_tune_plan`) and appends rows to `~/.local/share/crisol/perf/perf.csv` (`CRISOL_PERF_DIR`); asks first. `perf report`, `perf compare BEFORE AFTER` and `perf profile [COMMAND]...` read or extend it. See `docs/runtime.md`, "Measuring performance". |
| `crisol tune plan\|noise\|run\|report\|choose\|confirm\|apply FILE` | Finds good server settings (context size, KV cache type, batch sizes) with a small designed experiment, in short resumable sittings of about 20 minutes; `apply` writes a preset only after a passing confirmation. Needs the GPU free. See `docs/runtime.md`, "Tuning server settings with `crisol tune`", and `config/tune/ctx-kv-batch.yaml`. |
| `crisol ui` | Runs `ui start` (which waits up to 30 s for Open WebUI) and then `ui open`; does not open the browser if the start fails or Open WebUI is still starting. |
| `crisol ui start` | Starts llama-swap and Open WebUI (`docker compose up -d`), waits until Open WebUI answers, then prints the URL. If it is still starting after 30 s it says so and exits 0. |
| `crisol ui stop` | Stops and removes only the Open WebUI container; llama-swap and the chat volume stay. |
| `crisol ui open` | Opens `http://127.0.0.1:3001` in the browser and prints it; does not wait. |
| `crisol model list` / `show <id>` | Lists every model and preset and whether its file is on disk (and whether `llama-swap.yaml` is out of date); shows one model's parameters and bench numbers. |
| `crisol model add\|set <id> [options]` | Registers or changes a base model or a `<base>:<preset>` in `config/models.yaml`. Does not touch llama-swap. |
| `crisol model pull <id> [--force] [--dry-run] [--vram SIZE]` | Checks that the model fits the VRAM, then downloads its GGUF. |
| `crisol model remove <id> [--file\|--presets\|--all]` | Deletes the file, the presets or the entry; a loaded model's file is refused. |
| `crisol model apply [--yes\|-y]` | Generates `deploy/runtime/llama-swap.yaml` from `models.yaml`; asks first when a model is running, because the change unloads it. |
| `crisol connect continue [--model M]... [--presets] [--write [--path P] [--yes]]` | Prints a Continue (VS Code) `config.yaml` for the local models to standard output. With `--write` it instead merges the models into `~/.continue/config.yaml` (or `--path`): other keys and models stay, same-name models are skipped (`--yes` replaces them), and the old file is saved first as `config.yaml.bak-<time>`; rewriting drops the file's YAML comments (the backup keeps them). Reads `config/models.yaml`, so it needs `CRISOL_REGISTRY=yaml` (or `registry: yaml` in settings). `--model` keeps the named models (alias, runtime id or `base:preset`); `--presets` adds the presets. |
| `crisol connect copilot [--model M]... [--presets] [--write [--editor code\|insiders\|vscodium] [--path P] [--yes]]` | Prints a Copilot Chat `chatLanguageModels.json` group (a `customendpoint` group named Crisol, in the array VS Code keeps) to standard output and where to paste it to standard error; with `--write` it writes the file instead. Reads `config/models.yaml` (needs `CRISOL_REGISTRY=yaml`). Same `--model` and `--presets` as `continue`. With `--write` it merges the group into VS Code's `chatLanguageModels.json` (`--editor` picks the build, `--path` overrides, profiles need `--path`): other groups stay, same-id models are skipped (`--yes` replaces them), empty placeholder models are dropped; it saves `chatLanguageModels.json.bak-<time>`, checks a temp file and swaps it in atomically, and refuses JSONC (a file with `//` comments), a file that is not UTF-8 or a non-array file untouched. No key is written; `maxOutputTokens`, the key and tool-calling quality are UNVERIFIED. |
| `crisol runtime status` | Shows the loaded models, their state and ttl, and the GPU memory. |
| `crisol runtime unload <id>` / `--all` | Unloads one model or all of them; with neither it unloads nothing and exits 1. |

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

Each current `crisol doctor` WARN or FAIL and its fix:

| Check | Status | Meaning | Fix |
|---|---|---|---|
| Server reachable | FAIL | The server does not answer. | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Default model configured | FAIL | The `default_model` alias is not registered. | Set `default_model` to a registered alias. |
| Default model configured | FAIL | The server does not list the model, or the list cannot be read. | Add it to `llama-swap.yaml` (or start the server). |
| Model files present | WARN | A registered model's GGUF is not in the models folder. | `crisol model pull <id>`, or `crisol model remove <id> --all` if abandoned. |
| Models folder matches the .env | WARN | `CRISOL_MODELS_DIR` differs from `MODELS_DIR` in `deploy/runtime/.env`, or it cannot be compared. | Set both to the same folder, then `crisol ui start` to recreate the container. |
| TTL policy | WARN | A model has no ttl or `ttl: 0`. | Set a `ttl` on it ([ADR-0005](docs/adr/0005-finite-ttl-one-resident-model.md)). |
| TTL policy | WARN | The llama-swap file cannot be read. | Set `llama_swap_config` to the file in use. |
| Multiple models running | WARN | More than one model is loaded. | Remove llama-swap groups or matrix entries. |
| Orphaned GPU process | WARN | The GPU is held while no model runs. | `crisol runtime unload --all`, then recreate the container if it stays held |
| Open WebUI reachable | WARN | Open WebUI does not answer on port 3001 (it is optional). | `crisol ui start`; on the first start wait a minute or two. |
| Image pinned | WARN | `LLAMA_SWAP_TAG` or `OPEN_WEBUI_TAG` is missing or floating, or `.env` cannot be read. | Pin a versioned tag in `deploy/runtime/.env` ([ADR-0015](docs/adr/0015-runtime-stack-in-pinned-docker-compose.md)); run from the checkout root. |
| Editor endpoint answers | FAIL | `/v1/models` does not answer or is not a model list. | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Editor key consistent | FAIL | `/v1/models` answers 401: the server wants a key and crisol sends none. | Remove `apiKeys` from the llama-swap config. |
| Editor models listed | FAIL | A generated id (base or preset) is not listed by `/v1/models`. | `crisol model apply`, then check that llama-swap loaded it. |
| Editor tool calling advertised | WARN | A model generated with tool use does not show `function_calling` (the key name is unverified). | Informational: llama-swap may not advertise it. |
| Editor context length | FAIL / WARN | FAIL: advertised `context_length` is below the configured window. WARN: none advertised. | Compare `--ctx-size` with the entry; `crisol model apply`. |
| Editor agent context | WARN | No tool-capable entry (a model or a preset) has a window of 40000 tokens, so agent mode is impossible; VS Code agent mode sends about 36k tokens before you type. | `crisol model add <id>:agent --ctx-size 40960`, then `crisol model apply`. A model that does not fit 8 GB at that size cannot do agent work. |
| Any | WARN | "skipped: server not reachable" or "no GPU detected". | Fix the server first; set `hardware: nvidia-smi` and check the driver. |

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

### Layers

The code is split in four layers plus two wiring modules. An arrow means
"imports from". Entrypoints never import `infrastructure` directly: they get
adapters through `bootstrap`, the only module that builds them.

```mermaid
flowchart LR
    entrypoints["entrypoints (CLI)"]
    bootstrap["bootstrap.py"]
    application["application (use cases)"]
    infrastructure["infrastructure (adapters)"]
    domain["domain (entities and ports)"]

    entrypoints --> application
    entrypoints --> bootstrap
    bootstrap --> infrastructure
    application --> domain
    infrastructure --> domain
```

Legend: only the arrows that carry the rule are drawn. `entrypoints` and
`bootstrap` also import `domain` and `config` (the settings), `domain`
imports nothing from the project (standard library only), and `config` does
not import `domain`. `application` and `infrastructure` never import each
other.

### Two sides

The driving side is whoever starts an action; the driven side is what Crisol
calls out to. `application` talks to ports (interfaces in `domain`), and the
adapters in `infrastructure` implement those ports. Every port also has a fake
in `infrastructure/fakes`, which `bootstrap` picks when the setting says
"fake". The next three diagrams cut that picture into pieces. The reflection
loop and the SQLite run store are dropped (ADR-0034), the HTTP server is
deferred (ADR-0022), and none is drawn.

Ports and adapters: who calls whom.

```mermaid
flowchart LR
    cli["CLI commands<br/>chat, doctor, bench, model, runtime, ui"]
    app["application<br/>ChatSession, doctor checks, bench runner,<br/>model use cases, runtime control, UiController"]
    ports["domain ports<br/>LLMProvider, ModelRegistry, ModelRuntime,<br/>HardwareDetector, ModelConfigSource, ModelStore"]
    adapters["infrastructure<br/>adapters and fakes"]

    cli --> app
    app --> ports
    adapters -.->|implements| ports
```

Legend: an arrow into `ports` means "implements".

Adapters and what they reach (an arrow is a call out of the process or a
file access).

```mermaid
flowchart LR
    subgraph adapters["infrastructure adapters"]
        provider["OpenAICompatProvider"]
        runtime["LlamaSwapRuntime"]
        smi["NvidiaSmiDetector"]
        reader["LlamaSwapConfigReader"]
        registry["YamlModelRegistry"]
        stores["HttpModelStore, HubModelStore"]
    end

    subgraph driven["driven side"]
        swap["llama-swap (HTTP, port 8080)"]
        nvidia["nvidia-smi (subprocess)"]
        swapyaml["llama-swap.yaml (file)"]
        modelsyaml["config/models.yaml (file)"]
        hf["Hugging Face (download)"]
    end

    provider --> swap
    runtime --> swap
    smi --> nvidia
    reader --> swapyaml
    registry --> modelsyaml
    stores --> hf
```

Open WebUI and Docker Compose. There is no port for them: `bootstrap`
injects plain functions into `UiController` and the doctor checks, so
`application` never imports them.

```mermaid
flowchart LR
    ctl["application<br/>UiController, Open WebUI doctor checks"]
    fns["infrastructure/compose<br/>run_command, port_in_use,<br/>http_status, read_env_file"]

    subgraph stack["docker compose stack"]
        webui["Open WebUI (port 3001)"]
        swap["llama-swap (port 8080)"]
    end

    ctl -->|"functions injected by bootstrap"| fns
    fns -->|"ui start, stop"| stack
    fns -->|"doctor GET"| webui
    webui -->|"only model backend"| swap
```

The `llama-swap.yaml`
file is read by llama-swap and also by `LlamaSwapConfigReader` (the
`ModelConfigSource` adapter), so `crisol doctor` can check each model's ttl.
The browser opener is `webbrowser.open` from the standard library.
`bootstrap` builds `NvidiaSmiDetector` when the `hardware` setting is
"nvidia-smi" (default "fake"), and `LlamaSwapConfigReader` when `runtime` is
"llamaswap". It builds `YamlModelRegistry`, which reads `config/models.yaml`,
when `registry` is "yaml" (default "fake"), and the model store named by
`model_download` ("http", "hub" or "fake"). The model files, the generated
`llama-swap.yaml` and the runtime commands are drawn in
[docs/architecture.md](docs/architecture.md#phase-4-how-models-are-managed).

### One `crisol chat` call

What happens when the user runs `crisol chat "hello"`. Text is printed as
each chunk arrives, not after the full reply.

```mermaid
sequenceDiagram
    actor User
    participant Chat as chat_command
    participant Boot as bootstrap.build_container
    participant Session as ChatSession
    participant Port as LLMProvider port
    participant Prov as OpenAICompatProvider
    participant Swap as llama-swap

    User->>Chat: crisol chat "hello"
    Chat->>Chat: load_settings()
    Chat->>Boot: build_container(settings)
    Boot-->>Chat: Container (provider, registry, runtime, ...)
    Chat->>Session: ChatSession(provider, registry)
    Chat->>Session: stream(text, alias)
    Session->>Port: stream_chat(request)
    Port->>Prov: stream_chat(request)
    Prov->>Swap: POST chat completions (stream)
    loop each chunk
        Swap-->>Prov: SSE event
        Prov-->>Session: ChatChunk
        Session-->>Chat: ChatChunk
        Chat-->>User: console.print(chunk.delta)
    end
    Chat-->>User: footer (tokens, speed)
```

Legend: `LLMProvider` is the port; `OpenAICompatProvider` is the adapter that
`build_container` picks when `provider` is `openai_compat` (otherwise a fake).

### Where to look

- [docs/architecture.md](docs/architecture.md): what exists today and how to
  add a provider, command or port.
- [docs/adr/0002-clean-architecture-enforced.md](docs/adr/0002-clean-architecture-enforced.md):
  why the layers are enforced.
- [docs/plan.md](docs/plan.md): the full plan and the phases.

`make check` enforces these rules with import-linter, so a forbidden import
fails the build.
