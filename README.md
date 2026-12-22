<p align="center">
  <img src="docs/img/banner.gif" alt="crisol: a local AI platform" width="1000">
</p>

Crisol runs language models on your own computer, on top of llama.cpp and
llama-swap. You chat with them in the terminal, in Open WebUI or in VS Code.

Crisol measures: speed, GPU memory and answer quality. With those measurements
you can test the performance of the model. Running small experiments, it tunes
the model presets.

Pick the right model for your machine. Compare models before you trust one.
Point any OpenAI-compatible tool at one local endpoint.

<!-- Keep the six animations under Features in this order: connect, ui, tune,
bench, chat, doctor. The owner did not see the tune and chat animations in the
rendered page (2026-12-22): check that both show on GitHub before merging. -->

## Features

Each animation shows one capability. The line under it says what the command
does and which tools it uses to do it.

### Connect your editor

![crisol connect](docs/img/connect.gif)

*`crisol connect` reads the models in `config/models.yaml` and prints or
writes the VS Code settings for Copilot Chat and Continue, merging into your
file with a backup. Uses: Python and the VS Code settings files. The code and
the chat in the animation are an example. See [docs/editor.md](docs/editor.md).*

### Chat in the browser

![crisol ui](docs/img/ui.gif)

*`crisol ui` starts Open WebUI with Docker Compose, pointed at llama-swap,
waits until it answers and opens the browser. Every model has a ttl, so
llama-swap unloads it when idle and the GPU is free again. Uses: Docker
Compose, Open WebUI and llama-swap
([docs/install.md](docs/install.md#gpu-idle-policy)).*

### Tune the server

![crisol tune](docs/img/tune.gif)

*`crisol tune` runs a small designed experiment on the server flags (context
size, KV cache type, batch sizes): plan, noise check, run, report, choose,
confirm, apply. Each run applies one setting through llama-swap, times the
same prompts and reads VRAM, power and heat from `nvidia-smi`. Uses:
llama-swap, llama-server and `nvidia-smi`. See
[docs/runtime.md](docs/runtime.md#tuning-server-settings-with-crisol-tune).*

### Measure speed and quality

![crisol bench and crisol bench eval](docs/img/bench.gif)

*`crisol bench` measures speed, load time and VRAM per model, preset and flag
set, with repeats and a median. `crisol bench eval` scores models on the public
question sets IFEval, GSM8K and BFCL and prints pass counts with a 95 percent
range. Both send requests to the OpenAI-compatible endpoint of llama-swap. The
bars and counts in the animation are an example. `--quick` runs a fixed sample
in about a third of the time, with a wider range and thinking off by default:
do not read it against a thinking-on table, and it cannot rank close models.
See [docs/runtime.md](docs/runtime.md#quality-eval-with-crisol-bench-eval).*

### Chat in the terminal

![crisol chat](docs/img/chat.gif)

*`crisol chat` streams a reply from any OpenAI-compatible server;
`--think/--no-think` switches the thinking, and `--model auto` picks the model
for each turn by rules you write. Uses: the streaming chat API of llama-swap
(or any compatible server). Steps: [docs/install.md](docs/install.md#quickstart).*

### Check the setup

![crisol doctor](docs/img/doctor.gif)

*`crisol doctor` checks the server, the GPU idle policy, Open WebUI, the pinned
image tags and the editor entries, and every WARN or FAIL comes with a fix.
Uses: the llama-swap API, `nvidia-smi`, Docker Compose files and the Open WebUI
health check. See [docs/runtime.md](docs/runtime.md#how-doctor-relates).*

## Why use Crisol?

Running a language model on your own GPU raises questions a chat window does not
answer: which model and settings fit this machine, how fast and how good they
are, and how to keep one from holding the GPU forever. Crisol answers them with
commands you can repeat: it measures speed, load time and VRAM, scores answer
quality on public question sets, tunes the server flags with designed
experiments, and connects Open WebUI and VS Code to the local models.
It is built so any tool that speaks the OpenAI API can use the same endpoint
([contract](docs/endpoint-contract.md); not yet tested live).

**Built with** Python 3.12 and uv, llama.cpp, llama-swap, Open WebUI and Docker
(typer, pydantic, httpx and pytest inside). Licenses of everything it runs:
[docs/licenses.md](docs/licenses.md).

## Engineering

### Architecture

```mermaid
flowchart LR
    entrypoints["entrypoints (CLI)"]
    bootstrap["bootstrap (package)"]
    application["application"]
    infrastructure["infrastructure"]
    domain["domain"]

    entrypoints --> application
    entrypoints --> bootstrap
    bootstrap --> infrastructure
    application --> domain
    infrastructure --> domain
```

The arrows show who may import whom. Each part has one job:

- **entrypoints:** the command line (`crisol chat`, `crisol doctor` and the
  rest). It reads what you type, calls a use case and prints the result. It
  holds the commands, the help texts and the output formatting.
- **bootstrap:** the tools to do the work. It reads your settings, picks the
  real or the fake adapter and configures it (for example the server URL and the paths). It holds one module per command
  group, and it is the only place that creates adapters.
- **application:** what to do. It holds the use cases: the chat session,
  the doctor checks, the bench and eval runners, the model pull and apply, the
  tuning and the model router. It reaches the outside only through ports.
- **infrastructure:** the tools themselves, the code that talks to the
  outside. It holds the adapters: the HTTP client for the OpenAI-compatible API, llama-swap, Docker
  Compose, `nvidia-smi`, the model downloads, the YAML files and the fakes
  used in tests.
- **domain:** the vocabulary and the contracts. It holds plain data types
  (messages, model specs, hardware profile, eval results) and the ports, which
  are the contracts. It uses only the standard library.

A **contract** (a port) is a short list of the methods the application may call,
plus the rules every implementation must follow. For example, `LLMProvider`
says: send a conversation, get the next reply; the thinking text never appears
in the reply; an unknown model raises `ModelNotFound`; an unreachable server
raises `ProviderUnavailable`. The real HTTP client and the fake both meet it,
so the use cases do not care which one they get. The contract tests in
`tests/contracts/` run the same checks on every implementation.

**How they relate.** A command goes down the stack. The entrypoint asks
bootstrap for the tools and hands them to a use case in application. The use
case calls a port defined in domain, and an adapter in infrastructure answers
it. Entrypoints never import infrastructure. Application and infrastructure
never import each other. Both import only domain.

**Why bootstrap picks the adapter.** Infrastructure holds real adapters and
fake ones. The use cases cannot tell them apart, so the choice has to live in
one place. Three things depend on it:

- Crisol runs without a GPU. With the default settings the provider is the
  fake one, so `crisol chat` answers with canned text on any machine.
- The tests run in seconds. More than 5,000 of them run in about half a minute,
  because they use the fakes: no GPU, no network, no Docker. Contract tests run
  the same checks on the real adapter and on its fake, so a fake that drifts
  from the real one fails a test.
- Swapping an engine means writing one adapter and changing bootstrap. The use
  cases stay as they are.

**How this helps change.** Each kind of change has a home, and the rules keep
it from spreading:

- A new command or a new output touches entrypoints and the use case behind it.
- A new engine or a new place to download models touches one adapter and
  bootstrap. Models come from a plain HTTP download or from the Hugging Face
  hub: one contract, two adapters, chosen by a setting.
- A new rule touches the use case and its tests. It needs no GPU to test.
- A contract change shows where it reaches. The licence notice before a model
  pull added one method to the model-store contract. The fake and the two real
  adapters all had to implement it, and one contract test checked all three.
- A refactor is safe because the fast tests catch a slip. The first Phase 15
  batch changed 11 things in the code and ran 5,656 tests in about 34 seconds.

Projects like this usually rot through coupling: logic that imports an HTTP
client, a command that talks to Docker directly. Discipline alone does not hold
over months, so seven import-linter contracts fail the build when a forbidden
import appears. The cost is some indirection compared with a plain script,
accepted on purpose. See [architecture](docs/architecture.md) and
[why enforced](docs/adr/0002-clean-architecture-enforced.md).

### Tests and process

- More than 5,000 fast tests, plus some marked slow that need a GPU or Docker;
  `make check` runs them with ruff, `mypy --strict` and the layer rules.
- Test quality is checked with
  [mutation testing](https://en.wikipedia.org/wiki/Mutation_testing), not only
  coverage. Coverage says which lines ran, not whether a test would notice a
  bug there. Mutation testing breaks the code on purpose, one small change at a
  time, and a test suite that still passes has missed that bug.
- Significant decisions are ADRs in `docs/adr/`; every change goes through a pull
  request and CI.

## Requirements

- A PC with Linux
- Python 3.12
- [uv](https://docs.astral.sh/uv/)
- For the real server (not needed for the fake provider):
  - An NVIDIA GPU and its driver
  - Docker with the compose plugin
  - The NVIDIA container toolkit
  - The GGUF model files (the quickstart downloads the 1.8 GB default model)
  - Disk space for the model and the Docker images (several GB)
- Optional: no GPU, the opt-in CPU backend (see the Quickstart)

The detail is in [docs/install.md](docs/install.md#requirements).

## Quickstart

Four lines: install [uv](https://docs.astral.sh/uv/) (skip it if you have
it), clone, install (or update), run. The scripts never use sudo and never
overwrite your files; add `--dry-run` to either to see what it would
do. The full steps (Docker and GPU setup, the download, timings, the 8B model,
adding models, the chat UI and a no-GPU try) are in
[docs/install.md](docs/install.md).

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # only if uv is missing
git clone https://github.com/Adrian-Toledano/crisol.git && cd crisol
./install.sh      # git pull, uv sync, settings, ~/models, deploy/runtime/.env
./quickstart.sh   # server up, doctor, first chat (asks once before the 1.8 GB model download and the several-GB image pulls)
```

Without an NVIDIA GPU and Docker, `install.sh` keeps the fake provider and
`quickstart.sh` says so and chats with canned text. For Docker and GPU support
run `make docker-setup ARGS=--yes` yourself.

No GPU: `uv run crisol chat "hello" --provider fake` answers with canned text
([try it](docs/install.md#no-gpu-try-it-anyway)). The default stays the fake
provider. A light model on the CPU is an opt-in: `backend: cpu`,
`deploy/runtime/compose.cpu.yaml` and Qwen3.5-0.8B, about 41 tokens per second
on an i7-8700 (quick samples, wide ranges; short simple answers only). See
[docs/install.md](docs/install.md#cpu-backend-opt-in). Then
[GPU idle policy](docs/install.md#gpu-idle-policy) explains the model ttl.

## Usage

| Command | What it does |
|---|---|
| `crisol chat [PROMPT]` | Streams a reply; without a prompt it starts a conversation. `--think/--no-think` is the thinking switch; `--model auto` routes each turn ([runtime.md](docs/runtime.md)). |
| `crisol doctor [--deep]` | Checks the setup; exit 1 on a FAIL. `--deep` loads a model ([table](docs/runtime.md#how-doctor-relates)). |
| `crisol bench` / `bench report` | Times the fixed prompts and appends to `bench.csv`; shows the CSV ([runtime.md](docs/runtime.md)). |
| `crisol bench eval` / `eval report` / `eval compare` | Scores models on IFEval, GSM8K and BFCL, shows and compares the results ([runtime.md](docs/runtime.md)). |
| `crisol perf run\|report\|compare\|profile` | Times the CLI, stack and memory probes ([runtime.md](docs/runtime.md#measuring-performance)). |
| `crisol tune plan\|noise\|run\|report\|choose\|confirm\|apply` | Finds server settings with a designed experiment ([runtime.md](docs/runtime.md)). |
| `crisol ui` / `ui start\|stop\|open` | Starts or stops Open WebUI on llama-swap and opens the browser. |
| `crisol model list\|show\|add\|set\|pull\|remove\|apply` | Manages the models in `config/models.yaml` and generates `llama-swap.yaml` ([runtime.md](docs/runtime.md)). |
| `crisol model route "<text>"` / `--eval` | Dry run of the routing rules: which model a text, or each bundled eval question, would go to. Sends nothing ([runtime.md](docs/runtime.md)). |
| `crisol connect continue\|copilot [--write]` | Prints or writes the VS Code settings for the local models ([docs/editor.md](docs/editor.md)). |
| `crisol connect env [--model ID] [--presets]` | Prints `export` lines (base URL, key placeholder, default model) and the model ids, for any OpenAI-compatible client ([docs/editor.md](docs/editor.md)). |
| `crisol runtime status` / `unload <id>\|--all` | Shows the loaded models and the GPU memory; unloads models. |
| `crisol runtime recover [--yes]` | Frees a GPU that stays held: unloads every model, then recreates the llama-swap container. Asks first. |

Every command has `--help` with its options.

Tab completion and what is not built: [docs/scope.md](docs/scope.md).

## Troubleshooting

Run `crisol doctor`. Every WARN or FAIL, what it means and its fix are in one table:
[docs/runtime.md, "How `doctor` relates"](docs/runtime.md#how-doctor-relates).
A check reported as "skipped: server not reachable" or "no GPU detected": fix the
server first, and set `hardware: nvidia-smi` and check the driver.

## Extending

To add a provider, a registry, a CLI command or a port, follow the recipes
in [docs/architecture.md](docs/architecture.md#how-to-add-a-new-x).

## Development

```bash
uv run pytest            # unit and contract tests
uv run pytest -m slow    # needs a GPU, llama-swap or Docker
make check               # ruff, mypy --strict, import-linter, tests
```

Commits follow Conventional Commits, one behavior per commit; the workflow
is in [ADR-0018](docs/adr/0018-development-workflow.md). CI runs
`make check`.

## License

Crisol is licensed under the Apache License 2.0 ([LICENSE](LICENSE)). The
evaluation data and checks copied from other projects keep their own licenses;
they are listed in [NOTICE](NOTICE). What Crisol runs or depends on, and
what was checked, is in [docs/licenses.md](docs/licenses.md).
