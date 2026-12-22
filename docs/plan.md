# Crisol — Architecture & Delivery Plan (v2.2, approved)

> Status: **approved 2026-12-08 (v2.2)**. Hardware profile in §10, development workflow in §11.
> Progress: the status of each phase is in its section in §4 and in `CHANGELOG.md` and the git tags (current release v1.0.5). Phase 12 (the model router, `v0.10.0`), Phase 14 (faster evals, `v0.11.0`) and Phase 13 (the CPU backend, `v0.12.0`) are released; execution order 12, 14, 13, 15. The router eval of `auto` is measured (commit 269): the pass mark is met but thin, so routing stays an example. Phase 2 (the reflection loop) is dropped (ADR-0034); the server (commits 42-46) stays deferred (ADR-0022). Released phases 4, 5, 6, 7 and 10 are archived under `docs/research/plan-phase-N.md`.
> Name: **Crisol** (crucible: material refined through repeated heat, like the generate→critique→refine loop). Repo, CLI command and import package are `crisol`. The PyPI name `crisol` is taken by an unrelated compute-dispatcher project, so the distribution name is `crisol-ai` (ADR-0017).

## Decisions from Q&A (v1 → v2)

| Topic | Answer | Consequence |
|---|---|---|
| Hardware | Linux, RTX 4060 8 GB; may upgrade later | Linux-only deploy artifacts (Windows/macOS → backlog). Everything hardware-specific lives in config, so an upgrade is a config change plus a re-bench, with no code changes. |
| LocalDeploy | Found: `oney-erge/LocalDeploy` (MIT, on PyPI). It reads GPU/RAM/disk, recommends models that fit, then downloads, runs and benchmarks them on llama.cpp/Ollama/vLLM, and serves them through OpenAI/Anthropic/Ollama-compatible APIs. | **Not adopted as the UI.** It's a young project whose scope overlaps your own model-management and hardware-tuning phases, which are part of the portfolio value. Open WebUI stays the chat UI. LocalDeploy goes in the backlog as a reference for Phase 4/auto-tune design. |
| Inference engine | "Whatever gets the most out of the HW, keep it swappable" | **llama.cpp (`llama-server`) managed by `llama-swap`**, replacing Ollama. See ADR-0003 below. |
| Harness | Asked whether one is needed | Three kinds; see "Harness" below. A minimal **benchmark harness goes into Phase 1**. Agent harness is not built. |
| Loop eval | Accepts recommendation | Small Python coding tasks with hidden unit tests, run in a Docker sandbox with `--network none`, CPU/memory/time limits. Metric: pass rate, single-shot vs loop. |
| Repo visibility | Private until presentable | Keep conventional commits and ADRs from day one anyway (they're for future-you). Before going public: secret scan, pick LICENSE, rewrite nothing. |

### ADR-0003 (revised): llama.cpp + llama-swap instead of Ollama
- **Why:** on an 8 GB card, the biggest performance lever is MoE expert offload (`--n-cpu-moe`), plus quantized KV cache, flash attention and exact context sizing. Published 8 GB results for 35B-A3B-class MoE models report roughly 4–9 → 33–40 tok/s from this one flag. Ollama doesn't expose per-model expert offload. llama.cpp exposes every knob, so it is the engine that gets the most out of this hardware. *(Measure on your card with `crisol bench`. Don't trust the blog numbers.)*
- **Why llama-swap and not llama-server's router mode:** router mode can load and unload models, and `--sleep-idle-seconds` frees VRAM. But an open issue reports the idle child process stays attached to the GPU (~600 MiB), and another reports GPUs not dropping to idle power after sleep. llama-swap **terminates** the `llama-server` process after a per-model `ttl`, which matches your "no GPU when idle" requirement. Re-evaluate router mode later (backlog).
- **Swappability:** inference goes through a single **OpenAI-compatible provider adapter**. It works unchanged against llama-swap, a bare `llama-server`, Ollama's `/v1`, or vLLM. Only `ModelRuntime` (list/running/unload) is engine-specific. Switching engines = one new runtime adapter + a config change.
- **Cost:** you hand-write per-model launch flags (in `deploy/runtime/llama-swap.yaml`) and download GGUFs yourself (`hf download` or `llama-server -hf`). Ollama's model library convenience is lost. Phase 4 model management covers that gap.
- **Consequence for the brief:** the per-request `keep_alive` override is dropped from `LLMProvider`. It's an Ollama-only concept and would leak engine semantics into the domain. Batch jobs call `ModelRuntime.unload(model)` when they finish, which works on any engine.

### Harness: what you need and when
| Harness | Purpose | When |
|---|---|---|
| **Benchmark harness** (`crisol bench`) | Measure tok/s, prompt-processing speed, TTFT and peak VRAM per model + flag set, from fixed prompts through the real server. Results appended to a CSV. | **Phase 1, minimal.** With 8 GB, the flags decide whether a model is usable, so you need data before choosing defaults. It also gives evidence for the GPU-upgrade decision. Automatic flag sweeps/auto-tune → backlog (capability 8). |
| **Eval harness** (`crisol loop eval`) | Measure output quality: single-shot vs reflection loop on tasks with objective checks. | Phase 2 (already planned). |
| **Agent harness** (tool-calling loop) | Lets the model call tools in a loop. | **Not built.** VSCode uses Continue.dev or Copilot Chat as its harness (5a). Web UI testing automation is a separate project built on Crisol, not part of it (ADR-0031). Writing a general agent harness is the "general screen agent" risk in §9. |

---

## 0. Pushbacks first (where the brief conflicts with "ship Phase 3")

| # | Brief says | Problem | Decision |
|---|---|---|---|
| P1 | `loop/` as a top-level layer | It's application logic, not a layer. A 5th "layer" blurs the dependency rule. | `LoopStage` port lives in `domain/`; `LoopEngine` + stages live in `application/loop/`. |
| P2 | `adapters/` (CLI, config, FastAPI) next to `infrastructure/` (adapters) | Two folders called "adapters" in practice. Future-you will put things in the wrong one. | Rename to `entrypoints/` (driving side). `infrastructure/` = driven side. Config goes to `config/`, wiring to a single `bootstrap.py`. |
| P3 | `psutil` hardware detector | psutil does CPU/RAM only, **not GPU**. | `nvidia-smi --query-gpu … --format=csv` via subprocess (zero deps, degrades gracefully). RAM from `/proc/meminfo` (psutil dropped, ADR-0042). AMD (`rocm-smi`) → backlog. |
| P4 | Six ports in Phase 0 | `MCPClient` has no Crisol consumer (5b moved out, ADR-0031); `RunStore` none (Phase 2 is dropped, ADR-0034). Unused ports drift. | Define each port **in the phase that first uses it**. MCPClient signature is in this plan (§3) as a reference, and is not committed. |
| P5 | YAML model registry in Phase 3 for "model switching from the UI" | Open WebUI connected to llama-swap already lists/switches configured models. Building that again is wasted work. | Phase 3 registry = **read-only** YAML of aliases → llama-swap model ids + role. CRUD stays in Phase 4. |
| P6 | One `LLMProvider` port doing chat + listing + residency | Interface segregation: the critique stage only needs `chat`. Fakes get bigger than needed. | Split into `LLMProvider` (inference) and `ModelRuntime` (list/running/unload). `CodeSandbox` was meant for the Phase 2 verifier (dropped, ADR-0034). |
| P7 | Reflection loop "shows measurable improvement" | Self-critique without external feedback often doesn't improve, and can make answers worse, especially with small local models (Huang et al., 2023, *LLMs Cannot Self-Correct Reasoning Yet*). A demo that shows no improvement hurts the portfolio. | Make stages pluggable so a **verifier stage** (tests, schema validation, known answer) feeds the critique. Measure on coding tasks with hidden unit tests (resolved in Q&A). |
| P8 | Screen automation for web UI testing | The UIs under test are web pages. Pixel/screenshot control is the hardest, least reliable way to drive them. | The web-testing tool (a separate project, ADR-0031) would go through **browser DOM automation** (Playwright MCP server, accessibility tree), not desktop pixels. Pixel-level desktop control → backlog. Also: some sites' terms prohibit bots, so a human always approves an irreversible action. |
| P9 | Open WebUI or "LocalDeploy" | Resolved: see "Decisions from Q&A". | Open WebUI only. |
| P10 | Ollama with per-request `keep_alive` | Resolved: llama.cpp + llama-swap (ADR-0003). `keep_alive` is Ollama-specific. | Idle policy = per-model `ttl` in runtime config; batch jobs call `ModelRuntime.unload()`. |

Further opinionated calls (each gets an ADR):
- **Sync core.** Single-user local tool, so concurrency gains nothing. Sync `httpx`, `Iterator` streaming, FastAPI serves sync generators via its threadpool. Tests stay simple. (An async MCP SDK would belong to the separate web-testing project, ADR-0031.)
- **Domain = stdlib `dataclasses(frozen=True, slots=True)`**, no Pydantic. Pydantic only at the edges (config, HTTP schemas).
- **`httpx` against the OpenAI-compatible API** (`/v1/chat/completions`, SSE), not the `openai` SDK at runtime. One small SSE parser, full control of errors, and `respx` makes tests easy. The SDK is a dev dependency, used only to prove compatibility.
- **Runtime stack in one pinned Docker Compose file:** `llama-swap` CUDA image (bundles `llama-server`) + Open WebUI. You get updates by bumping a pinned tag, with no CUDA builds on the host. Needs `nvidia-container-toolkit`. Open WebUI is never a Python dependency of this project.
- **Dependency rule enforced by `import-linter` in CI**, not by discipline. This is the biggest single guard against rot.
- **Fakes live in `src/`** (not `tests/`), so `--provider fake` works for demos and onboarding without a GPU.

---

## 1. (removed)

The salvage audit was never run and Phase 2 is dropped; this section and `docs/salvage.md` were removed. Section numbers below are unchanged because other documents cite them.

---

## 2. Folder structure

`[Pn]` = phase in which the file first appears.

```
crisol/
├── pyproject.toml                      [P0] deps, entry points, ruff/mypy/pytest/import-linter config
├── Makefile                            [P0] `make check`: the single gate shared by local runs and CI (§11)
├── uv.lock                             [P0] pinned, reproducible env
├── README.md                           [P0] onboarding path (outline in §8)
├── CHANGELOG.md                        [P0] Keep a Changelog
├── .github/workflows/ci.yml            [P0] lint, type-check, import-linter, unit + contract tests
├── config/
│   ├── crisol.example.yaml            [P0] user settings template (copied to ~/.config/crisol/config.yaml)
│   ├── bench/prompts.yaml              [P1] fixed benchmark prompts (short/long context)
│   └── models.yaml                     [P3] alias → llama-swap model id, role
├── deploy/
│   ├── runtime/compose.yaml            [P1] pinned llama-swap (CUDA) service; Open WebUI added in P3
│   ├── runtime/llama-swap.yaml         [P1] per-model launch flags + ttl (the hardware-tuning file)
│   ├── runtime/.env.example            [P1] MODELS_DIR, image tags
├── docs/
│   ├── architecture.md                 [P0] diagram + "how to add a new X"
│   ├── runtime.md                      [P1] idle policy, why, how to verify
│   ├── backlog.md                      [P0] deferred ideas + one-line rationale
│   ├── dod.md                          [P0] Definition-of-Done template
│   └── adr/0000-template.md …          [P0+]
├── (deferred, no files yet: the OpenAI-compatible server, ADR-0022; dropped: the reflection loop, ADR-0034)
├── src/crisol/
│   ├── __init__.py                     [P0] __version__
│   ├── bootstrap/                      [P0] composition root: the only package that instantiates adapters (ADR-0037)
│   │   ├── __init__.py                 lazy facade: names load from their group module
│   │   ├── ports.py                    provider, registry, runtime, hardware, model config choosers
│   │   ├── container.py                `Container` and `build_container`
│   │   ├── models.py                   model store, catalog, editors, edit/remove/apply tools
│   │   ├── runtime.py                  `crisol runtime` tools
│   │   ├── ui.py                       `crisol ui` controller and readiness
│   │   ├── doctor_sources.py           optional sources the doctor reads
│   │   ├── tune.py                     `crisol tune` parts, run deps, scratch tools
│   │   └── perf.py                     `crisol perf` parts and facts
│   ├── domain/                         (stdlib only; imports nothing from crisol outside domain)
│   │   ├── __init__.py                 [P0] package marker (no re-exports; import from the submodules)
│   │   ├── chat.py                     [P0] Role, Message, GenerationOptions, ChatRequest, ChatChunk, ChatResult, Usage, Timings
│   │   ├── models.py                   [P0] ModelSpec, ModelRole, RunningModel, ConfiguredModel (as shipped in v0.2.0)
│   │   ├── hardware.py                 [P1] GpuInfo, HardwareProfile
│   │   ├── bench.py                    [P1] BenchCase, BenchResult
│   │   ├── errors.py                   [P0] ProviderUnavailable, ModelNotFound, ProviderError, InvalidRequest, NoModelForRole, ModelConfigError, ConfigError (the first six as shipped in v0.2.0)
│   │   └── ports.py                    [P0+] all Protocols, added per phase
│   ├── application/
│   │   ├── chat_session.py             [P1] multi-turn chat use case (history, system prompt, alias resolution)
│   │   ├── doctor/check.py             [P1] Check protocol, CheckResult(status, message, fix_hint)
│   │   ├── bench/runner.py             [P1] runs BenchCases through LLMProvider, collects timings
│   │   ├── doctor/server_checks.py     [P1] llama-swap reachability, models listed
│   │   ├── doctor/residency_checks.py  [P1] ttl disabled, >1 running, GPU process while nothing running
│   │   ├── doctor/ui_checks.py         [P3] Open WebUI reachable (the server check waits for the server)
│   ├── infrastructure/
│   │   ├── fakes/                      [P0+] FakeLLMProvider (scripted), FakeRuntime, FakeHardware,
│   │   │                                     InMemoryRegistry, InMemoryRunStore
│   │   ├── openai_compat/_wire.py      [P1] request/response mapping, SSE parsing, timings extraction
│   │   ├── openai_compat/provider.py   [P1] OpenAICompatProvider (LLMProvider): any /v1 server
│   │   ├── llamaswap/runtime.py        [P1] LlamaSwapRuntime (ModelRuntime): /v1/models, /running, unload
│   │   ├── llamaswap/config_reader.py  [P1] parses llama-swap.yaml for ttl policy (doctor)
│   │   ├── hardware/nvidia_smi.py      [P1] NvidiaSmiDetector (HardwareDetector) incl. GPU compute processes
│   │   └── registry/yaml_registry.py   [P3] YamlModelRegistry
│   ├── config/
│   │   └── settings.py                 [P0] Pydantic Settings: YAML file + CRISOL_* env overrides
│   ├── yaml_file.py                    the one shared YAML reader (and dumper) that every layer may use
│   └── entrypoints/
│       ├── cli/main.py                 [P0] Typer root app; subcommands registered here
│       ├── cli/chat.py                 [P1] `crisol chat`
│       ├── cli/doctor.py               [P1] `crisol doctor` (non-zero exit on FAIL)
│       ├── cli/bench.py                [P1] `crisol bench` (appends to ~/.local/share/crisol/bench.csv)
│       ├── cli/ui.py                   [P3] `crisol ui start|stop|open`
└── tests/
    ├── contracts/                      one module per port, parametrized over all implementations
    ├── unit/{domain,application,infrastructure,entrypoints}/
    ├── integration/                    @pytest.mark.slow: real llama-swap/GPU
    └── fixtures/                       recorded SSE streams, llama-swap /running JSON, nvidia-smi CSV
```

---

## 3. Domain entities and ports

Note (2026-12-19): the 5b tool entities and the MCP guard below are reference only. 5b dropped from Crisol (ADR-0031); the safety model applies to the separate web-testing project if it is built.

Conventions: every entity is `@dataclass(frozen=True, slots=True)` and validates in `__post_init__`. Every port docstring lists **invariants** (what the contract test asserts) and **Since:** version. Breaking a port or entity = major version bump.

### Entities (abridged)

```python
class Role(StrEnum): SYSTEM, USER, ASSISTANT

Message(role: Role, content: str)
GenerationOptions(temperature: float | None = None, top_p: float | None = None,
                  max_tokens: int | None = None, seed: int | None = None,
                  stop: tuple[str, ...] = (),
                  think: bool | None = None)
                  # think: False asks a reasoning model not to think; None = server default (v0.2.0)
ChatRequest(model: str,                     # concrete runtime model id; aliases resolved in application layer
            messages: tuple[Message, ...],  # invariant: non-empty
            options: GenerationOptions = GenerationOptions())
            # No keep_alive: residency is runtime policy (ADR-0005), not a request field.
Usage(prompt_tokens: int, completion_tokens: int)
Timings(prompt_tps: float | None, gen_tps: float | None, ttft: timedelta | None)  # None when server omits
ChatChunk(delta: str, done: bool, usage: Usage | None = None, timings: Timings | None = None,
          reasoning: str = "")  # usage/timings on the last chunk only; reasoning never in delta (v0.2.0)
ChatResult(message: Message, model: str, usage: Usage | None, timings: Timings | None,
           finish_reason: str | None, reasoning: str = "")  # reasoning never in message (v0.2.0)

ModelRole(StrEnum): CHAT, CODE, CRITIC
ModelSpec(alias: str, runtime_id: str, roles: frozenset[ModelRole], context_length: int | None)
RunningModel(id: str, state: str, ttl: timedelta | None)
          # ttl None or 0 = never unloads -> doctor WARN (ADR-0005)
ConfiguredModel(id: str, ttl: timedelta | None, cmd: str | None = None)   # as shipped in v0.2.0
          # ttl is the EFFECTIVE value (engine global default applied); cmd has macros expanded (ADR-0020)

GpuInfo(index: int, name: str, vram_total_mb: int, vram_used_mb: int, driver: str | None,
        compute_processes: tuple[str, ...], compute_known: bool = True)
        # compute_known False = the compute-apps query failed (processes unknown)
HardwareProfile(gpus: tuple[GpuInfo, ...], ram_total_mb: int)  # gpus may be empty; that is not an error

ModelSource(repo: str, file: str, revision: str = "main")
          # none blank; file is a plain name (letters, digits, . _ -; no path, no leading . or -)
RemoteFile(source: ModelSource, size_bytes: int, sha256: str)   # size >= 1; sha256 = 64 lowercase hex
ModelFile(name: str, size_bytes: int)       # a finished file; name not blank, size >= 0
Progress(name: str, downloaded_bytes: int, total_bytes: int)    # total >= 1; .done when all bytes arrived
          # all four are Phase 4 (ADR-0025), frozen and slotted like every entity

BenchCase(name: str, prompt: str, max_tokens: int)          # as shipped in v0.2.0
BenchResult(model: str, case: str, timings: Timings, vram_after_case_mb: int | None,
            flags_fingerprint: str, at: datetime, think: bool | None = None,
            ctx: int | None = None, preset: str = "", vram_baseline_mb: int | None = None,
            server_build: str = "", repeats: int = 1, gen_spread_pct: float | None = None,
            prompt_spread_pct: float | None = None, wall_ttft_s: float | None = None,
            load_s: float | None = None)   # v0.2.0 had peak_vram_mb; the rest came in v0.6.0 (ADR-0032)
            # vram_after_case_mb: one reading of VRAM in use on the first GPU after the case (not a peak), None when no GPU
            # fingerprint = short hash of the model's launch cmd; repeats = measured requests behind the medians

SandboxJob(code: str, tests: str, timeout: timedelta)
SandboxResult(passed: int, failed: int, errored: bool, output: str)  # output truncated to N KB

Verdict(acceptable: bool, issues: tuple[str, ...], score: float | None)
Iteration(index: int, stage: str, output: str, verdict: Verdict | None, duration: timedelta)
LoopState(task: str, draft: str | None, iterations: tuple[Iteration, ...], verdict: Verdict | None)
Run(id: str, task: str, config_snapshot: Mapping[str, object], iterations: tuple[Iteration, ...],
    final_output: str | None, status: RunStatus, created_at: datetime)

# Reference only: withdrawn from Crisol (ADR-0031); applies to the separate web-testing project if built
ToolSpec(name: str, description: str, input_schema: Mapping[str, object], destructive: bool)
ToolCall(tool: str, arguments: Mapping[str, object])
ToolResult(ok: bool, content: str, error: str | None)
AuditEvent(at: datetime, call: ToolCall, decision: Literal["allowed","denied","approved","rejected"],
           result: ToolResult | None)
```

### Ports

```python
class LLMProvider(Protocol):
    """Inference only. Since 0.1.
    Invariants:
    - chat() and the concatenated deltas of stream_chat() for the same request are the same text
      (asserted with a deterministic fake/seed).
    - stream_chat() yields >= 1 chunk; exactly the last chunk has done=True.
    - Unknown model -> ModelNotFound. Unreachable server -> ProviderUnavailable. Never raw httpx errors.
    - Engine-agnostic: speaks the OpenAI chat-completions contract only.
    """
    def chat(self, request: ChatRequest) -> ChatResult: ...
    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]: ...

class ModelRuntime(Protocol):
    """Model availability and residency on the inference engine. The only engine-specific port. Since 0.2.
    Invariants:
    - is_reachable() never raises.
    - running() is a subset of available().
    - unload(id) and unload_all() are idempotent; after unload_all(), running() == [].
    """
    def is_reachable(self) -> bool: ...
    def available(self) -> list[str]: ...
    def running(self) -> list[RunningModel]: ...
    def unload(self, model_id: str) -> None: ...
    def unload_all(self) -> None: ...
    # Phase 4: download and remove live in ModelStore (ADR-0025), not here

class ModelStore(Protocol):
    """Model files on disk: inspect, download, remove. Phase 4 (ADR-0025). Since 0.4.
    Invariants (final wording in commit 51):
    - Independent of the engine: knows files and sources, never llama-swap.
    - A finished download has the size and SHA-256 of the source; a partial one is never
      visible under the final name (written as a part file, then renamed).
    - download() is resumable and yields Progress; an interrupted call can be repeated.
    - The last Progress is `done` BEFORE the checksum is verified, so ChecksumMismatch can
      still be raised after it. A file is present only once the iterator ends without error;
      a consumer must not treat a done Progress as a finished file.
    - files() lists finished files only, sorted by name.
    - File names are plain names (is_plain_file_name). remove(name) of a name that is not
      present, a path such as `../x` included, RAISES ModelFileNotFound (ADR-0019): failures
      must not be silent.
    - Unreachable source -> SourceUnavailable, never raw httpx or hub errors.

    Errors (domain/errors.py): ModelStoreError is the base; SourceUnavailable,
    ModelFileNotFound(name), ChecksumMismatch(name, expected, actual) and InvalidGguf (a file
    that is not a readable GGUF, raised by the GGUF reader) derive from it.
    """
    def files(self) -> tuple[ModelFile, ...]: ...
    def inspect(self, source: ModelSource) -> RemoteFile: ...    # size + sha256, no download
    def download(self, source: ModelSource) -> Iterator[Progress]: ...
    def remove(self, name: str) -> None: ...   # unknown name raises ModelFileNotFound (ADR-0019, ADR-0025)
    def licence(self, source: ModelSource) -> str | None: ...  # card licence tag, lower case, None if no tag; no download (ADR-0041)

class ModelConfigSource(Protocol):
    """Which models the engine is configured to serve. Since 0.2 (added in v0.2.0).
    Invariants: model ids unique; ttl is the effective value (engine default applied; None = never
    unloads); cmd has macros expanded, or None when unknown, and is the same for the same config;
    read-only; a missing or invalid source raises ModelConfigError, never raw library/file errors."""
    def models(self) -> list[ConfiguredModel]: ...
    # ModelConfigError(Exception): the engine's model configuration is missing or invalid (domain/errors.py).

class CodeSandbox(Protocol):
    """Runs untrusted model-generated code against tests. Since 0.3.
    Invariants: no network; timeout always enforced; test failures are results, never exceptions;
    host filesystem is never writable by the job."""
    def run(self, job: SandboxJob) -> SandboxResult: ...

class ModelRegistry(Protocol):
    """Project-level model metadata (aliases, roles, policy). Read-only until Phase 4. Since 0.1.
    Invariants: aliases unique; get() of unknown alias -> ModelNotFound;
    default_for(role) returns a spec whose roles contain role.
    """
    def get(self, alias: str) -> ModelSpec: ...
    def list(self) -> list[ModelSpec]: ...
    def default_for(self, role: ModelRole) -> ModelSpec: ...
    # As shipped in v0.2.0: list() returns tuple[ModelSpec, ...]; default_for() returns the first
    # listed spec with the role, else raises NoModelForRole.

class HardwareDetector(Protocol):
    """Since 0.2. Invariants: never raises on missing tools/drivers. It returns gpus=() only when the GPU query fails or the tools are missing;
    if only the compute-apps query fails, the GPUs are kept with compute_known=False.
    Detection is read-only and takes under 2 s."""
    def detect(self) -> HardwareProfile: ...

class RunStore(Protocol):
    """Persistence of loop runs. Since 0.3.
    Invariants: save then get round-trips equal; save is upsert by id;
    list_recent is ordered newest first and respects limit."""
    def save(self, run: Run) -> None: ...
    def get(self, run_id: str) -> Run | None: ...
    def list_recent(self, limit: int = 20) -> list[Run]: ...

class LoopStage(Protocol):
    """One step of the reflection loop. Since 0.3.
    Invariants: pure w.r.t. input state (returns a NEW LoopState, never mutates);
    appends exactly one Iteration whose stage == self.name;
    depends only on ports (LLMProvider, etc.), never on infrastructure."""
    name: str
    def execute(self, state: LoopState) -> LoopState: ...

class StopPolicy(Protocol):
    def should_stop(self, state: LoopState) -> bool: ...

class MCPClient(Protocol):            # reference only, not committed (ADR-0031)
    """Invariants: list_tools() is stable within a session; call_tool() never raises for
    tool-level failures (returns ToolResult(ok=False)); transport failure -> ProviderUnavailable."""
    def list_tools(self) -> list[ToolSpec]: ...
    def call_tool(self, call: ToolCall) -> ToolResult: ...

# Companions (reference only; ADR-0031). Safety is a DECORATOR that implements MCPClient, so it is unit-testable and impossible to bypass in bootstrap:
class ApprovalGate(Protocol):
    def request(self, call: ToolCall, reason: str) -> bool: ...
class AuditLog(Protocol):
    def record(self, event: AuditEvent) -> None: ...
# GuardedMCPClient(inner: MCPClient, allowlist, gate: ApprovalGate, audit: AuditLog) -> MCPClient
```

---

## 4. Implementation order, Phases 0–5 and 8 (one commit each, conventional-commit titles)

> **The phase number is the order of ideation, not of execution.** Phase 4 (model management)
> was planned and released first because the runtime needed it. Phase 5 (connect the local
> models to other programs) is planned next, in two parts: 5a (VS Code) has numbered commits
> below; 5b (MCP tool loop) was moved out of Crisol and deferred (ADR-0031). Phase 6
> (benchmarks; draft plan 2026-12-19, commits 91-111, nothing built) and Phase 7
> (constrained tuning, including parameter tuning) are deferred and
> modular: either may run before Phase 5. Phase 8 (remote access, client-server)
> is only a placeholder with no commits (ADR-0029). Phase 9 (consolidation review) has a draft
> plan, nothing built; Phase 10 (performance measurement) has an approved plan and is built and
> released as `v0.8.0` (baseline taken at the 0.7.1 code; two gaps open: `cli.ui_start` has no row, tooling check/mutate/CI timings not taken). The expected order (user, 2026-12-20) is
> 6, then 7, then 10 (`v0.8.0`), then 9 (`v0.9.0`); a backlog review comes later. Phase numbers
> are the order of ideation, not of execution.

> **Versioning** (user, 2026-12-20): each phase is released as one minor bump in execution
> order (Phase 7 `v0.7.0`, Phase 10 `v0.8.0`, Phase 9 `v0.9.0`, any later phase `v0.10.0`,
> `v0.11.0`, ...), not as patches, until the project is ready to be public; that release is
> `v1.0.0`. Tags are created only on `main`, after the merge, when the owner asks.
> Phase 2 is dropped (ADR-0034). Phase 8 stays relevant but is low priority. See
> `docs/research/tuning-and-benchmarks.md`. Training model weights (fine-tuning) is an
> undecided idea and out of scope: no phase owns it. This supersedes the `finetune` item in §9,
> risk 2 (Unsloth in its own env), which stays in the backlog.

### Phase 0: Skeleton → tag `v0.1.0`
Status: released 2026-12-08.

1. `chore: init uv project, src layout, pyproject, .gitignore, LICENSE`
2. `ci: GitHub Actions running ruff, mypy --strict, lint-imports, pytest (not slow)`
3. `docs: ADR template + ADR-0001, 0002, 0017 (name), 0018 (development workflow)`
4. `test(arch): import-linter contracts for layer rules` (fails if violated; see §6)
5. `feat(domain): chat entities with validation` + unit tests
6. `feat(domain): LLMProvider port + errors`
7. `test(contracts): LLMProvider contract suite`
8. `feat(infra): FakeLLMProvider (scripted responses, deterministic chunking)` passes contract
9. `feat(domain): ModelSpec + ModelRegistry port` + contract + `InMemoryRegistry`
10. `feat(config): Settings (YAML + env) + crisol.example.yaml`
11. `feat: bootstrap composition root (provider=fake|openai_compat, runtime=fake|llamaswap)`
12. `feat(cli): Typer root with 'version'`
13. `docs: architecture.md v0, backlog.md, dod.md, salvage.md, CHANGELOG; release v0.1.0`

### Phase 1: Chat + doctor + bench + background readiness → `v0.2.0`
Status: released 2026-12-13.

14. `ops: deploy/runtime compose (pinned llama-swap CUDA image) + llama-swap.yaml with one dense model`
15. `feat(openai_compat): wire mapping (options, timings extraction)` + unit tests
16. `feat(openai_compat): SSE parser (split events, [DONE], error payloads, final usage chunk)` + fixture tests
17. `feat(openai_compat): OpenAICompatProvider chat/stream_chat with error translation` (respx)
18. `test(integration): run LLMProvider contract against real llama-swap [slow]`
19. `feat(domain,llamaswap): ModelRuntime port + LlamaSwapRuntime + FakeRuntime` + contract
20. `feat(domain,infra): HardwareDetector + NvidiaSmiDetector (incl. compute processes) + fake` + contract
21. `feat(app): ChatSession use case`
22. `feat(cli): streaming 'chat' (rich), --model, --provider`
23. `feat(app): doctor Check framework + server checks`
24. `feat(app,llamaswap): residency checks (config ttl reader, running count, GPU process leak)`
25. `feat(cli): 'doctor' output, exit codes, --json`
26. `feat(app,cli): 'bench' runner + CSV output; add MoE model with --n-cpu-moe to llama-swap.yaml`
27. `docs: runtime.md (idle policy, tuning procedure with bench), ADR-0003..0008, README quickstart; release v0.2.0`

### Phase 2: Reflection loop (DROPPED (2026-12-19), not planned; kept as history)
Dropped by the user on 2026-12-19 because it offers no benefit for this project
([ADR-0034](adr/0034-drop-the-reflection-loop.md)); it was deferred first on 2026-12-13
([ADR-0022](adr/0022-defer-reflection-loop-and-server.md)). The text below stays as history.
Commit numbers and titles stay as they are.

28. `feat(domain): loop entities, LoopStage + StopPolicy ports` (deferred)
29. `test(contracts): LoopStage contract` (deferred)
30. `feat(app): LoopEngine + stop policies` (tested with trivial fake stages) (deferred)
31. `feat(app): prompt templates loaded from config/prompts/*.yaml` (deferred)
32. `feat(loop): Generate + Refine stages` (deferred)
33. `feat(loop): Critique stage with JSON verdict + tolerant parsing/fallback` (deferred)
34. `feat(domain,infra): CodeSandbox port + DockerSandbox + fake` + contract (sandbox tests marked slow) (deferred)
35. `feat(loop): Verify stage (runs task tests in CodeSandbox, feeds failures to Critique)` (deferred)
36. `feat(domain,infra): RunStore + SqliteRunStore + InMemoryRunStore` + contract (deferred)
37. `feat(cli): 'loop run' showing per-iteration verdicts` (deferred)
38. `feat(evals): ~20 coding tasks with hidden tests in evals/tasks.yaml` (deferred)
39. `feat(cli): 'loop eval' single-shot vs loop pass rate; unload_all() at end` (deferred)
40. `docs: how to add a loop stage; ADR-0011, ADR-0016; demo results in README; release (was v0.3.0)` (deferred)

### Phase 3: Open WebUI on llama-swap → `v0.3.0`
Status: released 2026-12-14 (patches v0.3.1 and v0.3.2 on 2026-12-17). The clean-machine timed onboarding run is still open (see `docs/backlog.md`).

Scope since 2026-12-13 (ADR-0022): Phase 3 ships without the reflection loop and without the
server. Open WebUI connects to llama-swap directly. Commits 42-46 (the server) stay deferred and
keep their numbers (no renumbering).

41. `feat(infra): YamlModelRegistry + config/models.yaml` (registry contract reused)
42. `feat(http): /v1/models listing virtual 'reflect/<alias>' models` (deferred)
43. `feat(http): /v1/chat/completions non-stream + SSE stream; reflect/* runs LoopEngine` (deferred)
44. `test(http): compatibility test using the official openai client against TestClient` (deferred)
45. `feat(cli): 'server'` (deferred)
46. `ops: systemd --user unit for server` (deferred)
47. `ops: add Open WebUI to deploy/runtime/compose.yaml (connected to llama-swap only)`
48. `feat(cli): 'ui up|down|open' wrapping compose` (renamed to `ui start|stop|open` in v0.4.0)
49. `feat(doctor): Open WebUI checks` (the server check waits for the server)
50. `polish: README onboarding timed run, demo GIF if possible, architecture diagram final, CHANGELOG; release v0.3.0`

**STOP AND POLISH.** Phase 3 (v0.3.0) is done only when the DoD (§8) passes and the onboarding path has been timed on a clean machine (someone else's, or a fresh VM, not your working checkout): every step works from the README, the measured total is recorded in the README, and the setup excluding downloads takes under 2 minutes; downloads are reported, not capped. *User decision, 2026-12-14 (ADR-0023); it replaces the arbitrary "under 15 minutes".*

Open WebUI connects to llama-swap directly (plain chat, model switching for free, because llama-swap lists its configured models on `/v1/models`). When the server is built (deferred, ADR-0022), Open WebUI will also connect to `crisol server` as a second OpenAI connection, where `reflect/qwen3` etc. appear as selectable models. Intermediate critiques stream inside a collapsible `<details>` block in the response, so no UI code is needed.

### Phase 4: Model management → `v0.4.0`
Released as v0.4.0 (patch v0.4.1); commits 51-73 (68a-68c); ADR-0024 to 0028. Scope: model management: `crisol model pull|list|remove|add|set|show`, `crisol runtime status|unload`, generated llama-swap config.
The full text (commit list, pieces, spikes, risks) is archived byte for byte in
[`docs/research/plan-phase-4.md`](research/plan-phase-4.md). Commit numbers
and titles there stay valid.

### Phase 5: Connect the local models to other programs → `v0.5.0` (5a)
Released as v0.5.0 (patch v0.5.1); commits 74-88; ADR-0029, 0030. Scope: connecting the local models to other programs: VS Code through Continue and Copilot Chat, `crisol connect`, editor checks in `doctor`.
The full text (commit list, pieces, spikes, risks) is archived byte for byte in
[`docs/research/plan-phase-5.md`](research/plan-phase-5.md). Commit numbers
and titles there stay valid.

### Phase 5b: moved out of Crisol — DROPPED (2026-12-21)

Status: dropped from Crisol (user, 2026-12-21); nothing is built. It could be built as a
separate project, which is recorded in the backlog and not scheduled here. The draft commits 91-112 and ADR-0031..0034 are
withdrawn; commit numbers 91 and up are free again. Decision record:
[ADR-0031](adr/0031-web-automation-lives-outside-crisol.md).

- **Decision (user, 2026-12-19):** Crisol is a local AI platform. A web-UI-testing
  pipeline is a different project and is not mixed into it. Option A: no part of 5b is
  built in Crisol.
- **Boundary:** if the web-testing tool is ever wanted, it is a separate project. It talks to Crisol
  only through the OpenAI-compatible endpoint (`http://127.0.0.1:8080/v1`, which already
  supports tool calls; Copilot agent mode showed it). It brings its own tool loop,
  MCP/browser server (Node.js and Playwright MCP were accepted for it), approvals, audit log
  and test data. Crisol gets no code, port or dependency for it.
- **Why:** P4 (a port needs a user in the same phase; `MCPClient` and tool-call support in
  `LLMProvider` would have no Crisol consumer); scope (a second product inside the
  platform); test data and approvals are application concerns, not platform ones.
- **Before starting that project:** check whether an existing agent or browser-automation
  tool (for example Open WebUI tools, an open-source browser agent) already does it with
  Crisol as the model server. UNVERIFIED, not checked. If a second project ever needs the
  same tool loop, extract a shared library then (extract after two real users).
- **Kept:** the research note
  [`docs/research/phase-5b-tool-loop.md`](research/phase-5b-tool-loop.md) as a reference for
  that project; the safety-model text in §3 and §9 (it applies to the separate project if it
  is built). The tool-selection eval moves to Phase 6 (below).
- Backlog: "Web-UI-testing project (separate)" and "Tool-call support in
  LLMProvider".

### Phase 6: Benchmarks → `v0.6.0` (Step 1; Step 2 provisional)
Released as v0.6.0 (patch v0.6.1); commits 89-111; ADR-0032, 0033. Scope: benchmarks: `crisol bench` and `crisol bench eval`, the CSV schema, quality evals.
The full text (commit list, pieces, spikes, risks) is archived byte for byte in
[`docs/research/plan-phase-6.md`](research/plan-phase-6.md). Commit numbers
and titles there stay valid.

### Phase 7: Constrained tuning with designed experiments → `v0.7.0`
Released as v0.7.0 (patch v0.7.1); commits 112-175; ADR-0035. Scope: constrained tuning with designed experiments: `crisol tune`, experiment files, the sampler and the analysis.
The full text (commit list, pieces, spikes, risks) is archived byte for byte in
[`docs/research/plan-phase-7.md`](research/plan-phase-7.md). Commit numbers
and titles there stay valid.

### Phase 8: Remote access (client-server) — DEFERRED (relevant, low priority)
Status: placeholder (2026-12-18). No commits, no version, no code. Anchored on
[ADR-0029](adr/0029-localhost-only-client-server-kept-open.md); the user deferred API keys in
the Phase 5 decisions (decision 4). It would hold, each needing its own plan and ADR before
any code:
- an `api_key` hidden setting (`SecretStr`, environment only, never printed or written to a
  generated file);
- `apiKeys` in the generated llama-swap config, built from `${env.X}` macros (the variable
  passed to the container, not written in the read-only config folder);
- the key in the `connect` outputs (Continue and Copilot) instead of the dummy `unused`, and in
  Open WebUI (`OPENAI_API_KEY`) and the probes;
- the listen address and the compose network mode (non-loopback `--listen`, children stay on
  `127.0.0.1`), TLS, and the host firewall rule;
- `doctor` checks for it (key set and accepted, 401 reported as a key problem, a non-loopback
  bind without a key is a FAIL).
It is not scheduled; see the backlog entry "Remote / client-server access".

### Phase 9: Consolidation review → `v0.9.0`

Status: **released as v0.9.0 (2026-12-20); v0.8.1 (cheap time savings) was released first.** Execution order
(user, 2026-12-20): Phase 10 runs first after Phase 7 and is tagged `v0.8.0`; this phase
runs after it and is tagged `v0.9.0`. Build starts only after Phase 7 is merged AND the
Phase 10 baseline `perf.csv` exists, because the review reads the whole codebase and the
phase ends by timing the result against that baseline. Commit numbers (176-206) are
stable slots and do not follow the execution order; titles are proposals; the refactor
commits are SLOTS whose exact list comes out of the findings the user approves.

#### Goal

Make the code smaller and clearer without changing what it does. First a read-only review
writes a findings list that the user reads; only the findings the user approves become
behavior-preserving refactor commits, each through the usual tests, mutation and docs
checks. No feature, no new port, no new dependency. It ends by re-running `crisol perf`
and `crisol perf compare` against the Phase 10 baseline, so the effect of the
consolidation is a number, not a belief.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** a lean platform that stays easy to change (CLAUDE.md: keep
  Crisol lean). Phases 4 to 7 added a lot of code fast; this pays the debt before more.
- **Use case or feature:** neither; it is maintenance of this project and needs nothing
  from another project.
- **Smallest capability:** one findings file and the refactors the user approves from it.
  A finding nobody approves is closed with its reason, not fixed.
- **Existing tools considered:** `vulture` (unused code), `ruff` rules for duplicates,
  `import-linter` (already enforced), `pytest --cov`, `mutmut` (already used). They run
  from an external `uv run --isolated --with` environment as `mutate` does, so none
  becomes a dependency; their output is a hint for the reviewer, never the finding itself.
- **Definition of done:** below ("Phase 9 DoD").
- **What would make us cut it:** if the findings are few and small, stop after commit 184
  and close the phase with the list; if a refactor changes behavior or needs a new port,
  dependency or ADR, it is dropped from this phase and goes to the backlog or its own plan.

#### Decisions already made (user, 2026-12-19/20)

1. Order (2026-12-20): after Phase 7 comes Phase 10 (`v0.8.0`), then this phase
   (`v0.9.0`), then a backlog review.
2. The PC is the user's personal machine: only fast runs. The review and refactors need no
   GPU; only the closing perf re-run reuses Phase 10's sittings (GPU sitting at most 20
   minutes, asked first).
3. CLI only, sync code, no new dependency without an ADR.
4. Findings first, fixes after; the user reads `docs/research/phase-9-findings/README.md` (and the per-area files beside it) before
   any refactor commit.

5. **Speed (user, 2026-12-20):** the cheap time savings went out first as `v0.8.1`. This
   phase still wants performance gains, as a result of a better structure; every finding
   that affects speed carries its before and after number (`crisol perf compare`), and the
   user is told about each gain.
6. **Gate (decided by the coordinator, to be revised on request):** the user reads the
   findings that change the public surface (commands, options, `--help` text, settings
   keys, CSV headers, config formats) or remove features; the coordinator approves
   internal findings and lists them in the report.
7. **Readers:** the review is split into about ten read-only readers (the list below), plus
   R8 for agents and rules.
8. **Start:** at once, after the `v0.8.1` tag; the review needs no GPU.

#### Principles of the consolidation (user, 2026-12-20; proposed, to be confirmed)

1. **Clean code, not a dogma.** Every finding cites the rule it applies (CLAUDE.md, §0 or
   a named principle) and states cost and benefit. A rule that costs more than it gives is
   rejected, with the reason written down.
2. **Soft software.** The value of software is that it is easy to change, so the
   consolidation makes change cheaper. Findings are ranked by how often the code changes
   (git history: `bootstrap.py` 35 commits and 1,015 lines, `domain/ports.py` 18, the CLI
   modules `model`, `connect`, `doctor`, `chat`, `main` 11-13 each, on 2026-12-20) and by a
   second figure: how many files a typical change touches (add a probe, add a CLI option,
   add a setting). Fewer files per change counts as success.
3. **Boundaries are respected.** The import-linter contracts stay; the review also looks for
   the boundaries the linter cannot see (application code that knows CLI wording, domain
   types that carry presentation).
4. **Code or tests, never both in one commit.** A refactor commit changes `src/` only and
   the existing tests pass untouched: that is the proof that behavior did not change. A test
   commit changes tests only, and the code is then the fixed point that keeps the tests in
   check: `src/` is byte-identical (the diff of the commit shows no `src/` file), the old and
   the new tests both pass on it, and the tests must not get weaker, shown by mutation
   survivors per module not growing (`make mutate`), line coverage not falling, and each
   removed test naming the test that keeps the same behavior. Missing tests get a
   characterization-test commit BEFORE the refactor. New behavior is outside this phase;
   when it happens elsewhere the CLAUDE.md test-first rule still applies to it.
5. **Do the same with less.** Deleting code is a first-class result. The main number is
   execution time against the Phase 10 baseline (`crisol perf compare`: commands, fast
   suite, mutation run). Lines removed is a soft metric, nice to have and never a goal by
   itself. Also reported, before and after: files, settings keys, CLI options, ports,
   dependencies, doc pages.
6. **Code is a liability, features are assets.** Each finding gets a one-line cost/benefit.
   Code that no test, doc or use path reaches is a removal candidate; the user decides each.
   Deliberately deferred work (Phase 8) is marked and not removed.
7. **Readability is an asset.** Judged by named checks: function length and nesting, names,
   whether the first screen of a module explains it. Each finding quotes an example.
8. **No dependency hell, external or internal.** External: no new dependency without an ADR;
   every existing one is justified or dropped (fastapi and uvicorn are already slots 185-186);
   pins and the `uv.lock` are checked. Internal: modules depend on as few others as
   possible, with no cycles and no module everything imports; the review counts fan-in and
   fan-out per module (e.g. with `import-linter` output or `grimp`, external run) and flags
   hubs.
9. **Do not repeat code.** Duplicates are merged at the third occurrence, or sooner when
   the copies must always change together; a second copy alone does not justify an
   abstraction. Duplicate tests and docs count too.
10. **Two-way doors first.** Small, reversible changes first; anything that changes a public
    surface (a command, a setting, a CSV header) needs the user's say.
11. **The agents too.** Reader R8 reviews the agent definitions, CLAUDE.md and
    `docs/lessons-learned.md` against what happened in Phases 7 and 10 (coders writing code
    and tests together without a failing test first, a stray file in the repo root, tests
    reading `CRISOL_*` variables from the shell, an agent asking to be granted
    permissions) and proposes rule changes; the user decides.
12. **A budget and a stop rule.** Stop when the next finding costs more than it saves.

13. **Design metrics, measured the same way every time.** A small script
    (`scripts/design_metrics.py`, `make design-metrics`, standard library only, like
    `perf_tooling.py`) writes one row per metric and per module to `design.csv` next to
    `perf.csv`, tagged with the git sha, with the header as schema. A compare command
    prints two shas side by side, so the effect of each change is a number. It is taken
    BEFORE any refactor (the Phase 9 baseline) and after each stage-2 group. Metrics:
    - **Files per change:** for a fixed list of reference changes (three or four past
      commits that added a CLI option, a probe, a setting; listed in the method file), how
      many `src/` and `tests/` files a change of that kind touches today. Because history
      cannot be re-run, the figure is taken by a scripted dry run: the files that import
      or name the thing the reference change touched (a count of references, not an
      edit). It is a proxy and the method file says so.
    - **Churn:** commits per file over the last N commits, with file size, to find the
      large files that change often.
    - **Coupling:** fan-in and fan-out per module and the import cycles, from `ast`.
    - **Size:** lines, files, ports, settings keys, CLI options, dependencies, doc pages.
    - **Robustness:** mutation survivors per module (from `make mutate`, entered by hand
      or by the script's `--mutants` option) and line coverage (external run).
    - **Time:** the Phase 10 numbers (`crisol perf compare`); not repeated here.

Each finding in the template has: rule, cost, benefit, churn, proof of absence or
sameness, and the proposed commit.

#### What the review looks for

- **Repeated code:** readers, error mappers, YAML and CSV helpers, table printers and
  confirm prompts that several modules each implement.
- **Shared helpers:** candidates already recorded: the KV bytes-per-element table in
  `application/fit_check.py` and the same table in `application/tuning/kv_estimate.py`
  (Phase 7) should be one table; the CSV header-as-schema code of `bench/results_csv.py`,
  `evals` and `tuning/store.py`; the atomic write of `safe_write.py` and of the editor and
  tune writers.
- **Unused code, ports, options, fakes, config keys and docs:**
  - the "[P2, deferred]" items in the plan's folder structure (prompt templates,
    `LoopStage`, `CodeSandbox`, `RunStore`) and any other reflection-loop leftover (ADR-0034
    says no code exists, so the check is for words and config as well);
  - fakes and fake options no test uses; port methods with one caller or none; settings and
    `models.yaml`/`config/` keys nothing reads; CLI options no test or doc mentions;
  - the `peak_vram_mb` legacy bench column and the older CSV schemas (`LEGACY_COLUMNS`,
    `V2` to `V4`): kept unless the review finds them unused. This is a CANDIDATE finding,
    not a fixed commit; the owner's own `bench.csv` must be checked before dropping them
    (the user decides at the gate);
  - docs that describe removed things.
- **Layer and port boundaries against §2, §3 and §6:** imports that pass the linter but
  break the intent; entities that belong in `domain`; application code that knows the CLI.
- **A bloated `bootstrap.py`** (630 lines before Phase 7, more after it; Phase 10 adds the
  perf builders): a CANDIDATE finding the reviewers may raise, not a fixed commit. If
  raised, it names which builders can move to smaller modules while `bootstrap` stays the
  only place that instantiates adapters; the owner approves it at the gate (see open
  question 3).
- **Duplicate tests and docs:** tests that check the same behavior twice, helpers repeated
  across test files that belong in a shared test module, and docs that say the same thing in
  two places (README, `runtime.md`, `architecture.md`, `editor.md`).

#### How we measure (it is a refactor, so "same behavior")

- `make check` green before and after every commit; the test count may fall only when a
  commit removes a duplicate test, and the commit message says which.
- A coverage report (external run) before and after: line coverage of the touched module
  must not fall unless the removed lines were the only ones left uncovered.
- `make mutate FILES=<touched modules>` before and after: the number of survivors must
  not grow. Mutation tests are the check that the tests still guard the behavior.
- Performance effect: after stage 2, re-run `crisol perf run` (sittings 1 and 2, and the
  GPU sitting 3 if the user agrees) and `crisol perf compare <phase-10 sha> <new sha>`
  against the Phase 10 baseline `perf.csv`; a change counts only when the ranges do not
  overlap (Phase 10 rule). The result goes in the walkthrough and the CHANGELOG; a slower
  probe is reported and investigated, not hidden.
- Public surface check: `crisol --help` and every group's `--help` text, the settings keys
  and the CSV headers are compared as text before and after; a difference needs a changelog
  line and the user's say.
- Each removal states how its absence was proven (no import, no test, no doc mention,
  `vulture` agrees, `git grep` finds nothing).

#### Pieces for parallel build

Phase 9 has two stages and the stage-1 pieces are READ ONLY, so they cannot conflict: each
reviewer writes its own file under `docs/research/phase-9-findings/`. The user's reading
and approval is the gate between the stages. Stage-2 pieces own disjoint source folders, so
refactors also run at once. Same method as Phase 6 Step 2 and Phase 7: one branch
`phase-9`, one worktree per piece off it, `git merge --no-ff` into it, one PR. A piece
touches ONLY its files. Shared files (`pyproject.toml`, `uv.lock`, `bootstrap.py`,
`CHANGELOG.md`, `domain/ports.py`, the plan, `__init__.py`) belong to F, to the stage-2
piece named for them, or to Z.

| Piece | Commits | Files (owned) | Depends on | Can run with |
|---|---|---|---|---|
| F Foundation | 176 | `docs/research/phase-9-method.md`, `docs/research/phase-9-findings/README.md` (template), `Makefile` target `review-hints` (external `vulture`, coverage, duplicate hints; prints, writes nothing under `src/`) | Phase 7 merged and the Phase 10 baseline `perf.csv` | nothing (first) |
| M Design metrics | 176a-176b | `scripts/design_metrics.py`, `Makefile` target `design-metrics`, `tests/unit/scripts/test_design_metrics.py`, `docs/research/phase-9-metrics.md` (metric definitions and the reference changes) | F | R1-R8 (baseline taken before any X piece) |
| R1 Domain and ports | 177 | `docs/research/phase-9-findings/domain.md` | F | R2-R7 |
| R2a Application, models | 178 | `.../application-models.md` | F | all other R |
| R2b Application, runtime, ui, connect, editor | 178a | `.../application-runtime.md` | F | all other R |
| R3a Application, bench and evals | 179 | `.../application-bench-evals.md` | F | all other R |
| R3b Application, tuning and perf | 179a | `.../application-tuning-perf.md` | F | all other R |
| R4 Infrastructure and fakes | 180 | `.../infrastructure.md` | F | R1-R3, R5-R7 |
| R5 Entrypoints and bootstrap | 181 | `.../entrypoints.md` | F | R1-R4, R6, R7 |
| R6 Tests | 182 | `.../tests.md` | F | R1-R5, R7 |
| R7 Docs, config and dependencies | 183 | `.../docs-config-deps.md` | F | R1-R6 |
| R8 Agents and rules | 183a | `.../agents-rules.md` (agent definitions, CLAUDE.md, lessons-learned; proposals only) | F | R1-R7 |
| S Summary (gate) | 184 | `docs/research/phase-9-findings/README.md` (ranked list, one line per finding, cost, risk, proposed commit) | R1-R7 | nothing; THE USER READS HERE |
| X1 Dependencies | 185-186 | `pyproject.toml`, `uv.lock`, the import-linter names (fixed slot, not dependent on findings) | F (can start at once) | X2-X6 |
| X2 Shared helpers | 187-190 | new `application/shared/*.py` or `domain/` module chosen in S, and the callers `application/fit_check.py`, `application/tuning/kv_estimate.py`, `application/bench/results_csv.py` (only if S says so) | S | X1, X3-X6 |
| X3 Unused code and fakes | 191-194 | the modules S lists, `infrastructure/fakes/*` | S | X1, X2, X4-X6 |
| X4 Entrypoints | 195-197 | `entrypoints/cli/*` (shared prompt and table helpers) | S | X1-X3, X5, X6 |
| X5 Tests | 198-200 | `tests/**` duplicates and shared test helpers (not `tests/contracts/harness.py`) | S, and X2-X4 merged first when the same test file is touched | X1, X6 |
| X6 Docs | 201-202 | `README.md`, `docs/*.md` except `plan.md`, `CHANGELOG.md` excluded | S | X1-X5 |
| B Bootstrap (candidate) | 203-204 | `bootstrap.py` and the new `bootstrap_*` modules, `tests/unit/test_bootstrap.py`, `pyproject.toml` import-linter contracts | X1-X4 merged | nothing (touches every wiring) |
| Z Release | 205-206 | `CHANGELOG.md`, `docs/plan.md`, `docs/backlog.md`, version, the perf re-run note in the walkthrough | all, and the perf re-run | nothing |

Dependency graph: `F`, then `R1-R7` in parallel (seven readers), then `S` and the user's
reading, then `X1-X6` in parallel (X1 does not wait for `S`), then `B` (only if approved),
then the perf re-run, then `Z`. If two stage-2 pieces turn out to
need the same file, the later one waits; the finding in `S` names the owner.

#### Commits (numbering continues after 175; titles are proposals)

*F Foundation:*

176. `docs: Phase 9 review method, findings template and review-hints target`

*Stage 1, read only (one commit each):*

177. `docs: Phase 9 findings, domain and ports`
178. `docs: Phase 9 findings, application models and runtime`
179. `docs: Phase 9 findings, application bench, evals and tuning`
180. `docs: Phase 9 findings, infrastructure and fakes`
181. `docs: Phase 9 findings, entrypoints and bootstrap`
182. `docs: Phase 9 findings, tests`
183. `docs: Phase 9 findings, docs, config keys and dependencies`
184. `docs: Phase 9 findings summary, ranked, for the user's review` (gate)

*Stage 2 (slots; each approved finding is one commit; the first titles are the known
candidates):*

185. `chore(deps): drop fastapi and uvicorn` (FIXED slot, owner decision 2026-12-20, not
     dependent on findings: removes both from `pyproject.toml` and `uv.lock`; the deferred
     server is not built, and Phase 8 adds its own server and ADR if it comes back)
186. `chore(deps): drop the fastapi names from the import-linter contracts` (fixed slot)
187. `refactor: one KV bytes-per-element table for fit_check and tuning/kv_estimate`
188. `refactor: one atomic-write helper for the model, editor and tune writers`
189. `refactor: one CSV header-as-schema helper for bench, evals and tune`
190. `refactor: one error-to-message mapper where several modules map the same errors`
191. `refactor: remove <item> (no caller, no test, no doc), one commit per approved item`
192. `refactor: remove unused fake options and fakes nothing imports`
193. `refactor: remove settings and config keys that nothing reads`
194. `refactor: remove the legacy bench CSV schemas` (candidate: only if the review finds
     them unused and the owner's `bench.csv` was checked first)
195. `refactor(cli): one confirm prompt helper`
196. `refactor(cli): one table printer helper`
197. `refactor(cli): <approved finding>`
198. `test: merge duplicate tests of <module>` (one per approved finding)
199. `test: shared helpers for <repeated setup> in tests/`
200. `test: remove tests of removed code`
201. `docs: remove the plan's "[P2, deferred]" folder-structure items`
202. `docs: merge duplicated explanations, one home per fact`
203. `refactor(bootstrap): move <group> builders to bootstrap_<group>.py` (candidate: one
     per group, only if a reviewer raises it and the owner approves it at the gate)
204. `test: import-linter and bootstrap tests follow the split` (same condition)

*Z Release:*

205. `docs: plan, backlog and architecture after the review; perf re-run against the Phase 10 baseline; ADR for any layer decision`
206. `chore: CHANGELOG and version 0.9.0` (a minor release, no behavior changed)

Unused slots are skipped, not filled.

#### Checkpoints

- **A (gate):** 176-184. The user reads `docs/research/phase-9-findings/README.md` and the per-area files beside it, and marks
  each finding approve, defer or reject. Nothing in `src/` has changed yet.
- **B:** the approved refactors, 185-204, grouped by piece, each group with CI green,
  `crisol-reviewer`, `mutation-checker`, `make mutate FILES=<touched modules>`,
  `docs-auditor` and a walkthrough in `docs/walkthrough/`.
- **C:** 205-206, release `v0.9.0`, after the perf re-run against the Phase 10 baseline.

#### ADRs

None by default. A decision that changes a layer rule, removes a dependency the plan
names, or splits `bootstrap.py` into a package gets an ADR first (stop and ask). The split was approved by the owner: ADR-0037.

#### Phase 9 DoD

The template in `docs/dod.md`, plus:
- [x] `docs/research/phase-9-findings/README.md` and the per-area files exist, were read by the user, and every finding
      is marked approved, deferred or rejected with a reason
- [ ] Every removal names how its absence was proven
- [ ] The public text (`--help` of every command, settings keys, CSV headers) is identical
      before and after, or each difference is in the CHANGELOG
- [ ] Mutation survivors per touched module did not grow; line coverage did not fall
- [ ] No new dependency; the removed ones are gone from `pyproject.toml` and `uv.lock`
- [ ] `crisol perf run` and `crisol perf compare` against the Phase 10 baseline are re-run
      and the result is recorded (walkthrough and CHANGELOG)
- [ ] `bootstrap` (now a package, ADR-0037) is still the only place that instantiates adapters (import-linter)
- [ ] `make check` green, CI green on GitHub
- [ ] Backlog updated with every deferred finding

#### Risks

- **A removal that was needed:** code used only through a path no test covers. Mitigation:
  `git grep`, coverage and `vulture` must agree, the user approves each removal, and the
  commit is one item so it reverts alone.
- **Refactor changes behavior without a failing test:** Mitigation: mutation survivors may
  not grow, and the public text comparison.
- **The review finds too much:** Mitigation: the summary ranks by cost and risk; the user
  picks a cut and the rest goes to the backlog.
- **Stage-2 pieces collide on shared files:** Mitigation: the owner of each file is named
  in the summary before stage 2 starts; the later piece waits.
- **Reviewers disagree on style:** Mitigation: the findings quote the rule (CLAUDE.md or
  §0) they apply, so taste is not a finding.
- **Phase 7 is not merged:** the review would miss the newest code. Mitigation: do not
  start before the Phase 7 merge.
- **No Phase 10 baseline:** the re-run would compare with nothing. Mitigation: do not start
  before `perf.csv` has the Phase 10 baseline rows.

#### Out of scope

New features, new ports, new dependencies, performance work as a goal on its own (speed
gains that come out of a better structure are welcome and measured), the server (Phase 8), renaming public commands or settings, rewriting
modules for taste, changing the model or the presets, and any run that needs the GPU.

#### Open questions for the user

Answered 2026-12-20:

1. **Order:** Phase 10 first (`v0.8.0`), then this phase (`v0.9.0`), so there is a before
   and after measurement.
2. **`fastapi` and `uvicorn`:** dropped, as the fixed slots 185-186. Phase 8 adds its own
   server if it comes back.
3. **`bootstrap.py` split:** not a fixed commit; a candidate finding the owner approves at
   the gate.
4. **Legacy CSV schemas:** kept unless the review finds them unused; a candidate finding;
   check the owner's `bench.csv` before dropping.
5. **Version:** `v0.9.0` (the next minor after `v0.8.0`; no behavior change).

Still open (recommendations stand):

6. **How many readers?** Seven read-only agents is the plan. Recommendation: accept; they
   write separate files, so the cost is low.
7. **Test removal bar:** remove a test only when a named test checks the same behavior
   with the same strength (mutation survivors do not grow). Recommendation: accept.

### Phase 10: Performance measurement of the whole project → `v0.8.0`
Released as v0.8.0; commits 207-246; ADR-0036. Scope: performance measurement of the whole project: `crisol perf`, `perf.csv`, the baseline.
The full text (commit list, pieces, spikes, risks) is archived byte for byte in
[`docs/research/plan-phase-10.md`](research/plan-phase-10.md). Commit numbers
and titles there stay valid.

### v0.8.1: cheap time savings (before Phase 9)

Status: **Released as v0.8.1 (2026-12-20).** Decision (user): do the cheap time savings first as a
small release `v0.8.1`, then start Phase 9. Phase 9 then looks for more speed through
structure. Source: the Phase 10 baseline (`docs/perf-baseline.md`, backlog "Speed-up
candidates").

Pieces (independent, each in its own worktree, merged `--no-ff` into `hotfix/cheap-speedups`):

| Piece | Change | Touches | Measured by |
|---|---|---|---|
| S1 | The tune-flow test (`tests/integration/test_tune_flow.py`, about 10 s of the 38 s fast suite) stops waiting: find why it is slow (real settle sleeps or waits) and inject zero waits | tests only | `tooling.test.call.*` and `tooling.suite.fast` |
| S2 | Start-up of every CLI command (about 0.45 s): import heavy modules only in the command that needs them | `src/` only, existing tests unchanged | `cli.help`, `cli.version`, `cli.doctor`, `cli.model_list` |
| S3 | Tests with real short sleeps use a fake clock or zero waits | tests only | the slowest-tests list |

Rules: a commit changes `src/` or tests, never both; behavior and public text (`--help`,
settings, CSV headers) stay identical; each piece reports before and after numbers from
`crisol perf run` / `make perf-tooling ARGS=tests` and `crisol perf compare`. The release
note lists the gains. No new dependency, port or ADR; GPU not used.

### v0.9.1: backlog batch, no GPU (approved 2026-12-21)

Status: **released as v0.9.1 (2026-12-21, PR #53); approved by the user 2026-12-21.** A patch release of the small
items in `docs/backlog.md` that need no GPU and no choice from the user. Commit numbers
247-259 are slots; titles are proposals. Each piece is one `crisol-coder` in its own
worktree and branch, test first, `make check` before every commit.

#### Planning gate

- **Objective served:** a platform other tools can build on (ADR-0031 addendum): a generic
  connector, a stated endpoint contract, and fewer known rough edges.
- **Use case or feature:** features of the platform only; nothing acts on the machine.
- **Existing tools considered:** none replaces these; they are Crisol's own plumbing.
- **Checked against the code (2026-12-21):** "`tune run` does not call `run_feasibility`"
  is already done (`tune_tools.py`), and "the bench CSV does not record the think switch" is already done (the `think` column); both are closed in the backlog and not built.

#### Pieces

| Piece | Commits (slots) | Files it may touch | Notes |
|---|---|---|---|
| B safe write | 247 `fix(editors): a target deleted during the check is reported as changed while writing` | `src/crisol/application/safe_write.py`, `src/crisol/infrastructure/files/safe_write.py`, their tests | Behavior fix with a test; `back_up` runs before `ensure_unchanged` today. |
| ~~C think column~~ | dropped (2026-12-21) | none | Already built: `results_csv.py` has had a `think` column since `V2_COLUMNS`; the backlog entry was stale and is removed by piece A. |
| D compose check | 249 `feat(doctor): warn about # inside llama-swap cmd blocks` | `src/crisol/application/doctor/` (new check), `src/crisol/entrypoints/cli/doctor.py` (registration) and its tests, `docs/runtime.md` table | Corrected 2026-12-21: the `cmd: |` blocks are in the generated `llama-swap.yaml`, not in the compose file. The check names the model and key, no line numbers. One home for the doctor table is `runtime.md`. |
| E baseline file | 250 `feat(config): load Experiment.baseline from the experiment file` | `src/crisol/config/experiment_file.py`, tests, `docs/runtime.md` | |
| F generic connect | 251-253 `feat(connect): print the base URL, key placeholder and models as environment variables` (+ `--write` is NOT added) | `src/crisol/entrypoints/cli/connect.py`, `src/crisol/application/` (one new module), tests, `docs/editor.md`, README command table | Any OpenAI-compatible client; no per-tool code. |
| G endpoint contract | 254 `docs: the endpoint contract` | new `docs/endpoint-contract.md` | Text only now: model ids, presets, tool calls, streaming. The live test of it waits for a GPU window. |
| H BFCL dict | 255-256 `feat(evals): accept a nested object and a no-parameter function in BFCL items` | `src/crisol/domain/evals.py`, `src/crisol/application/evals/bfcl.py`, tests | Needed before such items are added; no new items shipped. |
| A backlog | 257 `docs: remove the done entries from the backlog` | `docs/backlog.md` | Last, after the others, so it lists what really finished. |
| Z release | 258-259 `chore: release 0.9.1` (version, CHANGELOG) | `pyproject.toml`, `src/crisol/__init__.py`, `CHANGELOG.md`, README, `docs/architecture.md` | After all pieces; `v0.9.1` tag only on the user's word. |

Merge order: B, H, E, D, F, G, A, Z. They share `docs/runtime.md`, `CHANGELOG.md` and
`tests/contracts/harness.py` only lightly; the coordinator resolves conflicts.

#### Left out on purpose (each needs a decision or a live check)

`model apply` for a llama-swap outside Compose (dropped by the owner, 2026-12-21); the
Continue `maxTokens` hand test (parked, needs the user's VS Code); the license and the README
rework (done in v0.9.4 and v0.9.5).

Done after v0.9.5, see the CHANGELOG entry for v0.9.6: the `doctor` check "No unlisted models"
(the setting `unlisted` was verified in the v280 source); hardware detection with an "unknown"
compute-process state (`GpuInfo.compute_known`); `crisol runtime recover`; the foreign-memory
limit relative to the start of a perf sitting (option A: the lower of 1000 MiB and the first
reading plus 300 MiB); one automatic retry of a failed `tune` run.

### v0.9.4: license and README rework (approved 2026-12-21)

Status: **released as v0.9.4 (2026-12-21, PR #58); approved by the user 2026-12-21** (license Apache-2.0, copyright "Adrian Toledano";
"not verified" lists move to `docs/status.md`). Both are priority items of `docs/backlog.md`.
Commit slots are not numbered; titles are proposals. Each piece is one agent in its own
worktree and branch. The release commit and the merge wait for the user's word.

#### Planning gate

- **Objective served:** a public-ready repository (backlog, blocks v1.0.0): a license and a
  front page a visitor can read in two minutes.
- **Use case or feature:** none; no code changes except the `pyproject.toml` license field and
  the version.
- **Existing tools considered:** none replaces a license text or a README. The license
  is the Apache License 2.0 text unchanged; third-party material stays under its own licenses
  as listed in `NOTICE`.
- **Checked (2026-12-21):** installed dependencies are MIT, BSD-3-Clause or Apache-2.0. The
  license of the Open WebUI image is not checked (Crisol runs it in a container and does not
  ship it); check it before v1.0.0.

#### Pieces

| Piece | Commits | Files it may touch | Notes |
|---|---|---|---|
| L license | `docs: add the Apache-2.0 license` ; `chore: declare the license in pyproject` | new `LICENSE` (Apache-2.0 text, "Copyright 2026 Adrian Toledano"), `NOTICE` (one line saying Crisol is Apache-2.0 and the rest is third-party), `pyproject.toml` (`license = "Apache-2.0"`, `license-files`), `uv.lock` if it changes | No README edit here. |
| S status | `docs: move the verified and not-verified lists to docs/status.md` | new `docs/status.md`, `README.md` lines 1-71 only | The "Checked by hand" and "Not verified" lists move word for word; the README keeps one line and a link. |
| R install | `docs: move the install and quickstart detail out of the README` | new `docs/install.md`, `README.md` from "Requirements" down | README keeps Requirements in 3 lines, a 5-command quickstart, the command table and links. Detail (system software, upgrade to the 8B, add a model, no GPU, GPU idle policy) moves unchanged to `docs/install.md`. Fix links. |
| Z close | `docs: README license section and links` ; `chore: release 0.9.4` | `README.md` (License section at the end), `CHANGELOG.md`, version files | After S, R, L; docs-auditor checks the links. |

Merge order: L, S, R, Z. S and R edit different parts of `README.md`; the coordinator resolves
conflicts. The README must keep every command and fact it has today, somewhere in `docs/`.

### Later 0.9.x releases (all 2026-12-21)

- **v0.9.2** (PR #54): the full thinking-on eval of the `agent` preset; numbers in `docs/runtime.md`.
- **v0.9.3** (PRs #56, #57): tests for the mutation survivors of `llamaswap/runtime.py` and `modelstore/http_store.py`.
- **v0.9.4** (PR #58): see the section above.
- **v0.9.5** (PRs #61, #62): the animated banner, six feature GIFs and a README for first-time readers; no behavior change.
- **v0.9.6** (PR #65): the hardware "unknown" compute state, `crisol runtime recover`, the doctor check "No unlisted models", a perf baseline for foreign GPU memory, one retry of a failed `tune` run, `tune run` estimates, a live endpoint-contract test, the 8B full eval results, and the README without its Status section.

### Phase 11: Long GPU measurement runs on a separate computer → provisional

Status: placeholder (2026-12-20). No commits, no code, no version yet (the next free minor
after the phases built before it). Decided by the user on 2026-12-20: the long runs that need
the GPU for 15 to 30 minutes or more are not run on the owner's personal PC. They are
re-added here, after Phase 8 (remote access), so that the models run on a separate
computer and the owner keeps his own PC.

What it re-adds (all need their own plan and a fixed GPU time budget per sitting):
- **Noise of the new machine (spike S6 again).** The noise measured on 2026-12-20 (tokens/s
  sd 1.06, about 1%; a setting change costs 2.9 s) belongs to the owner's PC. A separate
  computer has its own noise, so `crisol tune noise` is repeated there before any tuning
  result is trusted.
- **Real tuning runs.** Designed experiments with enough replicates, with the confirmation
  and the quality guard, on `qwen3-1.7b-q8_0` and `qwen3-8b-q4_k_m`.
- **Full evals.** The Phase 6 eval and bench runs that were deferred as too slow (IFEval and
  BFCL on all items, thinking on), and their paired comparisons.
- **The Phase 10 baseline, repeated.** `perf.csv` rows for the new machine, so timings of
  two machines are never mixed.
- **A quick tuning profile (optional).** Fewer replicates and a time budget for a run, designed
  from the noise measured here, saying what reliability it gives up.

Starting point (already in the repository, kept on purpose): the spikes S1 to S7 in
`docs/research/phase-7-spikes.md`, the measured noise in `docs/runtime.md`, the
checks in `docs/research/phase-7b-checks.md`, the commands `crisol tune noise|run`, `crisol
bench`, and the mutation backlog `docs/research/phase-7-mutation-backlog.md`.

Depends on: Phase 8 (a runtime on a separate computer). First step: check that the models
and the GPU of that computer match what these plans assume (hardware profile, §10).
Open points: which computer, its GPU, how it is reached, and who pays the GPU time.


### Phase 12: the model router → `v0.10.0`

Status: **released as v0.10.0 (2026-12-21)**; commits 260-269 done. The router eval of `auto` was measured with Phase 14 (commit 269: `auto` 68 of 80, always-1.7B 65 of 80, 28 of 80 sent to the 8B); the pass mark is met but thin, so routing stays an example, commented out in `config/models.yaml` (owner answers recorded in
[`docs/research/model-router.md`](research/model-router.md), sections 2 to 6; ADR-0038). Phase 11
stays a placeholder; the owner wants one minor version per phase until the project is public, so
this phase is `v0.10.0`. Commit numbers 260-269.

Scope: `crisol chat --model auto` picks `qwen3-1.7b-q8_0` or `qwen3-8b-q4_k_m` for each user
turn from fixed rules, prints the choice and the reason, and sends the request to the chosen id.
A pure function on the client, no proxy, no new port, no change to `llama-swap.yaml` or the
endpoint.

#### Planning gate

- **Objective served:** use the small fast model for easy requests and the large model for hard
  ones without the person choosing each time.
- **Existing tools considered:** llama-swap (routes by model name only, not verified otherwise);
  a Crisol proxy (deferred, ADR-0022); a classifier (a model call that can cost a swap). None
  fits the first version.
- **ADR-0031:** the rule reads only the request, before any model output exists, and its only
  effect is the `model` string. See ADR-0038.

#### Checkpoints

- **A (commits 261-267):** domain entities, the rule function, sticky mode, the YAML reader,
  `crisol model route` (dry run), `chat --model auto`, `bench eval -m auto`. No GPU.
- **B (commits 268-269):** the dry-run split and the pass mark (owner and Claude read it
  together, no GPU), then the GPU eval, which needs the owner's go-ahead and a time cap (moved to Phase 14, see commit 269).

#### Commits

| No. | Title | Files it may touch |
|---|---|---|
| 260 | `docs: add the model router plan section and ADR-0038` | `docs/plan.md`, `docs/adr/0038-model-router-on-the-client.md` |
| 261 | `feat(domain): add routing rule and decision entities` | new `src/crisol/domain/routing.py`, its tests |
| 262 | `feat(application): choose a model from size and code-fence rules` | new `src/crisol/application/model_router.py`, its tests |
| 263 | `feat(application): keep the loaded model unless a rule is hard` | `src/crisol/application/model_router.py`, its tests |
| 264 | `feat(infrastructure): read the routing block from the models file` | `src/crisol/infrastructure/registry/` (reader), `config/models.yaml`, tests; rejects `auto` as `default_model` |
| 265 | `feat(cli): add crisol model route for a dry run` | `src/crisol/entrypoints/cli/model.py` (registers it), new `src/crisol/entrypoints/cli/model_route.py` and `src/crisol/application/model_route.py` (text), `src/crisol/bootstrap/` (`build_route_policy`), tests; one text and the 187 eval questions, no GPU |
| 266 | `feat(cli): accept --model auto in chat and print the choice` | `src/crisol/entrypoints/cli/chat.py`, `ChatSession`, tests |
| 267 | `feat(evals): resolve auto per item in crisol bench eval` | `src/crisol/application/evals/`, `src/crisol/entrypoints/cli/bench_eval.py`, tests |
| 268 | `docs: record the dry-run split and set the router pass mark` | `docs/runtime.md`, `docs/research/model-router.md`, this section |
| 269 | `docs: record the router eval result and tune the rules` | `docs/runtime.md`, `config/models.yaml`; GPU window Moved (owner, 2026-12-22): not part of the `v0.10.0` release. It runs after Phase 14 is merged, as a quick-sample eval, in the same GPU window as Phase 14's measurement. `v0.10.0` ships the router with the dry-run split and the pass mark (268) and says the router eval is pending. |

Parallel work and merge order (separate files, separate worktrees): 260 runs alone and first.
261 is the first code commit. Then 262 and 264 are independent (different packages); 263
follows 262 (same file). 265 and 267 touch different CLI and eval files and can run in parallel
after 262 and 264. 266 touches `chat.py` and `ChatSession`, so it runs after 263. 268 needs the
output of 265 and the owner's time, not the GPU. 269 is last and needs the GPU. Merge order:
260, 261, (262 then 263) with 264, then 265, 266, 267, 268, then 269.

#### Decisions made (owner, 2026-12-21)

1. A client-side function inside Crisol; no proxy, no llama-swap change.
2. Simple rules (request size, code fence); a tag such as `/big` and a classifier come later,
   if at all.
3. Sticky on by default: keep the loaded model unless a rule is marked hard.
4. The rules live in a `routing:` block of `config/models.yaml`; an unknown alias is an error
   at load time.
5. `auto` is never a default: `default_model: auto` is an error, and `auto` works only when
   someone picks it on purpose.
6. Editors (Continue, Copilot Chat) are out of scope for this version.
7. The pass mark is set after the dry run, not now.
8. The GPU window for the final eval is asked again later, with a time cap.

Risks: size in characters is a rough signal of difficulty; sticky mode can keep a hard request
on the small model; the three eval suites do not cover code editing or long chat. Details in
the research note, section 5.

---

### Phase 13: the CPU backend → `v0.12.0`

Status: **released as v0.12.0 (2026-12-21)**; commits 270-279 done. Source: `docs/research/light-models.md`; ADR-0039 (Accepted).
Execution order (owner, 2026-12-22): Phase 12 (`v0.10.0`), then Phase 14 (`v0.11.0`), then this
phase (`v0.12.0`), then Phase 15, the consolidation (`v1.0.0`, owner 2026-12-22). Commit numbers are stable
slots and do not follow the execution order (as in Phase 9); they continue after 269.

**Goal.** Run a light model on the CPU of a machine without an NVIDIA GPU, as an explicit
opt-in for someone who knows what it does. The default provider stays the fake provider.

**Owner decisions (2026-12-21/22).** CPU first; integrated graphics (Vulkan) is a future
option, so the backend is a setting. The light model is chosen from measurements (BFCL and
IFEval with `crisol bench eval`, on the owner's CPU), candidates Qwen3-0.6B, 1.7B and maybe
4B plus any newer candidate the research update finds. The CPU backend does not replace the
fake fallback in the install docs. The light model must be small enough to ship as the opt-in
default for CPU use.

**Bar lowered (owner, 2026-12-22).** The light model only has to answer questions; it does
not have to call tools. First measurement (superseded by `docs/research/light-models.md` section 6, which has the final figures) on the owner's i7-8700, 6 threads, CPU only,
thinking off, small samples (BFCL 20, IFEval 30, not comparable with the full runs of the
1.7B): Qwen3.5-0.8B generates about 45 tokens per second (BFCL 9/20, IFEval 12/30);
Qwen3.5-2B about 21 tokens per second (BFCL 13/20, IFEval 18/30). The 2B returned plain text
instead of a tool call in 7 of 20 BFCL items. With tools out of scope the choice rests on
answer quality and speed: the 2B was the candidate default and the 0.8B the super-light option; commit 278 chose the
Qwen3.5-0.8B as the light model (owner decision), compared with the Qwen3-1.7B on the same items.

**Light model chosen (owner, 2026-12-22).** Qwen3.5-0.8B (0.53 GB, Apache-2.0) is the light
model, because it answers basic questions. Check on the owner's CPU, 8 plain questions, greedy,
thinking off: the main answer was right in 8 of 8 and each took 0 to 3 seconds, but 3 answers
added invented details (a wrong author name and birth year for Don Quixote, "largest city in
Europe" for Paris). It is for short simple answers, not for facts that matter. Commit 278
records this with the IFEval number, picks the exact file and writes its licence in
`docs/licenses.md`; the 2B stays as the better-quality option for those who want it.

**Scope.** A `backend` setting; a CPU compose file; CPU runner flags; a "no GPU" hardware
result that tune, perf, doctor and fit-check handle; the measurement and the light model;
docs.

**Left out.** Vulkan, SYCL, OpenVINO, ROCm and any `/dev/dri` passing; a "shared memory"
field in `HardwareProfile` (needs an ADR, see ADR-0039); CPU performance baselines beyond
one row set; making CPU the automatic fallback; new ports (none is planned; if one turns out
to be needed, stop and ask).

| # | Commit title | Files (verified) | What it does |
|---|---|---|---|
| 270 | `feat: backend setting (cuda or cpu)` | `src/crisol/config/settings.py`, `src/crisol/bootstrap/` | New `backend: Literal["cuda","cpu"] = "cuda"`; rejected values fail validation; default unchanged. |
| 271 | `feat: CPU compose file for the llama-swap image` | `deploy/runtime/compose.yaml` or a new `deploy/runtime/compose.cpu.yaml`, `deploy/runtime/.env.example` | No NVIDIA device block; tag `v280-cpu-b13119` (verified to exist with `docker manifest inspect` on 2026-12-22, as is the floating `cpu` tag). |
| 272 | `feat: runner flags for the CPU backend` | `src/crisol/application/llama_swap_config.py`, `cpu_flags.py`, `model_edit.py`, `model_apply.py` | With `cpu`: `--n-gpu-layers 0` and `--threads`, no `--flash-attn on`, no q8 KV cache assumption. CUDA output byte-identical. The CPU config comes only from `crisol model apply` with `backend: cpu`; the checked-in `deploy/runtime/llama-swap.yaml` stays the CUDA one. |
| 273 | `feat: hardware profile with no GPU is a normal result` | `src/crisol/infrastructure/hardware/nvidia_smi.py`, `src/crisol/domain/hardware.py` (docstring only), `src/crisol/bootstrap/ports.py` | With `backend=cpu` the detector returns `gpus=()` and system RAM; contract test `tests/contracts/` over every detector. |
| 274 | `fix: fit check uses system RAM when there is no GPU` | `src/crisol/application/fit_check.py` | Budget is total RAM, 80 percent headroom (`CPU_RAM_HEADROOM`; the hardware port has no free-RAM figure), no CUDA overhead constant; message names RAM and the 80 percent. |
| 275 | `fix: runtime status prints a RAM line without a GPU` | `src/crisol/application/runtime_control.py` | RAM line instead of "GPU memory ... nvidia-smi". |
| 276a | `fix: tune does not crash without a GPU sensor on the CPU backend` | `src/crisol/bootstrap/tune.py`, `src/crisol/application/tuning/cpu_backend.py` | On the CPU backend the sensor reads nothing; an experiment with a GPU flag factor (`--n-gpu-layers`, `--flash-attn`, `--cache-type-*`) or a GPU response as objective or limit is refused with a one-line `TuneError`; GPU responses that are only listed are dropped. |
| 276b | `fix: perf does not report VRAM without a GPU` | `src/crisol/application/perf/perf_probes.py` | The `stack.vram` row is refused with "no GPU found (CPU backend), VRAM not measured"; the other probes still run. |
| 277 | `feat: doctor checks for the CPU backend` | `src/crisol/application/doctor/residency_checks.py`, `server_checks.py` | The GPU residency check has a no-GPU path (a PASS marked "skipped"; there is no SKIP status); the CPU tag in `.env` is checked (WARN if missing, floating or without `cpu`); Docker is not asked. |
| 278 | `docs: record the CPU measurement and pick the light model` | `docs/research/light-models.md`, `docs/runtime.md`, `config/models.yaml`, `docs/licenses.md`, `docs/adr/0039-cpu-backend-as-an-opt-in.md` | Needs the owner's go-ahead for the downloads. Runs on the CPU only, no NVIDIA GPU. Records BFCL and IFEval for the candidates, decode and prefill speed, and the chosen light model with its licence; ADR-0039 becomes Accepted. |
| 279 | `docs: CPU install path, CHANGELOG, release v0.12.0` | `docs/install.md`, `docs/runtime.md`, `README.md`, `CHANGELOG.md`, `pyproject.toml` | Says plainly: the default stays fake; the CPU backend is opt-in. |

**Checkpoints.** A: 270-275 (setting, compose, flags, detector, fit check, status). B: 276-277
(tune, perf, doctor). C: 278-279 (measurement, docs, release). C needs the owner.

**How to test without a GPU.** Everything in 270-277 runs with the fake hardware detector and
fake runtime: unit tests on the flag text, the settings, the fit-check numbers and the
detector contract; the doctor and tune tests inject a profile with `gpus=()`. Tests that
start the CPU container are marked `@pytest.mark.slow` (they need Docker, not a GPU). Model
quality is never asserted in unit tests: it is the commit 278 measurement.

**Risks.** The CPU image tag was verified with `docker manifest inspect`. The perf baselines do not transfer from the GPU.
Tune is the largest item (note section 2).

**Open questions.** (1) The final commit numbers depend on where Phase 12 ends. (2) Whether
a "shared memory" field is needed is deferred to the Vulkan phase (ADR-0039).


### Phase 14: faster, shorter evals → `v0.11.0`

Status: **released as v0.11.0 (2026-12-21)**; commits 280-288 done. ADR-0040 (Accepted). Version: Phase 14 runs before
Phase 13 (order: 12, 14, 13, 15), so this is `v0.11.0` and Phase 13 is `v0.12.0`. Commit numbers
continue after 279; renumber on merge if Phase 13 ends elsewhere.

**Goal.** Measure a model in a few minutes instead of an hour, and say in the output how much
certainty the short run gives up. The full run stays available and unchanged.

**Why (owner, 2026-12-22).** On the owner's PC the full suites take about 38 min (IFEval,
8B), about 25 min (GSM8K, 8B) and about 5 min (BFCL, 8B); the 1.7B is much faster. The cost
is the tokens generated per item (thinking on: about 1250 completion tokens per IFEval item,
about 1170 per GSM8K item, about 250 per BFCL item, `docs/runtime.md`), times one request at
a time (`--parallel 1`), times 97 + 50 + 40 items.

**What the code does today (verified).** `EvalRunner` (`src/crisol/application/evals/runner.py`)
sends one non-streaming request per item at temperature 0, `cache_prompt=False`, budget 1024
tokens with `--no-think` and 4096 otherwise, and scores by rule. `bench eval` has `--limit N`
(the first N items of each suite, not a sample), `--no-think`, and a confirmation above 60
items. `eval.csv` has one row per item (columns in `results_csv.py`). The report prints the
pass count and a 95 percent Wilson range; `compare` pairs items and runs an exact sign test.

**Options, with what each costs in statistical power** (reference: the 95 percent range; the
half-width near 50 percent is `1.96 * sqrt(0.25 / n)`: n=20 about 22 points, n=30 about 18,
n=50 about 14, n=97 about 10).

| Option | Time saved | Cost in power | Verdict |
|---|---|---|---|
| Fixed stratified sample per suite (`--quick`) | Proportional to items (30+30+20 of 187 is about 43 percent) | Wider range, stated in the output; strata keep the mix of instruction types and categories | Chosen. |
| `--limit N` (exists) | Same | Takes the first N items; order may hide a stratum, so it is biased | Replaced by the sample for quick runs; kept as is. |
| No-think quick mode | Large: about 275 instead of about 1250 tokens per IFEval item (measured 2026-12-19/20) | None in range; but scores are not comparable with thinking-on runs (already stated in `runtime.md`) | Chosen: `--quick` implies `--no-think` unless `--think` is given. |
| Smaller token budget in quick mode (512) | Some, only for runaway replies | A cut reply scores as fail; `truncated` is already marked in `detail` | Chosen, small: the report shows the truncated count so a limit-driven score is visible. |
| Early stop against a reference (`--against MODEL`) | Large when the answer is clear | None for the stated verdict: it is a count bound, not a peek at a p-value (below) | Chosen, narrow form. |
| Reuse of unchanged results | All of a rerun with the same model, build and items | None: the same greedy request gives the same result | Chosen, with a key and `--fresh`. |
| Shorter prompts | Some | Changes the public items, so scores are no longer those of the benchmark | Rejected. |
| Parallel requests to one loaded model | Up to about N times | `--parallel N` splits the context and VRAM across slots (`llama-swap.yaml` has `--parallel 1`, tuned on 8 GB); batching can change greedy output slightly; the runner is sync-only (CLAUDE.md) so it needs threads | Not now. Revisit only on a machine with room, after Phase 11. |
| Early stop by sequential p-value | Large | Peeking inflates the false-positive rate unless a corrected test is built | Rejected (not worth the code). |

**Early stop, the exact rule.** With a fixed sample of `n` items and a reference score `r`
(the pass count of the reference model on the same items, read from `eval.csv`), after `k`
passes and `m` items left: if `k + m < r` the candidate cannot reach the reference, stop and
print "worse than the reference, decided at item i of n"; if `k >= r` it already matches it,
stop and print "at least as good on this sample". Both statements are about the sample and
are exact; they say nothing about the whole suite beyond the printed range. Paired items are
the ones both ran, so the sample must be the same: the sample is fixed (below).

**The fixed sample.** A pure function takes the suite items and a size and returns the same
items every time (no random generator at run time: strata are sorted by `item_id` and chosen
by a hash of the id, so the sample never changes unless the items file does). IFEval strata:
the first instruction id of the item; BFCL: the id category (the id without its trailing number, because function names are almost all different); GSM8K: no stratum, hash order.
Sizes: IFEval 30, GSM8K 30, BFCL 20 (a first guess; commit 287 checks them against the full
run). The sample is a subset of the full suite, so quick rows are valid rows of the full run.

**Scope.** `src/crisol/application/evals/` (a sample module, runner early stop, reuse),
`src/crisol/entrypoints/cli/bench_eval.py` (`--quick`, `--against`, `--fresh`),
`results_csv.py` (two appended columns, `item_hash` and `mode`, using the existing `OLDER_HEADERS` migration),
`report.py` (the margin line), docs.

**Left out.** Parallel requests; shorter prompts; sequential p-values; a new port (none is
needed: the sample is a pure function over `EvalItem`, the reuse reads `eval.csv` through the
existing reader; if one turns out to be needed, stop and ask); changing the full run's
defaults; making quick the default.

| # | Commit title | Files (verified) | What it does |
|---|---|---|---|
| 280 | `feat: fixed stratified sample of each eval suite` | `src/crisol/application/evals/sample.py` (new), `suites.py` | Pure function: same items every call, sorted by id, spread over strata, size capped at the suite size. Tests: stable across calls, no item twice, every stratum present when size allows, size above the total returns all. |
| 281 | `feat: bench eval --quick runs the sample without thinking` | `src/crisol/entrypoints/cli/bench_eval.py`, `src/crisol/application/evals/runner.py` | `--quick` = the sample of each suite, `--no-think` unless `--think`; skips the long-run confirmation; `--quick` with `--limit` is an error. Fake provider tests. |
| 282 | `feat: quick runs use a 512-token answer budget` | `src/crisol/application/evals/runner.py` | A `max_tokens` option on the runner; quick passes 512; full runs unchanged. Test on the request the fake provider receives. |
| 283 | `feat: the report prints the margin of error and the sample size` | `src/crisol/application/evals/report.py`, `bench_eval.py` | A line "n=30 of 97, 95 percent range +-x" and the truncated count; says "sample" when the rows are not the whole suite. |
| 284 | `feat: bench eval --against stops when the verdict is decided` | `src/crisol/application/evals/runner.py`, `compare.py`, `bench_eval.py` | The exact count rule above; the reference score comes from `eval.csv` rows on the same items; no reference rows is an error that says so. Pure function for the rule, unit tested. |
| 285 | `feat: eval.csv records the item hash and the run mode` | `src/crisol/application/evals/results_csv.py`, `runner.py`, `src/crisol/domain/evals.py` | Appended columns `item_hash` (hash of prompt, tools, the answer budget and the scoring inputs) and `mode` (`quick`, `full` or `quick-stopped`, so the report and `compare` can tell the two apart; a quick row is still a valid row of the full run); old files migrate through `OLDER_HEADERS`; old rows read as empty. |
| 286 | `feat: reuse a stored result for an unchanged item` | `src/crisol/application/evals/runner.py`, `bench_eval.py` | Key: model, preset, think, server build, item id, item hash. A hit is copied, not requested; prints "reused N of M"; `--fresh` turns it off. Weights replaced under the same id are not seen: stated in the help text. |
| 287 | `docs: measure the time saved and the agreement with the full run` | `docs/runtime.md`, `docs/adr/0040-faster-evals.md` | Needs the owner's go-ahead for GPU time. Runs `--quick` and the full suites on `qwen3-1.7b-q8_0` and `qwen3-8b-q4_k_m`; records seconds, the ranges, whether the quick comparison of the two models agrees with the full one, and a rerun with reuse. ADR-0040 becomes Accepted, or the sizes in 280 are changed. |
| 288 | `docs: faster evals, CHANGELOG, release v0.11.0` | `docs/runtime.md`, `README.md`, `CHANGELOG.md`, `pyproject.toml` | States the cost: a quick score has a wider range and is no-think; do not read it against a thinking-on table. |

**Checkpoints.** A: 280-283 (sample, `--quick`, budget, margin line). B: 284-286 (early stop,
hash, reuse). C: 287-288 (measurement, release). C needs the owner.

**How to test without a GPU.** All of 280-286 use the fake provider and fake runtime: the
sample and the stop rule are pure functions; the runner tests count the requests the fake
provider receives (fewer items sent, no request on a reuse hit); the CSV tests use a temporary
file with an old header. Model quality is never asserted in unit tests; only commit 287
touches the GPU.

**Risks.** A 30-item sample cannot separate models closer than about 20 points (the output
says so). No-think scores can rank models differently from thinking-on scores. A reuse hit
after the weights were replaced under the same id is wrong (documented, `--fresh`). The sample
sizes are a guess until 287.

**Decided (owner, 2026-12-22).** Sample sizes 30/30/20. Quick runs write to the same CSV as full runs, but each row records its `mode` (`quick` or `full`) so they can be told apart.

**Decided (owner, 2026-12-22).** Reuse of stored results is on in full runs too, with `--fresh` to turn it off. The key includes the preset, so two presets of one model never share results.

### Phase 15: consolidation → `v1.0.0`

Status: **released as v1.0.0 (2026-12-22).** No new feature and no new port: a read-only review of the
whole code base, then only the findings the owner approved become behavior-preserving
refactor commits (the Phase 9 method). The findings and the owner's decision are in
[docs/research/phase-15-findings/README.md](research/phase-15-findings/README.md).
Batch 1 (PR #105) is merged. Batch 2 (shared helpers in the CLI, application and perf
CSV, plus the missing tests) is merged (PR #108). The splits of `bench_eval.py` and `model.py` are merged (PR #112); batch 3 (tests, CI, `psutil`) is PR #117, and the survivor tests are PRs #123 and #124.
The release of Phase 15 is `v1.0.0` (owner, 2026-12-22): the first stable release and the first release of the project as the owner counts it.

### Roadmap after Phase 15 (owner, 2026-12-22)

| Order | Release | What | Who decides |
|---|---|---|---|
| 1 | `v1.0.0` | Phase 15 consolidation (above), then a live smoke run on the real stack (GPU window granted by the owner; done 2026-12-22). The first release of the project | owner (version fixed by the owner; the release notes wording is his) |
| 2 | `v1.0.1` | A way to watch a mutation run: mutants done of total, survivors, current module, elapsed time and time left (`make mutate-status`, `make mutate-watch`) | owner (order and one tag per item fixed 2026-12-22) |
| 3 | `v1.0.2` | Measure the execution time of mutation testing (time per module and per mutant, which tests each mutant runs) | owner |
| 4 | `v1.0.3` | Speed up mutation runs, using the measurements; each change reports the minutes it saves | owner |
| 5 | `v1.0.4` | Tests for the survivors in older code (`bench_eval.py`, `evals/compare.py`, `bench/runner.py` and the CLI modules never mutated) | owner |
| 6 | `v1.0.5` | The small items found in Phase 15: wrapped run id in `bench eval runs`, duplicate separator constants, `perf run` covering the `stack` group, a note on running `tune` against the real stack | owner |
| 7 | later | A real MoE model, the tuning extras, the `llama-bench` cross-check and the other kept features; the owner decides after `v1.0.5` | owner |



## 5. First 10 tests

| # | Test | Why first |
|---|---|---|
| 1 | `tests/contracts/test_llm_provider.py`: fake (unit) + llama-swap (`slow`). Stream concat equals chat; exactly one final chunk; errors translated. | Core seam; proves engines are swappable. |
| 2 | `test_model_runtime.py` contract: fake + llama-swap (respx, plus `slow`). Reachable never raises, running ⊆ available, unload/unload_all idempotent. | Backs `doctor`, `bench`, `loop eval`. |
| 3 | `test_model_registry.py` contract: in-memory + YAML. Unknown alias raises; role defaults. | Same suite validates P3 adapter for free. |
| 4 | `test_hardware_detector.py` contract: fake + nvidia-smi with recorded CSV; missing binary gives `gpus=()`; a failing compute query keeps the GPU with `compute_known=False` (the compute query is retried once first). | No GPU in CI. |
| 5 | `test_run_store.py` contract: memory + SQLite (`tmp_path`). Round-trip, upsert, ordering. | Schema mistakes are expensive later. |
| 6 | `test_loop_stage.py` contract over all stages with fake provider: no mutation, exactly one Iteration appended, correct name. | Guards the extension point you'll touch most. |
| 7 | Architecture: `lint-imports` in CI (domain imports nothing outward or third-party; application has no infra/entrypoints; only `bootstrap` instantiates adapters). | The anti-rot guard. |
| 8 | `test_openai_wire.py`: SSE events split across reads, `[DONE]`, error payload mid-stream, final usage/timings chunk, missing timings → `None`. | Most bug-prone code. |
| 9 | `test_residency_checks.py`: model with ttl 0/missing → WARN, two running → WARN, GPU compute process while nothing running → WARN, server down → FAIL with fix hint. | Encodes the idle policy as executable spec. |
| 10 | `test_loop_engine.py`: stops at max iterations; stops early when verdict acceptable; returns final draft; records all iterations. | Loop correctness without any LLM. |

`CodeSandbox` contract (Phase 2, dropped) would assert no network (job tries a socket → fails), timeout enforced, failures returned not raised. MCPClient is not built in Crisol (ADR-0031); its contract test would be written with the port (P4). The first test of the server is the OpenAI-client compatibility test (#44, deferred with the server; ADR-0022).

---

## 6. `pyproject.toml`

Lower bounds only; exact versions are pinned by `uv.lock` (committed). Check bounds against PyPI at `uv lock` time.

The file itself is the home: [`pyproject.toml`](../pyproject.toml). The plan no longer copies it (it went stale: line length 79, not 100; version and dependency list changed). Rules that stay here:

- Dependencies and dev tools are lower bounds only; `uv.lock` pins the exact versions.
- The distribution is `crisol-ai`; the import package and the CLI stay `crisol` (ADR-0017).
- ruff: line length 79, `E203` enforced, relative imports banned, `max-complexity = 8` (forces small functions). mypy: `strict`.
- pytest: `-m 'not slow'` by default; `pytest -m slow` overrides. Markers: `slow`, `contract`.
- import-linter contracts (§0 and CLAUDE.md): domain is stdlib only; application depends only on domain and does not import `crisol.config`; infrastructure does not import application, entrypoints, bootstrap or `crisol.config`; entrypoints reach infrastructure only through `bootstrap` (the package).

---

## 7. Runtime configuration (Linux, RTX 4060 8 GB)

Two independent layers:
- **Server layer:** one Compose file, `restart: unless-stopped`, Docker enabled at boot by systemd (`systemctl enable docker`). An idle llama-swap has **no `llama-server` process, so no CUDA context on the GPU**.
- **Model layer:** per-model `ttl` in `llama-swap.yaml`. When it expires, llama-swap **terminates** the `llama-server` process. By default llama-swap runs one model and swaps on demand. Do not configure `groups` (they allow concurrent models).

> Endpoint names, CLI flags and the in-image binary path differ between llama-swap releases. Pin the image tag, verify against that release's README, and keep all endpoint knowledge inside `LlamaSwapRuntime`.

### `deploy/runtime/compose.yaml` and `llama-swap.yaml`
The files themselves are the home: [`deploy/runtime/compose.yaml`](../deploy/runtime/compose.yaml) and [`deploy/runtime/llama-swap.yaml`](../deploy/runtime/llama-swap.yaml). The second is generated from `config/models.yaml` by `crisol model apply` (ADR-0024); do not edit it. Rules that stay here:

- The compose service uses a pinned, versioned CUDA llama-swap tag (never a floating one), `network_mode: host`, `restart: unless-stopped`, models mounted read-only, and a GPU device reservation (prerequisite: `nvidia-container-toolkit`). A reservation does not create a GPU context; only a running `llama-server` does, and `doctor` verifies that.
- Every model has a finite `ttl` (default 900); no `groups`.
- Model ids are `<family>-<size>-<quant>` in lowercase (user decision, 2026-12-14); the first chat model in `config/models.yaml` is the default.
- `--threads 6` is the i7-8700's physical cores (not its 12 hyperthreads). `--n-cpu-moe` is only a starting point; set it from `crisol bench`.
- Comments must stay outside `cmd` blocks, because text inside a YAML block scalar is passed to `llama-server` verbatim.

Specific models are deliberately left open: pick two candidates per slot and let `bench` decide. The MoE slot needs enough **system RAM** for the offloaded experts: 64 GB is sufficient (§10).

### Tuning procedure (`docs/runtime.md`)
1. For the MoE model, run `crisol bench --model <moe-model-id>` at several `--n-cpu-moe` values (edit, `docker compose restart`, re-run).
2. Pick the fastest setting that leaves ~0.8–1 GB VRAM headroom at your target context. Running at the limit causes instability.
3. Each bench row stores a fingerprint of the launch command, so results stay comparable after you change flags or hardware.
4. After a GPU upgrade, re-run the same procedure. The likely outcome is fewer CPU-offloaded experts and a larger context. The tuning file changes, the code doesn't.

### Batch and idle behavior
- `bench` and `bench eval` call `ModelRuntime.unload_all()` when they finish, so the GPU is released immediately.
- Known gap: Open WebUI sends background requests (title/tag generation) that reset the model's TTL and can load a model by themselves. Point its task model at `qwen3-8b-q4_k_m` or disable those features. Documented in `runtime.md`.

### Server unit (deferred)
The systemd user unit for `crisol server` is deferred with the server (ADR-0022); no file exists in `deploy/linux/`.

### `doctor` checks
The check table (name, what it looks at, status, fix hint) lives in one place: [runtime.md, "How `doctor` relates"](runtime.md). Rules that stay here: every check is read-only except `--deep`, which loads models; exit code 0 if no FAIL, 1 otherwise; `--json` for scripts. Checks once planned and never built (VRAM headroom, GPU visible, idle state) are not in the code.

---|---|---|---|---|
| Server reachable | llama-swap health / `/v1/models` | non-2xx or timeout 2 s | FAIL | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Default model configured | `/v1/models` vs `config` | alias missing | FAIL | Add to `llama-swap.yaml` |
| Model files present | registry + model store | a registered `file` is not in `models_dir` (subfolders are not checked) | WARN | `crisol model pull <id>`, or `crisol model remove <id> --all` |
| Models folder matches the .env | settings + compose `.env` | `CRISOL_MODELS_DIR` differs from `MODELS_DIR` (WARN "not checked" when the `.env` has none) | WARN | Set both to the same folder, then `crisol ui start` |
| TTL policy | config reader | any model with no `ttl` or `ttl: 0` | WARN | "Model never unloads; set ttl (ADR-0005)" |
| No unlisted models | llama-swap config file | any model with `unlisted: true` (v280 hides it from `/v1/models` but `/running` lists it) | WARN | Remove `unlisted`; see `docs/runtime.md` |
| Multiple running | running models | count > 1 | WARN | "Remove llama-swap groups; concurrent models block GPU idle" |
| Orphaned GPU process | nvidia-smi compute processes vs running models | GPU process exists while nothing is running; also WARN "could not tell whether a process holds the GPU" when the compute query failed and nothing runs | WARN | `crisol runtime recover` (unloads everything, then recreates the container) |
| VRAM headroom (planned, not implemented) | nvidia-smi while a model runs | free < 800 MB | WARN | Raise `--n-cpu-moe` or lower `--ctx-size` |
| GPU visible (planned, not implemented; the orphan check says "skipped: no GPU detected") | HardwareDetector | `gpus == ()` | WARN | Driver / nvidia-container-toolkit |
| Image pinned | compose `.env` | floating tag | WARN | Pin a versioned tag (ADR-0015) |
| Editor endpoint answers (commit 81) | `GET /v1/models` | no answer or not a model list (a 401 counts as an answer) | FAIL | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Editor key consistent (commit 81) | `GET /v1/models`, no key sent | 401 | FAIL | Remove `apiKeys` from the llama-swap config (crisol sends no key yet) |
| Editor models listed (commit 81) | generated config vs `/v1/models` | a generated id (presets too) is not listed | FAIL | `crisol model apply`, then check llama-swap loaded it |
| Editor tool calling advertised (commit 81) | models generated with `tool_use` | `function_calling` not advertised (key name UNVERIFIED) | WARN | Editors may not offer tools for this model; the capability key name is UNVERIFIED, so llama-swap may simply not advertise it (see `docs/editor.md`) |
| Editor context length (commit 81) | `--ctx-size` vs `context_length` | advertised below the window | FAIL | Compare with `config/models.yaml`; `crisol model apply` |
| Editor context length (commit 81) | same | not advertised | WARN | Same |
| Editor agent context (part of v0.5.0) | generated models | no tool-use entry (model or preset) reaches 40000 tokens | WARN | Add a preset, e.g. `crisol model add <id>:agent --ctx-size 40960`, then `crisol model apply` |
| Editor deep: streamed chat, tool call, /v1/completions, preset id (commits 82/83, `--deep` only) | real requests to the model | wrong status, shape or SSE framing | FAIL | Run the request by hand; `docker compose logs llama-swap` |
| Editor deep: /infill (commits 82/83, `--deep` only) | `POST /infill` | the engine says it is not supported | WARN | None needed unless you use FIM through `/infill` |
| (all checks) | `run()` is read-only, except `--deep`: it loads models, and the preset probe can swap the resident model | | | |
| Idle state (planned, not implemented) | running models + nvidia-smi | nothing running, no GPU process | PASS (info) | "GPU idle" |

Exit code: 0 if no FAIL, 1 otherwise. `--json` for scripts.

---

## 8. Anti-restart artifacts

### ADRs
The ADRs that exist are the files in `docs/adr/`; this table is a short index. ADR-0009 to 0014 and 0016 (protocols, config as data, loop as virtual models, one OpenAI client, SQLite runs, uv lockfile, Docker sandbox) were planned and never written; the first, the second and the last three belong to removed or deferred work (ADR-0022, ADR-0034), and they are dropped.
| ADR | Decision |
|---|---|
| 0001 Record architecture decisions | Every significant choice gets an ADR; superseded ADRs stay, marked superseded. |
| 0002 Clean Architecture, enforced | domain/application/infrastructure/entrypoints, rules enforced by import-linter in CI. |
| 0003 llama.cpp + llama-swap as inference runtime | Max performance on 8 GB (expert offload, KV quant); TTL process termination for true GPU idle. Ollama/router mode rejected (see top of doc). |
| 0004 Integrate Open WebUI | No custom UI; all UX via OpenAI-compatible endpoints. |
| 0005 Finite TTL, one resident model | Every model has `ttl` (default 900 s), no llama-swap groups; no request-level residency field in the domain. |
| 0006 OS-native autostart | Docker (systemd-enabled) with `restart: unless-stopped` for the runtime; systemd user unit for `server` (deferred); no custom daemon. |
| 0007 Synchronous core | Sync everywhere; async only inside adapters that need it (MCP). |
| 0008 Stdlib dataclasses in domain | Pydantic only at edges (config, HTTP). |
| 0015 Runtime stack in pinned Docker Compose | llama-swap (bundled llama-server) + Open WebUI with versioned image tags; neither is a Python dependency. |
| 0017 Project name: Crisol | Brand, repo, CLI and import package `crisol`; PyPI distribution `crisol-ai` because `crisol` is taken. Rejected: LoLLA, Forja, Fragua (taken), Yunque (Tencent YunqueAgent conflict), Navaja, Taller (taken/crowded on GitHub). |
| 0018 Development workflow | Test-first per layer (§11); Claude writes tests and code, Adrian reviews tests before code; one behavior per commit; `make check` gates every commit and CI. |
| 0019 Unload of an unknown model raises | `ModelRuntime.unload` raises for a model that is not loaded (docs/adr/0019). |
| 0020 Configured model `cmd` | A configured model carries its launch command (docs/adr/0020). |
| 0021 Reasoning text and the thinking switch | Reasoning text is kept apart from the answer; thinking is a per-request switch (docs/adr/0021). |
| 0022 Defer the reflection loop and the server | Phase 2 and the server wait for a measured value; Phase 3 without them ships as v0.3.0. Partly superseded by 0034 (the loop). |
| 0023 Onboarding goal: setup time excluding downloads | The arbitrary 15 minutes depended on network speed; downloads are reported, not capped (user decision, 2026-12-14). |
| 0024 Generated llama-swap config | `config/models.yaml` is the single source of truth; `deploy/runtime/llama-swap.yaml` is generated (atomic write, validated with `-validate`, no ruamel.yaml); compose mounts the config's parent directory (rename trap). |
| 0025 ModelStore port | File download/remove is a port separate from `ModelRuntime`, with a fake and a contract test (plan deviation: §3 lacked it). |
| 0026 Plain HTTP download, optional `crisol[hf]` | Default `http` over httpx (HEAD for SHA-256, ranged resume); `huggingface_hub` only as an explicit optional extra, lazy import, no automatic fallback. |
| 0027 Presets | Named flag sets per model = extra llama-swap entries on the same GGUF, id `<family>-<size>-<quant>[:<preset>]`; routing of `:` ids untested. |
| 0028 Runtime commands | `crisol runtime status` and `unload [--all]`; no `restart` because llama-swap reloads on config change. |
| 0029 Localhost only, client-server kept open | llama-swap stays on loopback with no API key; Phase 5 adds no server or auth, reads `base_url` and leaves room for an `api_key` secret and `apiKeys`; what a remote bind needs is listed; Phase 8 is its placeholder. |
| 0030 Editor integration port | `EditorIntegration` port: generate and write the Continue and Copilot Chat configuration (docs/adr/0030). |
| 0031 Web automation lives outside Crisol | Screen and DOM automation is a separate project (docs/adr/0031). |
| 0032 Bench CSV schema and VRAM method | The `bench.csv` columns and how VRAM is measured (docs/adr/0032). |
| 0033 Default model chosen from data | The default model comes from measurements (docs/adr/0033). |
| 0034 Drop the reflection loop | Phase 2 (commits 28-40) is dropped; supersedes the loop part of ADR-0022. |
| 0035 Tuning by designed experiments | Two-level factorial designs with center points and replicates, stdlib only, CLI only, server settings only in V1; the best point maximizes one response within limits and must pass a confirmation and a quality guard before a preset is written. |
| 0036 Performance measurement | Phase 10: how time is measured, `crisol perf`, `perf.csv` (docs/adr/0036). |
| 0037 bootstrap as a package | `bootstrap.py` becomes the `bootstrap` package with a lazy facade (docs/adr/0037). |
| 0038 Model router on the client | Phase 12: a rule function chooses the model, sticky, no proxy (docs/adr/0038). |
| 0039 CPU backend as an opt-in (Accepted) | A `backend` setting (`cuda` default, `cpu` opt-in, Vulkan later); the fake provider stays the default; the CPU backend is never an automatic fallback (docs/adr/0039). |
| 0040 Faster evals (Accepted) | A fixed stratified sample (`--quick`), no-think, early stop against a reference by an exact count rule, reuse of unchanged results; parallel requests and shorter prompts rejected (docs/adr/0040). |
| 0041 Read the licence before a pull (Accepted) | `ModelStore.licence` reads the `license:` tag of the card; `crisol model pull` shows it, warns for a licence not checked in `docs/licenses.md`, asks to continue (`--yes` skips); an unreadable card is "licence unknown" (docs/adr/0041). |
| Later | Unsloth in an isolated env (P4); screen-automation safety model and DOM automation before pixels (separate web-testing project, ADR-0031). |

### Definition-of-Done template (`docs/dod.md`, copied into each phase's release PR)
```markdown
## Phase N DoD — vX.Y.Z
- [ ] All unit + contract tests pass; `pytest -m slow` passes locally against real llama-swap
- [ ] CI green (ruff, mypy --strict, lint-imports, tests)
- [ ] Every new port has a contract test; every new adapter passes it
- [ ] `doctor` covers every new component (or backlog entry explains why not)
- [ ] Demo command exists and is in README: `crisol …`
- [ ] ADR(s) written for each significant decision in this phase
- [ ] docs/architecture.md updated (diagram + "how to add X" if a new extension point)
- [ ] CHANGELOG updated; version bumped; tag pushed
- [ ] Deferred ideas recorded in docs/backlog.md with one-line rationale
- [ ] Onboarding timed on a clean machine from the README alone; setup excluding downloads: ___ min (must be < 2); downloads reported, not capped; total recorded in the README (ADR-0023)
- [ ] No TODOs without a backlog link
```

### README outline (onboarding; goal in ADR-0023)
1. **One-line description + demo GIF** (chat in Open WebUI on llama-swap)
2. **What it does / what it deliberately doesn't** (3 bullets each; links to ADR-0004/0005)
3. **Requirements:** Linux, NVIDIA GPU + driver, Docker + nvidia-container-toolkit, uv, RAM/disk per model table
4. **Quickstart (timed steps):**
   1. Install Docker + nvidia-container-toolkit (if missing) — 3 min
   2. `git clone … && uv sync` — 2 min
   3. `cp config/crisol.example.yaml ~/.config/crisol/config.yaml` — 1 min
   4. Download the default GGUF into `MODELS_DIR`, `docker compose -f deploy/runtime/compose.yaml up -d` — ~5 min (network-bound)
   5. **`uv run crisol doctor`** → expected green output shown verbatim — 1 min
   6. `uv run crisol chat` — 1 min
   7. `uv run crisol ui start` → open browser (Open WebUI on llama-swap; `crisol server` is deferred) — 2 min
5. **No GPU? Try it anyway:** `--provider fake`
6. **Usage:** chat, ui (loop run/eval and server are deferred, ADR-0022)
7. **GPU idle policy:** short explanation + link to `docs/runtime.md`
8. **Architecture:** diagram + link; **Extending:** links to each "how to add X"
9. **Development:** `uv run pytest`, `-m slow`, CI, commit conventions
10. **Troubleshooting:** each `doctor` FAIL/WARN → fix
11. **Roadmap & backlog**, **Changelog**, **License**

### `docs/architecture.md` "how to add a new X" sections
New provider · new loop stage · new stop policy · new model (registry entry) · new doctor check · new CLI command · new MCP tool (not in Crisol, ADR-0031). Each one: files to touch, contract test to pass, bootstrap line to add, DoD items.

---

## 9. Three over-engineering risks

The general rule behind these risks (keep Crisol lean; ask "does this belong in Crisol?" before planning a feature) is in ADR-0031.

**1. Custom UI creep.** It starts as "Open WebUI doesn't show loop iterations nicely" and ends with a React app.
- Mitigation: loop internals render as markdown `<details>` in the streamed response. Anything more goes to the backlog with a rationale.
- Guard: CI fails if `*.html`, `*.js`, `*.ts(x)` or `*.css` appear under `src/`.
- Tripwire: if you want a UI feature, first check whether Open WebUI Functions/Pipelines or a markdown rendering trick covers it. Record the answer in the backlog.

**2. Custom fine-tune pipeline.** It starts as "just a small training loop" and ends with data loaders, schedulers, a hyperparameter UI, and a torch/CUDA dependency conflict that breaks your main environment.
- Mitigation: Phase 4 owns only (a) dataset JSONL schema + validator, (b) a `finetune` command that runs a **pinned Unsloth script in its own env/container** (Unsloth/torch are never dependencies of `crisol`), and (c) registering the output (merged GGUF or LoRA GGUF → new entry in `llama-swap.yaml` (`--lora` for adapters) → registry entry).
- Guard: `import-linter` forbids `torch`, `transformers`, `unsloth` anywhere in `crisol`.

**3. Fully general screen agent.** It starts as "fill one field" and ends with a planner, vision grounding, arbitrary clicks, and a tool that can submit forms or delete data in the app under test with wrong values.
- Mitigation: this applies to the separate web-testing project if it is built (ADR-0031), not to Crisol. Its scope is one app, one form, the `fill_field(selector, value)` tool only, via Playwright MCP (DOM/accessibility tree). **An irreversible action (submit, delete, pay) is never automated: a human approves it, and personal or test data stays local and out of the repository.** All tools default to `destructive=True` unless allowlisted. Every call passes through `GuardedMCPClient` (allowlist → approval → audit), and `bootstrap` is the only place an `MCPClient` is built, so unguarded use can't happen by accident.
- Guard: a contract test asserts `bootstrap` returns a `GuardedMCPClient`. The audit log is append-only JSONL.

---

## 10. Hardware profile (all questions resolved)

| Part | Spec | Consequence |
|---|---|---|
| GPU | RTX 4060 8 GB (PCIe 4.0 x8 card) | Dense ~8B fully in VRAM; MoE ~30B-A3B with experts offloaded. |
| CPU | i7-8700, 6C/12T | `--threads 6`. CPU-side expert compute is the decode bottleneck for the MoE slot. |
| RAM | 64 GB DDR4 (platform max) | MoE slot is viable: ~18–20 GB of offloaded weights leaves ample headroom. RAM is not the constraint; RAM **bandwidth** is. |
| Platform | 8th-gen Intel → PCIe 3.0 | The 4060 runs at PCIe 3.0 x8 (~8 GB/s). This mostly hurts **prompt processing** for offloaded MoE (weights copied to GPU for large batches). Decode is bound by RAM bandwidth. |

Expectations (inference, to be confirmed by `bench`): MoE decode below the published 8 GB numbers, which mostly come from newer CPUs and faster RAM; long-prompt ingestion noticeably slower than dense models. Dense-in-VRAM stays the fastest interactive option.

**Upgrade guidance:** the weak links are CPU, RAM bandwidth and PCIe 3.0, all of which only matter when weights spill out of VRAM. So the upgrade that pays off on this platform is **more VRAM** (16 GB+), which lets mid-size models run fully on the GPU, not a faster GPU with 8 GB. Decide with `bench` data: if your daily driver is the offloaded MoE and prompt ingestion is the pain point, VRAM is the fix.

---

## 11. Development workflow (ADR-0018)

### Loop per layer
| Layer | Loop | Why |
|---|---|---|
| Domain and application (entities, LoopEngine, StopPolicy, use cases) | Strict TDD: red → green → refactor | Pure Python, no I/O, millisecond tests. This is where test-driven design pressure pays off most. |
| Ports | Contract test written first, run against the fake and every real adapter | Guarantees the fake behaves like the real thing, which is what makes GPU-free unit tests trustworthy. |
| Adapters (llama-swap, nvidia-smi, Docker sandbox) | Spike, delete, then test-first with `respx` or recorded fixtures | You can't TDD an API you don't understand yet. Spikes live on a throwaway branch and are never merged. |
| Real GPU and model | A few `slow` smoke tests, run by hand | Never in CI. They answer "does it work on this machine", nothing more. |
| Model quality (prompts, loop behavior) | Eval harness (`crisol bench eval`), not unit tests | LLM output is nondeterministic. A prompt change is an improvement only if the eval pass rate goes up. Unit tests never assert on model-generated content. |

### Roles
- **Claude** writes the tests and the implementation for each commit.
- **Adrian** reviews every change, in this order:
  1. **Tests first.** They are the specification. Check that each test name states one behavior, that the behavior is the one you want, and that you could explain why it exists in an interview. If a test is wrong or missing, stop here; the code doesn't matter yet.
  2. **Then the code.** Check it against the tests, the dependency rule and §9's over-engineering risks.
- Risk of this split: you review a design you didn't drive, and review fatigue lets weak tests through. Mitigations: commits stay small (one behavior each), each PR description lists the behaviors added in plain language, and any test you can't explain is rewritten or removed before merge.

### Mechanics
1. One commit = one behavior: failing test + implementation + refactor, as a single conventional commit.
2. `make check` = `ruff check`, `ruff format --check`, `mypy --strict`, `lint-imports`, `pytest` (not slow). Run before every commit; CI runs the same target. Pre-commit runs ruff only, to stay fast.
3. Short-lived branches, one PR per feature slice, squash-merge with CI green. The PR history documents the process for reviewers of the portfolio.
4. A phase ends when its DoD checklist (§8) passes, not when the code runs.
5. Working environment: local clone opened in VS Code; Claude Code runs in the integrated terminal on the same checkout, so tests, `make check` and commits happen in one place.

---

## Backlog seeds (`docs/backlog.md`)
- Windows/macOS deploy artifacts: single target machine is Linux.
- llama-server router mode instead of llama-swap: revisit when idle processes fully release the GPU.
- Automatic flag sweeps / auto-tune: needs `bench` data first (capability 8).
- LocalDeploy: reference for hardware-aware recommendation UX in Phase 4.
- AMD/Intel GPU detection: no such hardware yet.
- Pixel-level desktop automation: DOM automation covers the web-UI-testing use case first.
- `doctor` check that compose YAML `cmd` blocks contain no `#` (comment leak into launch args).
