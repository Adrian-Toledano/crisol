# Architecture

This describes what exists today, at v1.0.6 (each release is in
`CHANGELOG.md`). The target design is in `docs/plan.md`; the rules are
ADR-0002.

## Layers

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

Only the arrows that carry the rule are drawn: `entrypoints` and
`bootstrap` also import `domain` and `config`, and `application` and
`infrastructure` never import each other.

- `domain`: standard library only. Frozen, slotted dataclasses and `Protocol`
  ports.
- `application`: use cases. Depends only on `domain`: `ChatSession`, the
  doctor checks, the bench runner, the eval suites and runner, the `model` use cases (list, show, pull,
  edit, remove, apply), the llama-swap config generator, runtime control
  and `UiController`.
- `infrastructure`: adapters that implement ports (`openai_compat`,
  `llamaswap`, `hardware`, `registry`, `modelstore`), helpers that are not
  ports (`compose`, `files`, `gguf`, `whole_number`, `exec_result`) and the
  fakes.
- `entrypoints`: the CLI. Reaches adapters only through `bootstrap`.
- `config`: reads the user's settings (`Settings`, `load_settings`).
- `bootstrap/`: the one package that instantiates adapters, one module per command group (ADR-0037).

`import-linter` enforces this in CI (`make check`). A forbidden import fails
the build; it is not left to discipline.

## What exists today

| Piece | Where |
|---|---|
| Chat entities (`Message`, `ChatRequest`, `ChatResult`, ...) | `src/crisol/domain/chat.py` |
| `ModelSpec`, `Preset`, `SharedSettings`, `ModelRole`, `RunningModel` | `src/crisol/domain/models.py` |
| `ModelId` (`<family>-<size>-<quant>[:<preset>]`) | `src/crisol/domain/model_ids.py` |
| `ModelSource`, `RemoteFile`, `ModelFile`, `Progress` | `src/crisol/domain/model_files.py` |
| `GgufHeader` | `src/crisol/domain/gguf.py` |
| `HardwareProfile` and GPU entities | `src/crisol/domain/hardware.py` |
| Ports `LLMProvider`, `ModelRegistry`, `ModelRuntime`, `HardwareDetector`, `ModelConfigSource`, `ModelStore` | `src/crisol/domain/ports.py` |
| Errors | `src/crisol/domain/errors.py` |
| `ChatSession` | `src/crisol/application/chat_session.py` |
| Doctor checks (`ServerReachableCheck`, `DefaultModelCheck`, `TtlPolicyCheck`, `MultipleRunningCheck`, `OrphanedGpuProcessCheck`, `OpenWebUiReachableCheck`, `ImagePinnedCheck`, `ModelFilesCheck`, `ModelsFolderCheck`) | `src/crisol/application/doctor/` |
| `OpenAICompatProvider` | `src/crisol/infrastructure/openai_compat/` |
| `LlamaSwapRuntime`, `LlamaSwapConfigReader` | `src/crisol/infrastructure/llamaswap/` |
| `YamlModelRegistry` (`config/models.yaml`) and the text writer that keeps untouched lines (`splice_entry`, `delete_entry`) | `src/crisol/infrastructure/registry/` |
| `HttpModelStore`, `HubModelStore` (the `ModelStore` adapters) | `src/crisol/infrastructure/modelstore/` |
| GGUF header reader (`read_gguf_header`, `parse_gguf_head`) | `src/crisol/infrastructure/gguf/reader.py` |
| `write_validated`: validates a candidate config in the container, then replaces the file | `src/crisol/infrastructure/llamaswap/validate.py` |
| `write_if_changed` (atomic write by rename) | `src/crisol/infrastructure/files/atomic_write.py` |
| `NvidiaSmiDetector` | `src/crisol/infrastructure/hardware/` |
| Fakes for every port | `src/crisol/infrastructure/fakes/` |
| `Settings` | `src/crisol/config/settings.py` |
| The one shared YAML reader and dumper, which every layer may use | `src/crisol/yaml_file.py` |
| `Container`, `build_container` | `src/crisol/bootstrap/container.py` |
| CLI root and `version` | `src/crisol/entrypoints/cli/main.py` |
| `crisol chat` | `src/crisol/entrypoints/cli/chat.py` |
| `crisol doctor` | `src/crisol/entrypoints/cli/doctor.py` |
| `crisol bench` (`--model` repeatable, `--presets`, `--repeat`, `--think/--no-think`) | `src/crisol/entrypoints/cli/bench.py` |
| `crisol bench report` (read-only table beside the base model, noisy `*` marker) | `src/crisol/entrypoints/cli/bench_report.py` |
| `crisol bench eval` (`--model`, `--presets`, `--suite`, `--limit`, `--think/--no-think`, `--csv`) | `src/crisol/entrypoints/cli/bench_eval.py`, `src/crisol/entrypoints/cli/eval_items.py`, `src/crisol/entrypoints/cli/eval_progress.py` |
| `crisol bench eval report` and `crisol bench eval compare` | `src/crisol/entrypoints/cli/bench_eval_report.py`, `src/crisol/entrypoints/cli/bench_eval_compare.py` |
| `crisol bench eval runs` and `crisol bench eval remove-run` | `src/crisol/entrypoints/cli/bench_eval_runs.py`, `src/crisol/application/evals/remove_run.py` |
| Model-id helpers shared by `bench` and `bench eval` (moved out of `bench.py`) | `src/crisol/entrypoints/cli/bench_models.py` |
| `crisol ui start\|stop\|open` (bare `crisol ui` = start, wait, open) | `src/crisol/entrypoints/cli/ui.py` |
| `crisol model list\|show\|pull\|add\|set\|remove\|apply` | `src/crisol/entrypoints/cli/model.py`, `src/crisol/entrypoints/cli/model_pull.py` (pull) |
| `crisol runtime status\|unload\|recover` | `src/crisol/entrypoints/cli/runtime.py` |
| `crisol connect continue\|copilot\|env` | `src/crisol/entrypoints/cli/connect.py`, `src/crisol/application/connect_env.py` |
| `crisol model route` (shows which model the routing rules would pick, sends nothing) | `src/crisol/entrypoints/cli/model_route.py` |
| `crisol perf run\|report\|compare\|profile` | `src/crisol/entrypoints/cli/perf*.py` |
| `crisol runtime recover` use case (unload every model, then recreate the llama-swap container) | `src/crisol/application/runtime_recover.py` |
| Router (Phase 12, [ADR-0038](adr/0038-model-router-on-the-client.md)): the pure choice of a model from the rules, the rule and policy entities, and the reader of the `routing` block of `config/models.yaml` | `src/crisol/application/model_router.py`, `src/crisol/domain/routing.py`, `src/crisol/infrastructure/registry/routing_reader.py` |
| CPU backend (Phase 13, [ADR-0039](adr/0039-cpu-backend-as-an-opt-in.md)): the launch-flag text work for `backend: cpu` | `src/crisol/application/cpu_flags.py` |
| `crisol bench eval --quick` (a fixed stratified sample), `--against` (compare with a reference model) and `--model auto` (the router picks the model item by item) | `src/crisol/entrypoints/cli/bench_eval.py`, `src/crisol/application/evals/sample.py`, `src/crisol/application/evals/auto.py` |
| Licence notice in `crisol model pull` (reads the licence tag of the model card through `ModelStore.licence`, asks before the download; [ADR-0041](adr/0041-read-the-licence-before-a-pull.md)) | `src/crisol/application/model_pull.py` |
| `UiController`, `UiReadiness` (Compose and the 30 s wait, driven by injected functions, no port) | `src/crisol/application/ui.py` |
| Model use cases: `plan_pull`, `run_edit`, `run_remove`, `run_apply`, list and show | `src/crisol/application/model_*.py` |
| `check_fit` (weights plus KV cache against the VRAM) | `src/crisol/application/fit_check.py` |
| `EditorIntegration` port, in `domain/ports.py` with the other ports (the CLI reaches the adapters through `bootstrap.build_editors`) | `src/crisol/domain/ports.py` |
| Editor adapters `ContinueIntegration`, `CopilotIntegration` (render, locate, merge, check; they know the file formats) and the shared editor types (`EditorEntry`, `MergeResult`, `VsCodeEdition`) | `src/crisol/infrastructure/editors/`, `src/crisol/domain/editors.py` |
| `generate_llama_swap_config` | `src/crisol/application/llama_swap_config.py` |
| `run_status`, `run_unload` | `src/crisol/application/runtime_control.py` |
| `run_command`, `port_in_use`, `http_status`, `read_env_file` | `src/crisol/infrastructure/compose/` |
| Bench runner (prompts, warmup and repeats with median and spread, VRAM baseline, launch-command fingerprint) | `src/crisol/application/bench/runner.py` |
| Bench CSV: the header is the schema version, additive migration of older files, `BenchCsvError` on an unknown header ([ADR-0032](adr/0032-bench-csv-schema-and-vram-method.md)) | `src/crisol/application/bench/results_csv.py` |
| Bench report rows (latest run per combination, change against the base, noisy flag) | `src/crisol/application/bench/report.py` |
| Eval entities (`EvalItem`, `EvalResult`, `RunMode`) | `src/crisol/domain/evals.py` |
| Eval suites: IFEval (items, checks), GSM8K, BFCL, each loading its copied set from `config/bench/` ([ADR-0033](adr/0033-default-model-chosen-from-data.md)) | `src/crisol/application/evals/ifeval.py`, `ifeval_checks.py`, `gsm8k.py`, `bfcl.py` |
| Eval runner (one request per item, truncated marker, `cache_prompt` off) | `src/crisol/application/evals/runner.py` |
| Eval CSV (own file, header is the schema, `run_id` column, one write per append) | `src/crisol/application/evals/results_csv.py` |
| Eval report rows and the paired comparison (Wilson range, exact sign test) | `src/crisol/application/evals/report.py`, `src/crisol/application/evals/compare.py` |
| Tool calls: `ChatRequest.tools` (one JSON text per tool), `ToolCall` on `ChatChunk` and `ChatResult`; the HTTP adapter builds the request in `_wire.py` and merges streamed tool-call pieces in `_stream.py` | `src/crisol/domain/chat.py`, `src/crisol/infrastructure/openai_compat/_wire.py`, `src/crisol/infrastructure/openai_compat/_stream.py` |
| Reasoning text and the `think` switch: `ChatChunk.reasoning`, `ChatResult.reasoning`, `GenerationOptions.think`, sent as `chat_template_kwargs.enable_thinking` ([ADR-0021](adr/0021-reasoning-text-and-thinking-switch.md)) | `src/crisol/domain/chat.py`, `src/crisol/infrastructure/openai_compat/` |
| `GpuSensor` port (`read() -> GpuReading | None`, since 0.7) and the tuning entities (`Experiment`, `Factor`, `RunSetting`, `GpuReading`, ...) | `src/crisol/domain/ports.py`, `src/crisol/domain/tuning.py` |
| `NvidiaSmiSensor` (the `GpuSensor` adapter; power from the "Power Samples" block when `power.draw` is `[N/A]`) and `FakeGpuSensor` | `src/crisol/infrastructure/hardware/nvidia_smi.py`, `src/crisol/infrastructure/fakes/gpu_sensor.py` |
| Tuning package: design, effects, fit and residuals, choose, confirm, apply gate, run store | `src/crisol/application/tuning/` |
| `crisol tune plan\|noise\|run\|report\|choose\|confirm\|apply` | `src/crisol/entrypoints/cli/tune*.py` |
| Example experiment | `config/tune/ctx-kv-batch.yaml` |
| Performance measurement: probes, catalog, `perf.csv`, compare and profiles (Phase 10, v0.8.0) | `src/crisol/application/perf/` |
| `crisol perf run\|report\|compare\|profile` | `src/crisol/entrypoints/cli/perf*.py` |
| The tooling timing script (check, mutate, CI timings) | `scripts/perf_tooling.py` |
| Design metrics per commit (appends to `design.csv`; `make design-metrics`) | `scripts/design_metrics.py` |

Not built: the reflection loop and the SQLite run store (dropped,
ADR-0034) and the HTTP server (deferred, ADR-0022). See the phases in the plan.

## Two sides, and one chat call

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
    cli["CLI commands<br/>chat, doctor, bench, connect, model, runtime, ui"]
    app["application<br/>ChatSession, doctor checks, bench runner,<br/>model use cases, runtime control, UiController"]
    ports["domain ports<br/>LLMProvider, ModelRegistry, ModelRuntime,<br/>HardwareDetector, ModelConfigSource, ModelStore,<br/>EditorIntegration, GpuSensor"]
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
[Phase 4 section below](#phase-4-how-models-are-managed).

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

## Phase 4: how models are managed

Two files describe the models, and only one is edited by hand:

- `config/models.yaml` is the source of truth. `crisol model add`, `set` and
  `remove` edit it and nothing else.
- `deploy/runtime/llama-swap.yaml` is generated from it by `crisol model
  apply`. It is what llama-swap reads. A hand edit is overwritten by the
  next `apply` (ADR-0024).

The pictures below split the Phase 4 code into small flows.

Edit flow (`model add`, `set`, `remove`): only `models.yaml` changes (and
`remove --file` or `--all` also deletes the GGUF through the `ModelStore`). The
text is spliced entry by entry, so the rest of the file is kept byte for
byte; a candidate config is generated only to check that the edit is valid.

```mermaid
flowchart LR
    cli["cli/model.py<br/>add, set, remove"]
    edit["application<br/>run_edit, run_remove"]
    writer["registry/yaml_writer.py<br/>splice_entry, delete_entry"]
    models["config/models.yaml"]

    cli --> edit --> writer --> models
```

Apply flow (`model apply`): generate, validate, replace. When a model is
running, `apply` asks first, because llama-swap reloads the file within
about 2 seconds and unloads that model.

```mermaid
flowchart LR
    models["config/models.yaml"]
    registry["YamlModelRegistry"]
    gen["application<br/>generate_llama_swap_config"]
    valid["llamaswap/validate.py<br/>write_validated"]
    live["deploy/runtime/<br/>llama-swap.yaml"]

    models --> registry --> gen --> valid --> live
```

`write_validated` writes a temporary file next to the live one, runs
`llama-swap -validate` on the text inside the running Compose container, and
only then renames the temporary file over the live one (`files/atomic_write.py`).
If llama-swap rejects the text, nothing changes. If there is no running
container to ask, it writes anyway and says "NOT validated".

Compose mounts the whole `deploy/runtime` folder read-only (`./:/app/cfg:ro`)
instead of the single file. A rename gives the file a new inode, which a
single-file mount never sees; with the folder mounted, llama-swap's
`-watch-config` sees the new file. Existing setups recreate the container
once with `crisol ui start`.

Download flow (`model pull`): read the header, check the fit, then download.
The application reaches the file through the `ModelStore` port and receives
the GGUF header parser as a plain function from `bootstrap`.

```mermaid
flowchart LR
    cli["cli/model_pull.py<br/>pull"]
    plan["application<br/>plan_pull, check_fit"]
    port["domain port<br/>ModelStore"]
    stores["HttpModelStore<br/>HubModelStore"]
    hf["Hugging Face"]

    cli --> plan --> port
    stores -.->|implements| port
    stores --> hf
```

`plan_pull` calls `inspect` (size and SHA-256) and `read_head` (the first
bytes, never the whole file), parses the header with `parse_gguf_head`, and
runs `check_fit` against the detected VRAM (or `--vram`). Only if the model
fits (or `--force` is given) does the command call `download`, which is
resumable and verifies the checksum before the file gets its final name.
`model_download: http` picks `HttpModelStore`; `hub` picks `HubModelStore`,
the only module that imports the optional `huggingface_hub` (ADR-0026). The
`model_provider` setting and `pull --provider` choose between Hugging Face and
`ModelScopeModelStore` (ADR-0043); the part-file, resume and verify helpers
they share are in `infrastructure/modelstore/part_files.py`.

Runtime control (`crisol runtime`): a thin read and unload of what
llama-swap has loaded.

```mermaid
flowchart LR
    cli["cli/runtime.py<br/>status, unload"]
    ctl["application<br/>run_status, run_unload"]
    ports["ModelRuntime<br/>HardwareDetector"]
    adapters["LlamaSwapRuntime<br/>NvidiaSmiDetector"]

    cli --> ctl --> ports
    adapters -.->|implements| ports
```

There is no `restart` command: llama-swap reloads its config by itself
(ADR-0028).

Presets (ADR-0027): `qwen3-8b-q4_k_m:long` is a variant of a base model with
its own flags, context and ttl. It shares the base's GGUF, so it needs no
second download, and `generate_llama_swap_config` writes it as its own
llama-swap model.

## Phase 7: how settings are tuned

`crisol tune` ([ADR-0035](adr/0035-tuning-by-designed-experiments.md)) is a
set of pure functions in `application/tuning/` driven by thin commands in
`entrypoints/cli/tune*.py`. The standard library does all the arithmetic
(designs, effects, least squares, a t table); there is no new dependency.

- **Layers.** The entities (`Experiment`, `Factor`, `RunSetting`,
  `GpuReading`) are frozen dataclasses in `domain/tuning.py`. The design,
  analysis, choice, confirmation and apply gate are in
  `application/tuning/`. `bootstrap.build_tune_tools` is the only place that
  builds the adapters and hands them over as one `TuneTools` bundle.
- **`GpuSensor` is a port** (Protocol in `domain/ports.py`, a fake and a
  contract test over the fake and the `nvidia-smi` adapter). The runner reads
  it every 0.25 s between stream chunks, in the same thread. It returns `None`
  instead of raising. Power uses the "Power Samples" block when `power.draw`
  is `[N/A]` (spike S2b).
- **The reload check is a function, not a port.** `reload_check.py` only
  compares what the server reports (the context it runs with and its command
  line) with the setting just applied; asking the server is an
  infrastructure function passed in. llama-swap reloads by polling, so a
  request sent right after a change can reach the old process (spike S1).
- **The scratch preset.** A run reaches the server through one reserved
  preset, `<model>:tune`, written with the existing `model_edit` code and
  removed with `model_remove`. A crash can leave it; `tune plan` reports it
  and the next start removes it.
- **Evidence.** Each experiment has a folder under `tune_dir`: `runs.csv`
  (one row per run), `samples.csv` (the sensor readings), `confirm.json`
  (which block holds the confirmation) and `applied.csv` (what `tune apply`
  wrote, with the numbers that backed it). `models.yaml` gets the preset
  only. `tune apply` cannot write without a passing confirmation, and never
  overwrites a preset.
- **Resume.** A block is resumable: the run store tells which runs of the
  block are done, and a finished run is not repeated.

## How to add a new X

Every recipe has the same end: `make check` passes, the CHANGELOG has a line,
and the items of `docs/dod.md` that apply are ticked.

### A new LLM provider (an adapter for an existing port)
1. Write `tests/contracts/` wiring first: add a factory for it to
   `tests/contracts/harness.py` (`PROVIDER_FACTORIES`). The existing
   `test_llm_provider.py` then runs on it with no new test code.
2. Implement the adapter under `src/crisol/infrastructure/<name>/`. It may
   import `domain` and third-party libraries, never `application`,
   `entrypoints` or `bootstrap`.
3. Add one branch for it in `build_container` (`src/crisol/bootstrap/container.py`) and
   its name to the `provider` values in `Settings`.
4. Tests that need a server, a GPU or Docker are marked `slow`.

### A new model store (a `ModelStore` adapter)
Same as a provider, using `tests/contracts/model_store_harness.py` and
`test_model_store.py`, one branch in `build_model_store` (`bootstrap/models.py`) and
a value for the `model_download` setting.

### A new model registry implementation
Same as a provider, using `tests/contracts/model_registry_harness.py`
(`REGISTRY_FACTORIES`) and `test_model_registry.py`.

### A new CLI command
1. Test it first with `typer.testing.CliRunner` in
   `tests/unit/entrypoints/cli/`.
2. Add a module under `src/crisol/entrypoints/cli/` and register it in
   `main.py`.
3. If it needs adapters, take them from the `Container` built by
   `bootstrap`. Never import `infrastructure` from an entrypoint.

### A new port
Only in the phase that first uses it (plan rule P4). Add the `Protocol` to
`src/crisol/domain/ports.py` with its invariants and a `Since:` version, a
harness and contract test in `tests/contracts/`, and a fake in
`src/crisol/infrastructure/fakes/`. Export it from `crisol.domain`.

### A new doctor check
A new doctor check follows the checks in `src/crisol/application/doctor/`:
a class with `run()`, added to the list built in
`src/crisol/entrypoints/cli/doctor.py`, and a row in the one table in
`docs/runtime.md`. The reflection loop (and its stages) is dropped
(ADR-0034).
