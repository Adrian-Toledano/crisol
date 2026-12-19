# Architecture (Phase 4)

This describes what exists today (Phase 4: v0.3.x is released and v0.4.0 is in progress). The target design is in `docs/plan.md`;
the rules are ADR-0002. Parts that arrive in later phases are marked.

## Layers

```mermaid
flowchart LR
    entrypoints["entrypoints (CLI)"]
    bootstrap["bootstrap.py"]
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
  doctor checks and the bench runner.
- `infrastructure`: adapters that implement ports (`openai_compat`, `llamaswap`, `hardware`) and the fakes.
- `entrypoints`: the CLI. Reaches adapters only through `bootstrap`.
- `config`: reads the user's settings (`Settings`, `load_settings`).
- `bootstrap.py`: the one module that instantiates adapters.

`import-linter` enforces this in CI (`make check`). A forbidden import fails
the build; it is not left to discipline.

## What exists today

| Piece | Where |
|---|---|
| Chat entities (`Message`, `ChatRequest`, `ChatResult`, ...) | `src/crisol/domain/chat.py` |
| `ModelSpec`, `ModelRole` | `src/crisol/domain/models.py` |
| `HardwareProfile` and GPU entities | `src/crisol/domain/hardware.py` |
| Ports `LLMProvider`, `ModelRegistry`, `ModelRuntime`, `HardwareDetector`, `ModelConfigSource` | `src/crisol/domain/ports.py` |
| Errors | `src/crisol/domain/errors.py` |
| `ChatSession` | `src/crisol/application/chat_session.py` |
| Doctor checks (`ServerReachableCheck`, `DefaultModelCheck`, `TtlPolicyCheck`, `MultipleRunningCheck`, `OrphanedGpuProcessCheck`, `OpenWebUiReachableCheck`, `ImagePinnedCheck`) | `src/crisol/application/doctor/` |
| `OpenAICompatProvider` | `src/crisol/infrastructure/openai_compat/` |
| `LlamaSwapRuntime`, `LlamaSwapConfigReader` | `src/crisol/infrastructure/llamaswap/` |
| `YamlModelRegistry` (`config/models.yaml`) | `src/crisol/infrastructure/registry/` |
| `NvidiaSmiDetector` | `src/crisol/infrastructure/hardware/` |
| Fakes for every port | `src/crisol/infrastructure/fakes/` |
| `Settings` | `src/crisol/config/settings.py` |
| `Container`, `build_container` | `src/crisol/bootstrap.py` |
| CLI root and `version` | `src/crisol/entrypoints/cli/main.py` |
| `crisol chat` | `src/crisol/entrypoints/cli/chat.py` |
| `crisol doctor` | `src/crisol/entrypoints/cli/doctor.py` |
| `crisol bench` | `src/crisol/entrypoints/cli/bench.py` |
| `crisol ui start\|stop\|open` | `src/crisol/entrypoints/cli/ui.py` |
| `UiController` (Compose driven by injected functions, no port) | `src/crisol/application/ui.py` |
| `run_command`, `port_in_use` | `src/crisol/infrastructure/compose/commands.py` |
| Bench runner (prompts, CSV rows, launch-command fingerprint) | `src/crisol/application/bench/` |
| Reasoning text and the `think` switch: `ChatChunk.reasoning`, `ChatResult.reasoning`, `GenerationOptions.think`, sent as `chat_template_kwargs.enable_thinking` ([ADR-0021](adr/0021-reasoning-text-and-thinking-switch.md)) | `src/crisol/domain/chat.py`, `src/crisol/infrastructure/openai_compat/` |

Not built yet: the reflection loop, the SQLite run store, the
HTTP server. See the phases in the plan.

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
3. Add one branch for it in `build_container` (`src/crisol/bootstrap.py`) and
   its name to the `provider` values in `Settings`.
4. Tests that need a server, a GPU or Docker are marked `slow`.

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

### Later phases
A new loop stage, a new stop policy, a new doctor check and a new MCP tool get
their recipes when their extension points exist (Phases 1, 2 and 5b).
