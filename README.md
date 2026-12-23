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

## Features

### Connect your editor

![crisol connect](docs/img/connect.gif)

*`crisol connect` reads the models in `config/models.yaml` and prints or
writes the VS Code settings for Copilot Chat or Continue, merging into your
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
bars and counts in the animation are an example.
See [docs/runtime.md](docs/runtime.md#quality-eval-with-crisol-bench-eval).*

### Chat in the terminal

![crisol chat](docs/img/chat.gif)

*`crisol chat` streams a reply from any OpenAI-compatible server;
`--think/--no-think` switches the thinking. Uses: the streaming chat API of llama-swap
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
It is built so any tool that speaks the OpenAI API can use the same endpoint.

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
- The tests run in seconds. More than 6,000 of them run in about half a minute,
  because they use the fakes: no GPU, no network, no Docker. Contract tests run
  the same checks on the real adapter and on its fake, so a fake that drifts
  from the real one fails a test.
- Swapping an engine means writing one adapter and changing bootstrap. The use
  cases stay as they are.

**How this helps change.** Each kind of change has a home, and the rules keep
it from spreading:

- A new command or a new output touches entrypoints and the use case behind it.
- A new engine or a new place to download models touches one adapter and
  bootstrap. Models come from a plain HTTP download, from the Hugging Face
  hub or from ModelScope: one contract, three adapters, chosen by a setting.
- A new rule touches the use case and its tests. It needs no GPU to test.
- A change to a contract is easy to follow. The licence notice before a model
  pull added one method to the model-store contract. The fake and the two real
  adapters had to answer it, and one contract test checked all three, so none
  was forgotten.
- A refactor is safe because the fast tests catch a slip. A recent
  cleanup fixed 13 review findings and ran 5,656 tests in about 34 seconds.

Projects like this usually rot through coupling: logic that imports an HTTP
client, a command that talks to Docker directly. Discipline alone does not hold
over months, so seven import-linter contracts fail the build when a forbidden
import appears. The cost is some indirection compared with a plain script,
accepted on purpose. See [architecture](docs/architecture.md) and
[why enforced](docs/adr/0002-clean-architecture-enforced.md).

### Tests and process

- More than 6,000 fast tests, plus some marked slow that need a GPU or Docker;
  `make check` runs them with ruff, `mypy --strict` and the layer rules.
- Test quality is checked with
  [mutation testing](https://en.wikipedia.org/wiki/Mutation_testing), not only
  coverage. Coverage shows which lines the tests run. It does not show whether
  they would catch a bug. Mutation testing breaks the code on purpose, one small change at a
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

Legend: `<x>` is required, `[x]` is optional, `a|b` means pick one.
Type `crisol` first, then the form. A repeatable option (`-m`, `--suite`) can appear more than once.

**Chat**

| Command | Use it to | Example |
|---|---|---|
| `crisol chat [prompt] [-m <model>] [--think\|--no-think]` | Ask once with a prompt, or talk with no prompt. `-m auto` picks a model each turn ([runtime.md](docs/runtime.md)). | `crisol chat "Hello" --no-think` |

**Check**

| Command | Use it to | Example |
|---|---|---|
| `crisol doctor [--deep] [--json]` | Check the setup. Exit code 1 means a FAIL. `--deep` loads a model ([table](docs/runtime.md#how-doctor-relates)). | `crisol doctor --deep` |

**Measure**

Speed first, then answer quality ([runtime.md](docs/runtime.md)).

| Command | Use it to | Example |
|---|---|---|
| `crisol bench [-m <model>] [--presets] [--repeat <n>]` | Time the fixed prompts. Results go to `bench.csv`. | `crisol bench -m qwen3-8b-q4_k_m` |
| `crisol bench report [-m <model>] [--all] [--wide]` | Show `bench.csv` as a table. | `crisol bench report --all` |
| `crisol bench eval [-m <model>] [--suite ifeval\|gsm8k\|bfcl] [--quick]` | Score models on IFEval, GSM8K and BFCL (public question sets). `--quick` runs a small sample. | `crisol bench eval --quick` |
| `crisol bench eval report [-m <model>] [--suite <name>]` | Show the scores with their ranges. | `crisol bench eval report` |
| `crisol bench eval compare <a> <b>` | Compare two models item by item. | `crisol bench eval compare qwen3-8b-q4_k_m qwen3-8b-q4_k_m:long` |
| `crisol bench eval runs` | List the runs in the eval results, with their ids. | `crisol bench eval runs` |
| `crisol bench eval remove-run <run_id> [--yes]` | Remove one run's rows from the eval results, after asking. | `crisol bench eval remove-run 2026-12-21T22:50:14.961953+00:00` |
| `crisol perf run [--group cli\|stack\|memory] [--yes]` | Time Crisol itself ([details](docs/runtime.md#measuring-performance)). | `crisol perf run --group cli` |
| `crisol perf report [--group <name>] [--sha <commit>]` | Show the stored times. | `crisol perf report` |
| `crisol perf compare <before> <after>` | Compare two commits. | `crisol perf compare abc1234 def5678` |
| `crisol perf profile [command]...` | Show the slowest functions of a command. | `crisol perf profile doctor` |

**Tune**

A tune experiment tries server settings in a planned order. Run the steps in this order. Every step takes the experiment file ([runtime.md](docs/runtime.md)).

| Command | Use it to | Example |
|---|---|---|
| `crisol tune plan <file>` | Show the plan. Runs nothing. | `crisol tune plan config/tune/ctx-kv-batch.yaml` |
| `crisol tune noise <file> [--yes]` | Repeat the baseline to see how much it varies. | `crisol tune noise config/tune/ctx-kv-batch.yaml` |
| `crisol tune run <file> [--block <n>] [--max-minutes <m>] [--yes]` | Run one block. It resumes where it stopped. | `crisol tune run config/tune/ctx-kv-batch.yaml --block 1` |
| `crisol tune report <file>` | Show the effects of each setting. | `crisol tune report config/tune/ctx-kv-batch.yaml` |
| `crisol tune choose <file>` | Show the best point. Writes nothing. | `crisol tune choose config/tune/ctx-kv-batch.yaml` |
| `crisol tune confirm <file> [--yes]` | Run the best point and the baseline, then check quality. | `crisol tune confirm config/tune/ctx-kv-batch.yaml` |
| `crisol tune apply <file> [--yes]` | Save the result as a preset. It never overwrites. | `crisol tune apply config/tune/ctx-kv-batch.yaml` |

**Models**

The list lives in `config/models.yaml` ([runtime.md](docs/runtime.md)). A preset is a named set of settings, written `<base>:<preset>`.

| Command | Use it to | Example |
|---|---|---|
| `crisol model list` | List models and presets, and whether each file is on disk. | `crisol model list` |
| `crisol model show <model>` | Show one model's settings and bench numbers. | `crisol model show qwen3-8b-q4_k_m:long` |
| `crisol model add <model> [--alias <a>] [--file <f>] [--repo <r>] [--ctx-size <n>] [--flag <f>] [--role chat\|code\|critic] [--ttl <s>]` | Register a new model or preset. | `crisol model add qwen3-8b-q4_k_m:long --ctx-size 32768` |
| `crisol model set <model> [same options as add]` | Change an existing model or preset. | `crisol model set qwen3-8b-q4_k_m --ttl 600` |
| `crisol model pull <model> [--provider huggingface\|modelscope] [--dry-run] [--vram <size>] [--force] [--yes]` | Check that the model fits, show its licence, then download it. `--provider` picks the source. | `crisol model pull qwen3-8b-q4_k_m --dry-run` |
| `crisol model pin <model> [--provider <p>] [--force]` | Pin the sha256 that a provider declares, so later downloads are checked against it. | `crisol model pin qwen3-8b-q4_k_m` |
| `crisol model remove <model> [--file\|--presets\|--all]` | Remove a file, the presets or the entry. A base id needs one flag. A preset takes none. | `crisol model remove qwen3-8b-q4_k_m:long` |
| `crisol model apply [-y]` | Write `llama-swap.yaml` from `models.yaml`. It asks before it unloads a running model. | `crisol model apply` |
| `crisol model route [text] [--eval] [--show] [--tools] [--loaded <alias>]` | Dry run of the routing rules. Show which model a text, or each bundled eval question, would get. Sends nothing. | `crisol model route "write a function"` |

**Editors**

All three print by default. Add `--write` to save instead, where the command has it ([docs/editor.md](docs/editor.md)). Each takes `[-m <model>] [--presets]`.

| Command | Use it to | Example |
|---|---|---|
| `crisol connect continue [--write] [--path <file>] [--yes]` | Set up the Continue extension in VS Code. | `crisol connect continue --write` |
| `crisol connect copilot [--write] [--editor code\|insiders\|vscodium] [--path <file>] [--yes]` | Set up Copilot Chat in VS Code. | `crisol connect copilot --write --editor code` |
| `crisol connect env` | Print `export` lines for any OpenAI-compatible client. | `crisol connect env -m qwen3-8b-q4_k_m` |

**Runtime**

| Command | Use it to | Example |
|---|---|---|
| `crisol ui [start\|stop\|open]` | Start Open WebUI (a browser chat) and open it. With no word it does both. | `crisol ui stop` |
| `crisol runtime status` | Show the loaded models and the GPU memory. | `crisol ui [start\|stop\|open]` | Start Open WebUI (a browser chat) and open it. With no word it does both. | `crisol ui stop` |
| `crisol runtime status` |
| `crisol runtime unload <model>\|--all` | Unload one model or all of them. | `crisol runtime unload --all` |
| `crisol runtime recover [--yes]` | Free a GPU that stays held. Use it when `crisol doctor` warns and no model runs. It unloads every model and restarts the llama-swap container. Open WebUI is not touched. It asks first. | `crisol runtime recover` |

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
