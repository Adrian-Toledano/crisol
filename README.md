# crisol

A local AI platform (chat, reflection loop, Open WebUI integration) that runs
on llama.cpp and llama-swap.

Status: Phase 1 is done (v0.2.0): chat, `doctor`, `bench` and the thinking
switch. It has been run against a real llama-swap v280 with Qwen3-8B on an
RTX 4060 (8 GB). Open WebUI on llama-swap ships in v0.3.0 (start it with `crisol ui up`;
not yet run live, see [docs/runtime.md](docs/runtime.md)). The
reflection loop and `crisol server` are deferred (ADR-0022). Not done yet:
`code-moe` still has a
placeholder model, `ttl: 0` and model ids containing "/" have not been
checked against a live server, there is no demo GIF, and there is no
license. The step times in the quickstart are the plan's estimates, not
measurements.

## What it does, and what it does not

Today:

- `crisol chat` streams a reply from any OpenAI-compatible server.
- `crisol doctor` checks the server, the GPU idle policy, Open WebUI and
  the pinned image tags.
- `crisol bench` measures speed and VRAM (one reading of GPU 0 per prompt,
  not a true peak) per model and flag set.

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
  `deploy/runtime/llama-swap.yaml` (`chat-dense` is Qwen3-8B Q4_K_M; the
  `code-moe` entry holds a placeholder for the file name). The MoE model also needs enough
  system RAM for its offloaded experts.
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
guides. More detail: "Docker setup" in [docs/runtime.md](docs/runtime.md).

Problems:

- `permission denied ... /var/run/docker.sock`: the group is not active yet;
  log out and back in.
- `could not select device driver "nvidia"`: the toolkit step was not
  applied; run `make docker-setup ARGS=--yes` again.

## Quickstart

Step times are the plan's estimates.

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
   `config/models.yaml` instead of the one-model fake registry; edit that
   file to add a model.
4. Download the default GGUF (Qwen3-8B Q4_K_M, see "Models" in
   [docs/runtime.md](docs/runtime.md#models)) into a folder, set
   `MODELS_DIR` in `deploy/runtime/.env` (start from `.env.example`), and
   start the server (about 5 min, network-bound):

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
   `uv run crisol bench --model chat-dense --provider openai_compat`. Real
   runs also need `runtime: llamaswap` and `hardware: nvidia-smi` in the
   settings, or `bench` warns that the numbers are not real. See
   [docs/runtime.md](docs/runtime.md).

Qwen3 thinks before it answers. `crisol chat` shows that text dimmed, above
the reply, and a short question can spend hundreds of tokens on it. Use
`--no-think` (or `think: false` in the settings, which `bench` also honors)
for short, fast replies. `--think` sends nothing: it only cancels
`think: false` from the settings, and the server default applies.

8. Open the chat UI (2 min). This starts llama-swap (if it is not running)
   and Open WebUI, which listens on `http://127.0.0.1:3000`:

   ```bash
   uv run crisol ui up
   uv run crisol ui open
   ```

   Run `crisol ui` from the root of the checkout. Port 3000 must be free:
   stop any other Open WebUI container first. The first account you create
   is the admin. `uv run crisol ui down` stops Open WebUI and keeps your
   chats. `crisol server` is deferred (ADR-0022).

## No GPU? Try it anyway

The default settings use fake adapters, so this needs no server and no GPU.
The reply is canned text, not a model answer:

```bash
uv run crisol chat "hello" --provider fake
uv run crisol doctor --provider fake
```

## Usage

| Command | What it does |
|---|---|
| `crisol chat TEXT [--model ALIAS] [--provider P] [--think/--no-think]` | Streams a reply. A model that thinks shows it dimmed first; `--no-think` (or `think: false` in the config) turns it off; `--think` cancels that setting and sends nothing. |
| `crisol doctor [--json] [--provider P]` | Checks the setup; exit 1 on a FAIL. |
| `crisol bench [--model M] [--provider P]` | Runs the fixed prompts, appends rows to `~/.local/share/crisol/bench.csv`. |
| `crisol ui up` | Starts llama-swap and Open WebUI (`docker compose up -d`); prints the URL. |
| `crisol ui down` | Stops and removes only the Open WebUI container; llama-swap and the chat volume stay. |
| `crisol ui open` | Opens `http://127.0.0.1:3000` in the browser and prints it. |

Deferred (ADR-0022): `crisol server`, `crisol loop run`, `crisol loop eval`.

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
| TTL policy | WARN | A model has no ttl or `ttl: 0`. | Set a `ttl` on it ([ADR-0005](docs/adr/0005-finite-ttl-one-resident-model.md)). |
| TTL policy | WARN | The llama-swap file cannot be read. | Set `llama_swap_config` to the file in use. |
| Multiple models running | WARN | More than one model is loaded. | Remove llama-swap groups or matrix entries. |
| Orphaned GPU process | WARN | The GPU is held while no model runs. | `docker compose -f deploy/runtime/compose.yaml restart` |
| Open WebUI reachable | WARN | Open WebUI does not answer on port 3000 (it is optional). | `crisol ui up`; on the first start wait a minute or two. |
| Image pinned | WARN | `LLAMA_SWAP_TAG` or `OPEN_WEBUI_TAG` is missing or floating, or `.env` cannot be read. | Pin a versioned tag in `deploy/runtime/.env` ([ADR-0015](docs/adr/0015-runtime-stack-in-pinned-docker-compose.md)); run from the checkout root. |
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
flowchart TD
    entrypoints["entrypoints (CLI)"]
    bootstrap["bootstrap.py"]
    config["config"]
    application["application (use cases)"]
    infrastructure["infrastructure (adapters)"]
    domain["domain (entities and ports)"]

    entrypoints --> application
    entrypoints --> domain
    entrypoints --> config
    entrypoints -->|"only way to adapters"| bootstrap
    bootstrap --> config
    bootstrap --> domain
    bootstrap --> infrastructure
    application --> domain
    infrastructure --> domain
```

Legend: `domain` imports nothing from the project (standard library only), and
`config` does not import `domain`. `application` and `infrastructure` never
import each other.

### Two sides

The driving side is whoever starts an action; the driven side is what Crisol
calls out to. `application` talks to ports (interfaces in `domain`), and the
adapters in `infrastructure` implement those ports. Solid boxes exist today;
dashed boxes arrive in the phase shown. Every port also has a fake in
`infrastructure/fakes`, which `bootstrap` picks when the setting says "fake".

```mermaid
flowchart LR
    subgraph driving["Driving side"]
        chatcli["crisol chat"]
        doctorcli["crisol doctor"]
        benchcli["crisol bench"]
        http["HTTP server for Open WebUI (deferred, ADR-0022)"]
    end

    application["application: ChatSession, doctor checks, bench runner"]
    ports["domain ports: LLMProvider, ModelRegistry, ModelRuntime, HardwareDetector, ModelConfigSource"]

    subgraph adapters["infrastructure adapters"]
        provider["OpenAICompatProvider"]
        runtime["LlamaSwapRuntime"]
        smi["NvidiaSmiDetector"]
        reader["LlamaSwapConfigReader"]
        fakes["fakes: FakeLLMProvider, InMemoryRegistry, FakeRuntime, FakeHardware, FakeModelConfigSource"]
        sqlite["SQLite run store (Phase 2, deferred)"]
    end

    subgraph driven["Driven side"]
        swap["llama-swap (HTTP)"]
        nvidia["nvidia-smi (subprocess)"]
        yaml["llama-swap.yaml (file)"]
        db[("SQLite file (Phase 2, deferred)")]
    end

    chatcli --> application
    doctorcli --> application
    benchcli --> application
    http -.-> application
    application --> ports
    provider --> ports
    runtime --> ports
    smi --> ports
    reader --> ports
    fakes --> ports
    sqlite -.-> ports
    provider --> swap
    runtime --> swap
    smi --> nvidia
    reader --> yaml
    sqlite -.-> db
```

Legend: solid arrow = exists today, dashed = planned. An arrow into `ports`
means "implements". The `llama-swap.yaml` file is read by llama-swap and also
by `LlamaSwapConfigReader` (the `ModelConfigSource` adapter), so `crisol
doctor` can check each model's ttl. `bootstrap` builds `NvidiaSmiDetector`
when the `hardware` setting is "nvidia-smi" (default "fake"), and
`LlamaSwapConfigReader` when `runtime` is "llamaswap". It builds
`YamlModelRegistry`, which reads `config/models.yaml`, when `registry` is
"yaml" (default "fake").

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
    Boot-->>Chat: Container (provider, registry, runtime, hardware, model_config)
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
