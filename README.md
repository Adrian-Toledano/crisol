<p align="center">
  <img src="docs/img/banner.gif" alt="crisol: a local AI platform" width="1000">
</p>

A local AI platform on llama.cpp and llama-swap: chat in the terminal or in
Open WebUI, with a GPU idle policy so no model holds the GPU forever.

## Features

### Editor

![crisol connect](docs/img/connect.gif)

`crisol connect` prints or writes the VS Code settings for the local models
(Copilot Chat and Continue). The code and the chat in the animation are an
example. See [docs/editor.md](docs/editor.md).

### Open WebUI

![crisol ui](docs/img/ui.gif)

`crisol ui` starts Open WebUI on llama-swap, waits until it answers and opens
the browser. Every model has a ttl, so none holds the GPU forever
([docs/install.md](docs/install.md#gpu-idle-policy)).

### Tune

![crisol tune](docs/img/tune.gif)

`crisol tune` runs designed experiments on the server flags: plan, run,
report, choose, confirm, apply. See
[docs/runtime.md](docs/runtime.md#tuning-server-settings-with-crisol-tune).

### Quality eval

![crisol bench eval](docs/img/bench-eval.gif)

`crisol bench eval` scores models on IFEval, GSM8K and BFCL and prints pass
counts with a 95 percent range. (`crisol bench` measures speed, load time and
VRAM.) See [docs/runtime.md](docs/runtime.md#quality-eval-with-crisol-bench-eval).

### Chat

![crisol chat](docs/img/chat.gif)

`crisol chat` streams a reply from any OpenAI-compatible server;
`--think/--no-think` switches the thinking. Steps: [docs/install.md](docs/install.md#quickstart).

### Doctor

![crisol doctor](docs/img/doctor.gif)

`crisol doctor` checks the server, the GPU idle policy, Open WebUI, the pinned
image tags and the editor entries; every WARN or FAIL comes with a fix. See
[docs/runtime.md](docs/runtime.md#how-doctor-relates).

Status: v0.9.4 (see [CHANGELOG.md](CHANGELOG.md)). Chat, `doctor`, `bench`,
a model registry, Open WebUI on llama-swap and VS Code integration work. The
reflection loop is dropped (ADR-0034) and `crisol server` is deferred
(ADR-0022). What was checked by hand and what is not verified yet:
[docs/status.md](docs/status.md).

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
  nvidia-container-toolkit, and the GGUF files; no GPU is needed for the fake
  provider. The detail is in [docs/install.md](docs/install.md#requirements).

## Quickstart

The minimal path to a first chat with the real server. The full steps (Docker
and GPU setup, the download, timings, the 8B model, adding models, the chat UI
and a no-GPU try) are in [docs/install.md](docs/install.md).

```bash
git clone <repo> && cd crisol && make setup
mkdir -p ~/.config/crisol
cp config/crisol.example.yaml ~/.config/crisol/config.yaml
# then set provider: openai_compat, runtime: llamaswap,
# hardware: nvidia-smi, registry: yaml in that file
mkdir -p ~/models   # download the first GGUF, set MODELS_DIR in deploy/runtime/.env
docker compose -f deploy/runtime/compose.yaml up -d
uv run crisol doctor
uv run crisol chat "hello"
```

No GPU: `uv run crisol chat "hello" --provider fake` answers with canned text
([try it](docs/install.md#no-gpu-try-it-anyway)). Then
[GPU idle policy](docs/install.md#gpu-idle-policy) explains the model ttl.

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
| `crisol connect env [--model ID] [--presets]` | Prints `export` lines (base URL, key placeholder, default model) and the model ids, for any OpenAI-compatible client ([docs/editor.md](docs/editor.md)). |
| `crisol runtime status` / `unload <id>\|--all` | Shows the loaded models and the GPU memory; unloads models. |

Every command has `--help` with its options.

Not built: `crisol server` (deferred, ADR-0022) and the reflection loop (dropped, ADR-0034).
Tab completion: `crisol --install-completion` installs it for your shell (restart the shell). Then
`crisol chat --model <TAB>` (also `bench`, `bench eval`, `model show|pull|set|remove`, `runtime unload` and
`connect continue|copilot --model`) completes aliases and runtime ids, and `<id>:<TAB>` the presets. In
bash, `:` splits words, so after the colon nothing completes unless you add
`COMP_WORDBREAKS=${COMP_WORDBREAKS//:}` to `~/.bashrc` before the completion script (Crisol does not edit
it).

## Troubleshooting

Run `crisol doctor`. Every WARN or FAIL, what it means and its fix are in one table:
[docs/runtime.md, "How `doctor` relates"](docs/runtime.md#how-doctor-relates).
A check reported as "skipped: server not reachable" or "no GPU detected": fix the
server first, and set `hardware: nvidia-smi` and check the driver.

## Extending

To add a provider, a registry, a CLI command or a port, follow the recipes
in [docs/architecture.md](docs/architecture.md#how-to-add-a-new-x).

## Roadmap and changelog

- Endpoint contract for other tools: [docs/endpoint-contract.md](docs/endpoint-contract.md).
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

## License

Crisol is licensed under the Apache License 2.0 ([LICENSE](LICENSE)). The
evaluation data and checks copied from other projects keep their own licenses;
they are listed in [NOTICE](NOTICE). What Crisol runs or depends on, and
what was checked, is in [docs/licenses.md](docs/licenses.md).
