# Crisol — Architecture & Delivery Plan (v2.2, approved)

> Status: **approved 2026-12-08 (v2.2)**. Hardware profile in §10, development workflow in §11.
> Progress: the status of each phase is in its section in §4 and in `CHANGELOG.md` and the git tags (current release v0.8.1). Phase 2 (the reflection loop) is dropped (ADR-0034); the server (commits 42-46) stays deferred (ADR-0022). Released phases 4, 5, 6 and 10 are archived under `docs/research/plan-phase-N.md`.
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
| P3 | `psutil` hardware detector | psutil does CPU/RAM only, **not GPU**. | `nvidia-smi --query-gpu … --format=csv` via subprocess (zero deps, degrades gracefully). psutil only for RAM. AMD (`rocm-smi`) → backlog. |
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

## 1. Salvage audit checklist (timebox: 60 min, output: `docs/salvage.md`)

**Rule:** a rewrite must be justified by this table, not by feel.

**A. Inventory (10 min)**
- [ ] `git log --stat` / file tree: list every file with LOC and last-modified date.
- [ ] Tag each file: `prompt` · `config` (Modelfile, compose, env) · `algorithm` · `glue/IO` · `UI` · `script` · `notes`.
- [ ] Note the runtime it assumes (llama.cpp server? flags? quantization? context size?).

**B. Does it run? (10 min, hard stop)**
- [ ] Try the documented start path. Record: works / works with fixes (list them) / broken.
- [ ] If broken after 10 min, stop. "Broken" is a valid finding.

**C. Score each non-trivial module (25 min).** One row per module:

| Module | Pure? (no I/O) | Tests? | Clear inputs/outputs? | Coupled to runtime/UI? | I understand it in <5 min? | Verdict |
|---|---|---|---|---|---|---|

Verdict rules:
- **KEEP as data** (copy verbatim into `config/`): prompts, system messages, Modelfiles, sampling params that worked, docker-compose for Open WebUI, benchmark notes, model choices (e.g. which Qwen3 quant fit your VRAM).
- **PORT** (rewrite behind a port, with a characterization test written *first* from the old behavior): any algorithm that is pure or nearly pure with a clear contract (prompt assembly, output parsing, critique scoring, chunking).
- **DISCARD**: glue code, custom daemons, ad-hoc UI, anything where "I understand it in <5 min" = no **and** tests = no.

**D. Root-cause the rot (10 min). This is the most valuable part.**
- [ ] For each pain point ("couldn't change X without breaking Y"), write one line: *what coupling caused it*.
- [ ] Map each cause to the ADR/guard in this plan that prevents it. If none prevents it, add a guard or ADR.

**E. Decide (5 min)**
- [ ] Count KEEP/PORT/DISCARD. Write a 3-line decision in `docs/salvage.md`. Port items become Phase 0–2 tasks.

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
│   ├── salvage.md                      [P0] audit output
│   ├── dod.md                          [P0] Definition-of-Done template
│   └── adr/0000-template.md …          [P0+]
├── (deferred, no files yet: the OpenAI-compatible server, ADR-0022; dropped: the reflection loop, ADR-0034)
├── src/crisol/
│   ├── __init__.py                     [P0] __version__
│   ├── bootstrap.py                    [P0] composition root: the only module that instantiates adapters
│   ├── domain/                         (stdlib only; imports nothing from crisol outside domain)
│   │   ├── __init__.py                 [P0] public API: re-exports entities + ports (__all__ = stability surface)
│   │   ├── chat.py                     [P0] Role, Message, GenerationOptions, ChatRequest, ChatChunk, ChatResult, Usage, Timings
│   │   ├── models.py                   [P0] ModelSpec, ModelRole, RunningModel, ConfiguredModel (as shipped in v0.2.0)
│   │   ├── hardware.py                 [P1] GpuInfo, HardwareProfile
│   │   ├── bench.py                    [P1] BenchCase, BenchResult
│   │   ├── errors.py                   [P0] ProviderUnavailable, ModelNotFound, ProviderError, InvalidRequest, NoModelForRole, ModelConfigError (as shipped in v0.2.0)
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

Note (2026-12-19): the 5b tool entities and the MCP guard below are reference only. 5b moved out of Crisol (ADR-0031); the safety model applies to the separate web-testing project if it is built.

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
        compute_processes: tuple[str, ...])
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
    """Since 0.2. Invariants: never raises on missing tools/drivers. It returns gpus=() instead.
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

### Phase 5b: moved out of Crisol — DEFERRED (2026-12-19)

Status: nothing is built in Crisol. The draft commits 91-112 and ADR-0031..0034 are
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

Status: **approved 2026-12-19, built on branch `phase-7` (2026-12-20); the pull request is open, not merged, and `v0.7.0` is not tagged.** The user's decisions below were answered on
2026-12-19; the open questions at the end were all accepted as recommended (see "Open
questions", accepted). Research:
[`docs/research/phase-7-parameters.md`](research/phase-7-parameters.md) (inputs and
outputs) and
[`docs/research/phase-7-experiment-design.md`](research/phase-7-experiment-design.md)
(experiment design). Decision record: [ADR-0035](adr/0035-tuning-by-designed-experiments.md).

#### Goal

Find the best server settings of a model for a stated job, by measurement, with few runs.
The user writes an experiment file that names the model, the task, the settings to vary,
the responses to measure, ONE response to maximize (or minimize) and limits on the others
(for example: maximize generation tokens/s with VRAM under 7000 MiB and GPU temperature
under 80 C). Crisol plans a small designed experiment (two-level factorial design with
center points and replicates, from Six Sigma DoE), runs it in short resumable sittings,
analyses it, proposes the best point, confirms it by measurement, checks that quality did
not drop, and only then writes a preset. Everything is a CLI (`crisol tune`); there is no
web UI.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** a local AI platform whose settings are chosen by measurement, not by
  guess (Phase 6 chose the default model from data; Phase 7 chooses the settings).
- **Use case or feature:** a platform feature. It tunes Crisol's own models through its own
  config and endpoint and needs nothing from another project.
- **Smallest capability:** one experiment file, one design, one results CSV, one analysis,
  one chosen point, one preset. No search algorithm, no model of curvature (response
  surfaces), no weighted score.
- **Existing tools considered:** `llama-bench` (different harness, not through the real
  endpoint, kept as a manual cross-check), `pyDOE3`, `statsmodels`, `numpy`, `scipy`
  (rejected: new dependencies for about 400 lines of arithmetic; see ADR-0035).
- **Spikes needed (not done yet, they need the user's GPU and are listed under
  "Spikes"):** S1 cost of changing settings per run, S2 sampling nvidia-smi between stream
  chunks, S3 which of two repeated flags wins, S4 the flags of the pinned build, S5 the KV
  formula against the load log, S6 run-to-run noise with the real settings applier.
- **Definition of done:** below ("Phase 7 DoD").
- **What would make us cut it:** if S6 shows noise so large that no effect under about 5
  percent is visible in a 20-minute block, report that and stop after the measure and
  repeatability pieces; if a setting cannot be applied without root or a container restart,
  that factor is dropped, not worked around; if any piece needs a dependency, stop and ask.

#### How we measure (decided by the user, 2026-12-19)

- The PC is the user's personal machine, so tuning uses FAST runs only. Nothing long runs
  unless the user schedules it; every `tune run` says how long it will take and asks first.
- A block is one sitting of about 20 minutes. A stopped job resumes where it stopped.
- The quality guard uses the fast mode: `crisol bench eval --no-think --limit 20` (about 20
  minutes for three entries), compared with `crisol bench eval compare` on the same items
  against the unchanged setting. It counts as a loss only when the sign test says so;
  otherwise the report says "no loss seen" and that 20 items only catch big drops.
- A short-run result is a hint, never proof, and every table shows its range.

#### Decisions (user, 2026-12-19)

1. **V1 tunes SERVER settings only.** Context size, KV cache type (k and v), batch and
   ubatch size, `--n-gpu-layers`, flash attention, and any raw `llama-server` flag that a
   preset can carry through its `flags` or `context_length`. The factor list is general (a
   factor is a name, a way to turn each level into flags, and its levels), so a future flag
   or model needs no code. Only the lightest model (`qwen3-1.7b-q8_0`) is used for now; the
   design works for any model. Sampling settings (temperature, top_p, ...) are a LATER
   version with their own design, because quality is too noisy at 20 items.
2. **Outputs.** The user picks one or several per experiment from the catalog: generation
   tokens/s, prompt tokens/s, time to first token, load time, VRAM used, VRAM free, the
   estimated KV cache and the extra context tokens that still fit (computed from the GGUF
   header and the context, not measured), GPU power (W), GPU temperature, GPU clocks and
   throttle share, and energy per token (J/token). GPU readings come from polling
   `nvidia-smi` (no sudo) while the model generates.
3. **Choosing the best.** "Maximize (or minimize) ONE response subject to limits on the
   others." A Pareto listing of the measured runs is the secondary view. A weighted
   desirability score is OUT of V1 (it hides weights).
4. **Quality guard.** A candidate is accepted only if the paired sign test shows no loss
   against the unchanged setting on the same items.
5. **Experiment design** (Six Sigma DoE): two-level full or half-fraction factorial with
   center points and replicates, randomized run order inside blocks, a block is one sitting
   so a run can stop and resume, a repeatability check first, a warmup run discarded, a GPU
   cooldown wait, and the start temperature and throttle state recorded per run.
6. **CLI only, fast runs only, no web UI.** The experiment file names the task and its
   guard, so the user can optimize "for one or several parameters" and "for a task".
7. **Standard library only** for design generation, effects, regression and residuals. No
   numpy, scipy or pyDOE3. If something truly needs a dependency, the work stops and asks.
8. **Power limit and clock locks need root: out of scope.** Power and temperature are
   outputs only. If the user sets a power limit by hand, the run record keeps the value it
   found as a condition.

#### What the design rules out (from the research)

- Factors with no effect on this machine are allowed but wasted: `--threads` with all
  layers on the GPU. `tune plan` warns when a factor is a known no-op for the setup.
- Settings that cannot all be true at once are caught before any run (`ubatch` above
  `batch`, a quantized V cache with flash attention off, a corner whose estimated VRAM does
  not fit the card). The user shrinks the range; Crisol never imputes a missing response.
- A categorical factor has no center. Center points take the numeric midpoints; the
  categorical levels cycle through the center points in design order, and the report says
  the curvature test is approximate when a categorical factor exists.
- Aliasing is printed: every effect of a half-fraction carries the label of what it is mixed
  with, and the design's resolution is shown in `tune plan`.

#### How a setting reaches the server (V1 decision)

`tune run` writes ONE scratch preset, `<model>:tune`, through the existing model edit code
(`model_edit`, flags and `context_length`), lets llama-swap reload its config (it does by
itself, ADR-0028), and runs the model under that id. The scratch preset is removed when the
experiment ends and checked for at the next start, so a crash leaves at most one named
preset that `tune plan` reports. `config/models.yaml` is otherwise untouched; the real
preset is written only by `tune apply`. Alternative not chosen: a throwaway llama-swap on
another port (isolated but needs a second config, a container and an adapter; decision in
the open questions). Whether a repeated flag in a preset overrides the base flag is
UNVERIFIED (spike S3); until it is known, a factor on a flag that `shared.base` already
sets edits the base value in the scratch entry instead of repeating it.

#### The experiment file (`config/tune/<name>.yaml`, or any path)

```yaml
name: ctx-kv-batch-1p7b
model: qwen3-1.7b-q8_0
task: chat
seed: 20261219
factors:
  - {name: ctx, kind: numeric, key: context_length, low: 2048, high: 8192, scale: log}
  - {name: batch, kind: numeric, flag: --batch-size, low: 256, high: 2048, scale: log}
  - name: kv_type
    kind: categorical
    levels:
      f16: ["--cache-type-k f16", "--cache-type-v f16"]
      q8_0: ["--cache-type-k q8_0", "--cache-type-v q8_0"]
responses: [gen_tps, vram_used_mb, power_w, gpu_temp_c, energy_j_per_token]
objective:
  maximize: gen_tps
  limits: {vram_used_mb: "<= 7000", gpu_temp_c: "<= 80"}
design: {type: full, center_points: 2, replicates: 2, block: replicate}
measurement:
  case: long          # a case of config/bench/prompts.yaml
  max_tokens: 512     # long enough for several samples
  requests: 3
  warmup_requests: 1
  sample_every_s: 0.25
  cooldown: {gpu_temp_c: 55, timeout_s: 120}
  abort_if_foreign_gpu_mb_over: 300
  block_minutes: 20
guard:
  eval: ifeval        # set for `bench eval`; items fixed at 20, --no-think
  test: sign
```

A level may set several flags (linked flags). `key: context_length` sets the preset's
context. `baseline` defaults to the model's current settings. `design.type` is `full` or
`fraction` (a generator table picks the standard fraction, or the file lists generators).
Unknown keys are refused with the field named.

#### Choose-the-best rule (what `tune choose` does)

1. Fit a straight-line model per response from the coded factor levels plus a block term:
   the main effects and the two-factor interactions that the design can separate. Terms
   below the noise bar (|t| under 2, from the pure error of the replicates and center
   points) are dropped, except main effects of kept interactions.
2. Candidate points are all corners of the factor box that pass the validity checks and fit
   the card.
3. Keep candidates whose PREDICTED response meets every limit. A candidate whose interval
   crosses a limit is marked "tight".
4. The best candidate has the best predicted objective. If its gain over the baseline is
   below the noise bar, the answer is "no distinguishable gain, keep the current setting".
   Ties go to the candidate that changes the fewest factors from the baseline.
5. Warn when curvature is detected, when the best point sits on the edge of the range, or
   when residuals trend with run order (thermal drift).
6. `tune confirm` then runs the best point three times beside the baseline in one block.
   It passes only if the measured values are inside the prediction interval, meet the
   limits, beat the baseline by more than the noise bar, and the quality guard shows no
   loss. Only then may `tune apply` write the preset.
7. The Pareto listing is built from measured means only, flagged "measured, not modeled".

#### Commands

| Command | What it does |
|---|---|
| `crisol tune plan FILE` | Validates the file and prints the design: runs, blocks, resolution, aliasing, invalid corners, time estimate. Runs nothing. |
| `crisol tune noise FILE` | Repeatability run: the baseline several times with a restart each, prints the spread and the smallest effect the design can see. |
| `crisol tune run FILE [--block N] [--max-minutes M] [--yes]` | Runs one block, in order, resuming where it stopped. Asks first and says the GPU must be free. |
| `crisol tune report FILE` | Effects with aliases, interactions, curvature, residuals against run order, per response. |
| `crisol tune choose FILE` | Applies the rule above; prints the best point, the limits, the Pareto listing. Writes nothing. |
| `crisol tune confirm FILE` | Runs the best point three times and the baseline in one block, then the quality guard. |
| `crisol tune apply FILE --name NAME` | After a passing confirmation, writes the preset `<model>:NAME`; never overwrites. |

Results live under `~/.local/share/crisol/tune/<name>-<hash8>/` (`runs.csv`,
`samples.csv`, `applied.csv`); the hash is of the file contents, so changing the design
starts a new folder instead of mixing rows.

#### Files (new unless marked)

- `src/crisol/domain/tuning.py` (entities), `domain/tuning_runs.py` (records), the
  `GpuSensor` port in `domain/ports.py` (modified).
- `src/crisol/application/tuning/`: `design.py`, `fractions.py`, `decode.py`, `checks.py`
  (design); `effects.py`, `fit.py`, `error.py`, `residuals.py`, `repeatability.py`
  (analysis); `predict.py`, `choose.py`, `measured.py`, `verdict.py` (choose);
  `energy.py`, `kv_estimate.py` (derived outputs; `free_vram.py` was dropped as unused in Phase 9); `store.py`,
  `resume.py`, `samples.py` (run store); `scratch_preset.py`, `named_preset.py`; `measure.py`,
  `start_state.py`, `run_one.py`, `block_runner.py`, `noise_run.py` (runner);
  `plan_service.py`, `report_service.py`, `choose_service.py`; `confirm.py`,
  `apply_gate.py`; `tools.py` (the callables the CLI uses).
- `src/crisol/config/experiment_file.py`, `config/tune/ctx-kv-batch.yaml`.
- `src/crisol/infrastructure/sensors/nvidia_smi_sensor.py`,
  `infrastructure/fakes/gpu_sensor.py`.
- `src/crisol/entrypoints/cli/tune.py` and `tune_plan.py`, `tune_run.py`,
  `tune_noise.py`, `tune_report.py`, `tune_choose.py`, `tune_confirm.py`,
  `tune_apply.py`.
- Tests under `tests/unit/...` mirroring those, plus `tests/contracts/sensor_harness.py`
  and `tests/contracts/test_gpu_sensor.py`.
- Modified only by foundation or integration: `domain/ports.py`, `bootstrap.py`,
  `infrastructure/fakes/__init__.py`, `entrypoints/cli/main.py` and `tests/contracts/harness.py`. Modified only by release: `CHANGELOG.md`,
  `README.md`, `docs/architecture.md`, `docs/runtime.md`, `docs/backlog.md`, version.

#### The new port: `GpuSensor` (first used here)

One read of the GPU's live state: power, temperature, SM and memory clocks, utilization,
throttle reasons, memory used and total. Invariants: never raises for a missing tool or
driver (returns `None`), a read takes under 1 second, values are non-negative, and a read
is read-only. It is separate from `HardwareDetector` (which describes the machine once);
`HardwareDetector` is untouched. Fake: `FakeGpuSensor` (scripted samples). Real adapter:
`NvidiaSmiSensor`, one `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` call
per read. Since: 0.7. Contract test over both, in `tests/contracts/test_gpu_sensor.py`.

Sampling is done in the same thread: the measurement reads the sensor between stream
chunks whenever `sample_every_s` has passed, and tags each sample "prefill" (before the
first text) or "decode". No thread is added (the sync rule). Spike S2 checks that this does
not change the server's reported speed.

#### Pieces for parallel build

One foundation commit set, then eight pieces with non-overlapping files in wave 1 (A B C S
D L R P), then three pieces in wave 2 (M V Y), then the four CLI pieces (K1-K4), then
integration, then release. The commit numbers below do not change; only the build order
does (user decision, 2026-12-19). Each piece is
built by one coder in its own git worktree off the branch `phase-7` after the foundation
is merged; pieces are merged into `phase-7` with `git merge --no-ff` (as in Phase 6 Step 2).
A piece touches ONLY the files listed for it. `bootstrap.py`, `CHANGELOG.md`,
`tests/contracts/harness.py`, `infrastructure/fakes/__init__.py`, `entrypoints/cli/main.py`
and every `__init__.py` belong to the foundation (empty packages, created once) or to
integration. A piece imports fakes by module path, never from the registry.

| Piece | Commits | Files (owned) | Depends on | Can run with |
|---|---|---|---|---|
| F Foundation | 112-117 | `domain/tuning.py`, `domain/tuning_runs.py`, `domain/ports.py` (GpuSensor), `application/tuning/tools.py`, all new `__init__.py`, `tests/unit/domain/test_tuning*.py` | none | nothing (first) |
| A Design | 118-122 | `application/tuning/{design,fractions,decode,checks}.py`, `tests/unit/application/tuning/test_design*.py`, `test_fractions.py`, `test_decode.py`, `test_checks.py` | F | B, C, S, D, L, R, P |
| B Analysis | 123-127 | `application/tuning/{effects,fit,error,residuals,repeatability}.py` and their tests | F | A, C, S, D, L, R, P |
| C Choose | 128-131 | `application/tuning/{predict,choose,measured,verdict}.py` and their tests | F | A, B, S, D, L, R, P |
| S Sensors | 132-133 | `infrastructure/sensors/nvidia_smi_sensor.py`, `infrastructure/fakes/gpu_sensor.py`, `tests/contracts/{sensor_harness,test_gpu_sensor}.py`, `tests/unit/infrastructure/test_nvidia_smi_sensor.py` | F | A, B, C, D, L, R, P |
| D Derived outputs | 134-136 | `application/tuning/{energy,kv_estimate}.py` and their tests (`free_vram.py` dropped as unused in Phase 9) | F | A, B, C, S, L, R, P |
| L Loader | 137-140 | `config/experiment_file.py`, `config/tune/ctx-kv-batch.yaml`, `tests/unit/config/test_experiment_file.py` | F | A, B, C, S, D, R, P |
| R Run store | 141-145 | `application/tuning/{store,resume,samples}.py` and their tests | F | A, B, C, S, D, L, P |
| P Presets | 146-148 | `application/tuning/{scratch_preset,named_preset}.py` and their tests (uses `model_edit`, read only) | F | A, B, C, S, D, L, R |
| K1 CLI plan | 149-150 | `entrypoints/cli/tune_plan.py`, `tests/unit/entrypoints/cli/test_tune_plan.py` | F (tools types, fake tools by hand); built after wave 2 | other K pieces |
| K2 CLI run and noise | 151-153 | `entrypoints/cli/{tune_run,tune_noise}.py` and their tests | F; built after wave 2 | other K pieces |
| K3 CLI report and choose | 154-156 | `entrypoints/cli/{tune_report,tune_choose}.py` and their tests | F; built after wave 2 | other K pieces |
| K4 CLI confirm and apply | 157-158 | `entrypoints/cli/{tune_confirm,tune_apply}.py` and their tests | F; built after wave 2 | other K pieces |
| M Runner | 159-163 | `application/tuning/{measure,start_state,run_one,block_runner,noise_run}.py` and their tests | A, D, R, P, S (fake), spikes S1, S2 | V, Y |
| V Services | 164-166 | `application/tuning/{plan_service,report_service,choose_service}.py` and their tests | A, B, C, L, R | M, Y |
| Y Confirm and apply | 167-169 | `application/tuning/{confirm,apply_gate}.py` and their tests | A, C, P, R | M, V |
| I Integration | 170-173 | `bootstrap.py`, `infrastructure/fakes/__init__.py`, `entrypoints/cli/{main,tune}.py`, `tests/unit/test_bootstrap.py`, `tests/integration/test_tune_flow.py` | every piece | nothing |
| Z Release | 174-175 | `README.md`, `docs/*`, `CHANGELOG.md`, `pyproject.toml`, `src/crisol/__init__.py` | I | nothing |

Dependency graph: `F` then wave 1 (`A B C S D L R P`, all parallel) then wave 2 (`M V Y`,
parallel; `M` also waits for spikes S1 and S2) then the CLI pieces (`K1 K2 K3 K4`, parallel,
built after wave 2 and just before `I`) then `I` then `Z`. The practical number of coders is
four to six, with the small pieces (S, D, L, P) given to whoever finishes first.

Reviews (user decision, 2026-12-19): `crisol-reviewer`, `docs-auditor`, the walkthrough and
the checkpoint reports run ONCE, at the end of the branch. Between waves the coordinator
runs `make check`, `make mutate` on the changed modules and the `mutation-checker` agent on
the merged branch.

#### Spikes (on the user's GPU, free, one sitting; docs-only commits, unnumbered)

Recorded in `docs/research/phase-7-spikes.md` before `M` merges. None of them is a
precondition for wave 1.

- **S1** Cost of one setting change with the scratch preset: seconds from `model set` to the
  first token, and whether the config reloads without a restart. Cut: if over 60 s for
  the 1.7B, the block holds fewer runs and the plan says so.
- **S2** One nvidia-smi read between stream chunks every 0.25 s: its own duration, and
  whether the server-reported tokens/s changes with and without it (20 reads each).
- **S3** Which of two repeated flags wins in this llama-server (b13119).
- **S4** The flag names and defaults of b13119 (`--help` inside the container), for the
  factor examples and the invalid-pair table.
- **S5** The KV formula against the "KV buffer size" load log line for three contexts.
- **S6** Noise: the baseline five times with a restart each, with the real applier;
  gives the CV and the smallest visible effect.

#### Commits (numbering continues after 111; 112 and up are free)

Each commit is one behavior, test first. The only port is `GpuSensor` (contract test in
commits 132-133). Titles are proposals.

*F Foundation:*

112. `chore(tuning): empty packages so parallel pieces never share an __init__`
113. `feat(domain): tuning entities (factor, level, response, design, objective, limit, guard)`
114. `feat(domain): response catalog with unit, default goal, source and noise class`
115. `feat(domain): planned run, run record, sensor sample and fitted model records`
116. `feat(domain): GpuSensor port`
117. `feat(application): tune tool bundle (the callables the CLI calls)`

*A Design:*

118. `feat(tuning): coded full factorial with replicates and center points`
119. `feat(tuning): half-fraction designs with their resolution and alias labels`
120. `feat(tuning): blocks by replicate and seeded randomization inside a block`
121. `feat(tuning): decode coded runs into flags and context (log scale, linked flags)`
122. `feat(tuning): design checks (invalid pairs, run count, time estimate)`

*B Analysis:*

123. `feat(tuning): main and two-factor effects with alias labels`
124. `feat(tuning): least squares fit with a block term, stdlib only`
125. `feat(tuning): pure error, t ratios from a table and a curvature test`
126. `feat(tuning): residuals against run order with a drift flag`
127. `feat(tuning): repeatability statistics and the smallest visible effect`

*C Choose:*

128. `feat(tuning): predict a response with its interval at a coded point`
129. `feat(tuning): choose the best corner within limits, fewest changes on ties`
130. `feat(tuning): best measured setting within limits and the Pareto listing`
131. `feat(tuning): confirmation verdict against the prediction interval`

*S Sensors:*

132. `feat(infra): FakeGpuSensor and the GpuSensor contract test`
133. `feat(infra): NvidiaSmiSensor reads power, temperature, clocks, throttle and memory`

*D Derived outputs:*

134. `feat(tuning): energy per token and phase means from timed samples`
135. `feat(tuning): KV cache size from the GGUF header, cache types and context`
136. `feat(tuning): free VRAM and the extra context tokens that still fit` (dropped as unused in Phase 9)

*L Loader:*

137. `feat(config): experiment file schema and loader`
138. `feat(config): limits and goals parsed from text ("<= 7000")`
139. `feat(config): validation names the field; unknown keys refused`
140. `feat(config): experiment hash and the shipped example file`

*R Run store:*

141. `feat(tuning): runs.csv header derived from the experiment, header is the schema`
142. `feat(tuning): append one run per write and read it back by name`
143. `feat(tuning): resume, the planned runs not done yet, failed runs kept`
144. `feat(tuning): samples.csv beside the runs`
145. `feat(tuning): a header from another experiment is refused, hash named`

*P Presets:*

146. `feat(tuning): scratch preset id reserved, a leftover reported and cleaned`
147. `feat(tuning): apply a run's flags and context to the scratch preset`
148. `feat(tuning): write the chosen settings as a named preset, never overwrite`

*K1 to K4 CLI (against fake tools; wiring is integration):*

149. `feat(cli): tune plan prints the design, blocks and time estimate`
150. `feat(cli): tune plan refuses an invalid file and names the field`
151. `feat(cli): tune run asks first and says the GPU must be free`
152. `feat(cli): tune run --block, --max-minutes and resume messages`
153. `feat(cli): tune noise prints the spread and the smallest visible effect`
154. `feat(cli): tune report effects, interactions and curvature tables`
155. `feat(cli): tune report residual and drift notes`
156. `feat(cli): tune choose prints the best point, limits and the Pareto listing`
157. `feat(cli): tune confirm`
158. `feat(cli): tune apply asks, refuses without a passing confirmation`

*M Runner (wave 2):*

159. `feat(tuning): measure one run with the sensor read between stream chunks`
160. `feat(tuning): cooldown wait and start state (temperature, throttle, foreign GPU use)`
161. `feat(tuning): run one planned run (apply, warm up, measure, record)`
162. `feat(tuning): run a block in order, stop on Ctrl-C or the time budget`
163. `feat(tuning): repeatability run and worst-corner feasibility run`

*V Services (wave 2):*

164. `feat(tuning): plan service (file to design report)`
165. `feat(tuning): report service (runs to effects, curvature, residuals)`
166. `feat(tuning): choose service (runs to best point and Pareto)`

*Y Confirm and apply (wave 2):*

167. `feat(tuning): confirmation plan, the best point three times and the baseline in one block`
168. `feat(tuning): quality guard from the paired sign test of bench eval`
169. `feat(tuning): apply gate, applied.csv records evidence and file hash`

*I Integration:*

170. `feat(bootstrap): build the tune tools from the pieces`
171. `feat(cli): register the tune group; export the new fakes`
172. `test: whole tune flow on fakes (plan, run, report, choose, confirm, apply)`
173. `test(slow): one block against a throwaway llama-swap on another port` (never the
     user's stack on 8080; needs the GPU free)

*Z Release:*

174. `docs: runtime.md tuning procedure, architecture.md, README, backlog; ADR-0035 accepted`
175. `chore: CHANGELOG and version 0.7.0`

#### One branch, one PR

ONE branch and ONE PR, `phase-7`, with the worktree pieces merged into it (`--no-ff`).
Reason: `bootstrap.py`, `CHANGELOG.md`, the fakes registry and `main.py` are shared; with
stacked PRs each piece's PR would change them and conflict. Phase 6 Step 2 used this
method and it worked. The foundation goes in first, so every worktree starts from the same
base. Alternative not chosen: one PR per piece stacked on the foundation. It gives smaller
reviews but about fifteen PRs, repeated rebases over the shared files, and a CI run per
piece with nothing usable until the last merge.

#### Checkpoints

Decision of 2026-12-19: the full review (`crisol-reviewer`, `docs-auditor`, walkthrough
in `docs/walkthrough/`, checkpoint report) runs ONCE, at the end of the branch. At A and B
the coordinator only runs `make check`, `make mutate FILES=<changed modules>` and the
`mutation-checker` agent on the merged branch, and fixes what they find.

- **A:** 112-148 (foundation and wave 1). CI green on GitHub, `make check`, `make mutate`,
  `mutation-checker`.
- **B:** 159-169 (wave 2) and the CLI pieces 149-158 (built after wave 2), after spikes S1
  and S2; same checks.
- **C:** 170-175 (integration and release `v0.7.0`): CI green, then the full review once
  (`crisol-reviewer`, `docs-auditor`, walkthrough, report). Commit 173 and the real
  experiment need the user's GPU free; the user leaves the PC for them and is told when it
  is free again. The first real experiment (which factors, which model) is the user's
  choice and is not part of this phase's commits.

#### ADRs

- ADR-0035 (written with this plan): tuning by designed experiments, what V1 covers, no
  dependency, CLI only, the choose-the-best rule.

#### Phase 7 DoD

The template in `docs/dod.md`, plus:
- [x] Spikes S1-S7 recorded in `docs/research/phase-7-spikes.md` (S5, S6 and S7 recorded on 2026-12-20 after the release; see the 0.7.1 notes)
- [ ] `GpuSensor` has a contract test over the fake and the nvidia-smi adapter
- [ ] No unit test asserts on model output; design and analysis tests use hand-computed
      numbers (a published 2^3 example checked by hand) and seeded randomization
- [ ] No new dependency (`uv.lock` unchanged apart from the package version)
- [ ] An interrupted block resumes without repeating a finished run (tested)
- [ ] `tune apply` cannot write a preset without a passing confirmation (tested)
- [ ] `make check` green, CI green on GitHub
- [ ] `mutate`, `crisol-reviewer`, `mutation-checker`, `docs-auditor` and a walkthrough at
      each checkpoint
- [x] `docs/runtime.md` has the tuning procedure and the measured noise of this machine (done 2026-12-20, spike S6; one problem found: the shipped example marked every run dirty; fixed in 0.7.1)
- [ ] Backlog updated (sampling settings design, response surfaces, desirability score,
      more models, power limit by hand)

#### Risks

- **Thermal drift** looks like a factor effect. Mitigation: randomize inside blocks,
  cooldown wait, record start temperature and throttle per run, residuals against run
  order, a repeated baseline at the end of a block.
- **Short replies and slow sampling:** a 128-token reply lasts about 1.2 s. Mitigation:
  `max_tokens` 512 and several requests per run (S2 decides the interval).
- **Noise hides small effects:** only large effects will show. Mitigation: the
  repeatability run states the smallest visible effect before the experiment is run, and
  the report never calls a smaller one real.
- **The quality guard is weak:** 20 items catch only big drops. The report says so, and
  the guard is a veto, not evidence of "no harm".
- **Linear model on a bending response** (throughput saturates with batch size). Center
  points flag it; the choose step warns and does not extrapolate beyond the box.
- **VRAM cliffs:** a corner that does not fit gives no response. Mitigation: the worst
  corner is checked first with the fit estimate, then run once; the range shrinks, no
  imputation.
- **Editing `models.yaml` during a run:** a crash can leave the scratch preset. Mitigation:
  one reserved id, cleaned at start, reported by `tune plan`.
- **The user's other work on the PC** changes noise and temperature. Mitigation: the
  baseline VRAM and foreign GPU use are checked before each run; a run that starts dirty
  is marked and excluded from the fit, not silently kept.
- **Flag names differ between builds:** the levels in the shipped example are checked
  against b13119 (S4); the file stores the build id of each run.
- **KV estimate** comes from a formula and was checked against the load log in S5 (exact once the context is rounded up to 256). It is labeled
  "estimated" in every table.
- **Scope growth:** no weighted score, no response surfaces, no sampling factors, no
  second GPU, no multiple models at once. Each can be a later phase.

#### Out of scope

Sampling settings, response surface and steepest-ascent designs, Plackett-Burman and
definitive screening designs, a weighted desirability score, changing the power limit or
clocks (root), any web UI, tuning several models in one experiment, long unattended runs,
CPU temperature and RAM as outputs, speculative decoding as a factor until S4 has checked
its flags (it is still reachable as raw flags), and any dependency.

#### Open questions for the user (all accepted as recommended, 2026-12-19)

The user accepted every recommendation below: scratch preset `<model>:tune`, the
defaults, `applied.csv` in the tune folder, the baseline rule, the guard rule, the limits
rule, dirty starts excluded, the command names, and the first experiment (context size, KV
type and ubatch for chat on `qwen3-1.7b-q8_0`).

1. **How a setting reaches the server.** Plan: the scratch preset `<model>:tune` edited in
   `models.yaml` (reuses all existing code, reloads by itself) versus a throwaway llama-swap
   on another port (no edits to the user's file, but a second config and container).
   Recommendation: the scratch preset; revisit if S1 shows it is slow or fragile.
2. **Command names.** `crisol tune plan|noise|run|report|choose|confirm|apply`.
   Recommendation: keep them.
3. **Defaults** (all overridable in the file): requests per run 3, `max_tokens` 512,
   sample every 0.25 s, 2 center points, 2 replicates, block 20 minutes, cooldown to 55 C
   with a 120 s timeout, abort when other programs hold over 300 MiB of GPU memory.
   Recommendation: accept; S2 and S6 will correct them with data.
4. **Where the evidence lives.** In the tune folder (`applied.csv` with the file hash and
   the confirmation numbers), not in `models.yaml`, which keeps no comments.
   Recommendation: accept.
5. **The baseline** is the model's current settings, unless the file names one.
   Recommendation: accept.
6. **Guard strictness.** The guard vetoes a candidate when the sign test finds it worse at
   p under 0.05, and always prints the item counts. Recommendation: accept; a stricter
   rule would block everything at 20 items.
7. **Temperature and power as limits** use the maximum and the mean of the decode samples
   respectively. Recommendation: accept; say so in every table.
8. **Dirty starts.** A run that starts with foreign GPU use (memory in use before our model
   loads; growth after that baseline is not detected) is marked and excluded, and the
   block continues (the alternative is to stop the block). Recommendation: exclude and
   continue, and tell the user at the end.
9. **First experiment.** Which three or four factors and which job to run first (the plan
   suggests context size, KV type and ubatch for chat on the 1.7B). Needs the user's
   choice and a free GPU.
10. **Order after this phase** (user, 2026-12-20): Phase 10 (`v0.8.0`), then Phase 9
    (`v0.9.0`), then a backlog review.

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

### Phase 9: Consolidation review → `v0.9.0` (provisional)

Status: **APPROVED, build started (2026-12-20); v0.8.1 (cheap time savings) was released first.** Execution order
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
4. Findings first, fixes after; the user reads `docs/research/phase-9-findings.md` before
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
| S Summary (gate) | 184 | `docs/research/phase-9-findings.md` (ranked list, one line per finding, cost, risk, proposed commit) | R1-R7 | nothing; THE USER READS HERE |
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

- **A (gate):** 176-184. The user reads `docs/research/phase-9-findings.md` and marks
  each finding approve, defer or reject. Nothing in `src/` has changed yet.
- **B:** the approved refactors, 185-204, grouped by piece, each group with CI green,
  `crisol-reviewer`, `mutation-checker`, `make mutate FILES=<touched modules>`,
  `docs-auditor` and a walkthrough in `docs/walkthrough/`.
- **C:** 205-206, release `v0.9.0`, after the perf re-run against the Phase 10 baseline.

#### ADRs

None by default. A decision that changes a layer rule, removes a dependency the plan
names, or splits `bootstrap.py` into a package gets an ADR first (stop and ask).

#### Phase 9 DoD

The template in `docs/dod.md`, plus:
- [ ] `docs/research/phase-9-findings.md` exists, was read by the user, and every finding
      is marked approved, deferred or rejected with a reason
- [ ] Every removal names how its absence was proven
- [ ] The public text (`--help` of every command, settings keys, CSV headers) is identical
      before and after, or each difference is in the CHANGELOG
- [ ] Mutation survivors per touched module did not grow; line coverage did not fall
- [ ] No new dependency; the removed ones are gone from `pyproject.toml` and `uv.lock`
- [ ] `crisol perf run` and `crisol perf compare` against the Phase 10 baseline are re-run
      and the result is recorded (walkthrough and CHANGELOG)
- [ ] `bootstrap.py` is still the only place that instantiates adapters (import-linter)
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

Status: **in build (2026-12-20).** Decision (user): do the cheap time savings first as a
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


---

## 5. First 10 tests

| # | Test | Why first |
|---|---|---|
| 1 | `tests/contracts/test_llm_provider.py`: fake (unit) + llama-swap (`slow`). Stream concat equals chat; exactly one final chunk; errors translated. | Core seam; proves engines are swappable. |
| 2 | `test_model_runtime.py` contract: fake + llama-swap (respx, plus `slow`). Reachable never raises, running ⊆ available, unload/unload_all idempotent. | Backs `doctor`, `bench`, `loop eval`. |
| 3 | `test_model_registry.py` contract: in-memory + YAML. Unknown alias raises; role defaults. | Same suite validates P3 adapter for free. |
| 4 | `test_hardware_detector.py` contract: fake + nvidia-smi with recorded CSV; missing binary gives `gpus=()`. | No GPU in CI. |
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
- import-linter contracts (§0 and CLAUDE.md): domain is stdlib only; application depends only on domain and does not import `crisol.config`; infrastructure does not import application, entrypoints, bootstrap or `crisol.config`; entrypoints reach infrastructure only through `bootstrap.py`.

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
1. For the MoE model, run `crisol bench --model code-moe` at several `--n-cpu-moe` values (edit, `docker compose restart`, re-run).
2. Pick the fastest setting that leaves ~0.8–1 GB VRAM headroom at your target context. Running at the limit causes instability.
3. Each bench row stores a fingerprint of the launch command, so results stay comparable after you change flags or hardware.
4. After a GPU upgrade, re-run the same procedure. The likely outcome is fewer CPU-offloaded experts and a larger context. The tuning file changes, the code doesn't.

### Batch and idle behavior
- `bench` and `loop eval` call `ModelRuntime.unload_all()` when they finish, so the GPU is released immediately.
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
| Multiple running | running models | count > 1 | WARN | "Remove llama-swap groups; concurrent models block GPU idle" |
| Orphaned GPU process | nvidia-smi compute processes vs running models | GPU process exists while nothing is running | WARN | `crisol runtime unload --all`, then recreate the container if the GPU stays held |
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
| Model quality (prompts, loop behavior) | Eval harness (`crisol loop eval`), not unit tests | LLM output is nondeterministic. A prompt change is an improvement only if the eval pass rate goes up. Unit tests never assert on model-generated content. |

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
