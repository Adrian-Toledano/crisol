# Crisol — Architecture & Delivery Plan (v2.2, approved)

> Status: **approved 2026-12-08 (v2.2)**. Hardware profile in §10, development workflow in §11.
> Progress (2026-12-19): Phases 0, 1, 3 and 4 are released (v0.1.0, v0.2.0, v0.3.0 with patches v0.3.1 and v0.3.2, v0.4.0, v0.4.1); Phase 5a is released as v0.5.0 (PR #15, merged and tagged). Phase 2 (the reflection loop, commits 28-40) is dropped (ADR-0034, 2026-12-19); the server (commits 42-46) stays deferred (ADR-0022). The Open WebUI start wait fix is released in v0.4.1. Phase 5 (connect the local models to other programs): 5a, VS Code through Continue.dev and Copilot Chat, is commits 74-88 and is released as `v0.5.0` (its decisions were answered on 2026-12-18); checkpoint A is built (74-79, 86, 87, plus `connect copilot --write` and `--editor`, which the plan did not list), checkpoint B is built and the release commit 85 is done (`v0.5.0`, merged and tagged on main; the manual editor session is still open): 89 (the `EditorIntegration` port, `43a4957` and its move to `domain/ports.py`, `2e42857`), 90 (its end-to-end tests, `20ce841`), 80-83 (the `/v1/models` reader, the doctor editor checks, the deep probes and `doctor --deep`) and 88 (tab completion) are built; 84 was dropped by the user (backlog: verify the capability key with `llama-swap -validate` first); 85, the release, was built last (ADR-0030); 5b (MCP tool loop and DOM automation) was moved out of Crisol and deferred (ADR-0031; commits 91-112 withdrawn; see its section), and Phase 8 (remote access) is a placeholder with no commits (§4, ADR-0029). Phase 9 (consolidation review, commits 176-206, `v0.9.0`) has a draft plan; Phase 10 (performance measurement, commits 207-246, `v0.8.0`) has an approved plan and is built and released as `v0.8.0` (2026-12-20; the baseline was taken at the 0.7.1 code; two gaps stay open: `cli.ui_start` has no row, and the tooling `check`, `mutate` and CI timings are not taken); Phase 9 is not built. Execution order decided 2026-12-20: Phase 10 first (its baseline is the "before"), then Phase 9 (its re-run is the "after"). Phase 6 (benchmarks): Step 1 (commits 91-102) is built, merged and tagged `v0.6.0`; Step 2 (commits 103-110) is built on branch `phase-6b` (checkpoint B, with its review fix batch) and the release `v0.6.1` (commit 111) is prepared: version, CHANGELOG, ADR-0033 and the docs are done; the full real eval run is deferred by the user (too slow with thinking on) and only one full entry (`qwen3-1.7b-q8_0`) was measured (2026-12-19); a short 20-item run with thinking off covered the 1.7B, its `agent` preset and `qwen3-8b-q4_k_m` (2026-12-19/20), with no difference distinguishable from noise. Phase 7 (constrained tuning with designed experiments, commits 112-175, `v0.7.0`) is built on branch `phase-7` (2026-12-20; ADR-0035): `v0.7.0` is merged and tagged, and the noise of this machine (spikes S5 and S6) was measured afterwards and recorded in 0.7.1. Expected order, decided 2026-12-19/20: 6, then 7, then 10 (`v0.8.0`), then 9 (`v0.9.0`); a backlog review comes later. Phase 11 (long GPU runs on a separate computer) comes after Phase 8, decided 2026-12-20. Phase 8 is relevant but low priority.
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
├── .pre-commit-config.yaml             [P0] ruff only
├── uv.lock                             [P0] pinned, reproducible env
├── README.md                           [P0] onboarding path (outline in §8)
├── CHANGELOG.md                        [P0] Keep a Changelog
├── .github/workflows/ci.yml            [P0] lint, type-check, import-linter, unit + contract tests
├── config/
│   ├── crisol.example.yaml            [P0] user settings template (copied to ~/.config/crisol/config.yaml)
│   ├── prompts/generate.yaml           [P2, deferred] prompt template as data
│   ├── prompts/critique.yaml           [P2, deferred] critique template + required JSON verdict schema
│   ├── prompts/refine.yaml             [P2, deferred] refine template
│   ├── bench/prompts.yaml              [P1] fixed benchmark prompts (short/long context)
│   └── models.yaml                     [P3] alias → llama-swap model id, role
├── deploy/
│   ├── runtime/compose.yaml            [P1] pinned llama-swap (CUDA) service; Open WebUI added in P3
│   ├── runtime/llama-swap.yaml         [P1] per-model launch flags + ttl (the hardware-tuning file)
│   ├── runtime/.env.example            [P1] MODELS_DIR, image tags
│   └── linux/crisol-server.service    [P3, deferred] systemd --user unit for the OpenAI-compat server
├── docs/
│   ├── architecture.md                 [P0] diagram + "how to add a new X"
│   ├── runtime.md                      [P1] idle policy, why, how to verify
│   ├── backlog.md                      [P0] deferred ideas + one-line rationale
│   ├── salvage.md                      [P0] audit output
│   ├── dod.md                          [P0] Definition-of-Done template
│   └── adr/0000-template.md …          [P0+]
├── evals/
│   └── tasks.yaml                      [P2] small task set with objective checks for the loop demo
├── src/crisol/
│   ├── __init__.py                     [P0] __version__
│   ├── bootstrap.py                    [P0] composition root: the only module that instantiates adapters
│   ├── domain/                         (stdlib only; imports nothing from crisol outside domain)
│   │   ├── __init__.py                 [P0] public API: re-exports entities + ports (__all__ = stability surface)
│   │   ├── chat.py                     [P0] Role, Message, GenerationOptions, ChatRequest, ChatChunk, ChatResult, Usage, Timings
│   │   ├── models.py                   [P0] ModelSpec, ModelRole, RunningModel, ConfiguredModel (as shipped in v0.2.0)
│   │   ├── hardware.py                 [P1] GpuInfo, HardwareProfile
│   │   ├── bench.py                    [P1] BenchCase, BenchResult
│   │   ├── loop.py                     [P2] LoopState, Iteration, Verdict, Run
│   │   ├── sandbox.py                  [P2] SandboxJob, SandboxResult
│   │   ├── tools.py                    [withdrawn, ADR-0031] ToolSpec, ToolCall, ToolResult, AuditEvent
│   │   ├── errors.py                   [P0] ProviderUnavailable, ModelNotFound, ProviderError, InvalidRequest, NoModelForRole, ModelConfigError (as shipped in v0.2.0)
│   │   └── ports.py                    [P0+] all Protocols, added per phase
│   ├── application/
│   │   ├── chat_session.py             [P1] multi-turn chat use case (history, system prompt, alias resolution)
│   │   ├── doctor/check.py             [P1] Check protocol, CheckResult(status, message, fix_hint)
│   │   ├── bench/runner.py             [P1] runs BenchCases through LLMProvider, collects timings
│   │   ├── doctor/server_checks.py     [P1] llama-swap reachability, models listed
│   │   ├── doctor/residency_checks.py  [P1] ttl disabled, >1 running, GPU process while nothing running
│   │   ├── doctor/hardware_checks.py   [P1] GPU visible, VRAM vs largest configured model
│   │   ├── doctor/ui_checks.py         [P3] Open WebUI reachable (the server check waits for the server)
│   │   └── loop/
│   │       ├── engine.py               [P2] LoopEngine: runs stages until StopPolicy says stop
│   │       ├── stop_policy.py          [P2] MaxIterations, VerdictAccepted, composite
│   │       ├── _prompting.py           [P2] renders prompt templates from config data
│   │       └── stages/generate.py, critique.py, refine.py, verify.py   [P2]
│   ├── infrastructure/
│   │   ├── fakes/                      [P0+] FakeLLMProvider (scripted), FakeRuntime, FakeHardware,
│   │   │                                     InMemoryRegistry, InMemoryRunStore
│   │   ├── openai_compat/_wire.py      [P1] request/response mapping, SSE parsing, timings extraction
│   │   ├── openai_compat/provider.py   [P1] OpenAICompatProvider (LLMProvider): any /v1 server
│   │   ├── llamaswap/runtime.py        [P1] LlamaSwapRuntime (ModelRuntime): /v1/models, /running, unload
│   │   ├── llamaswap/config_reader.py  [P1] parses llama-swap.yaml for ttl policy (doctor)
│   │   ├── hardware/nvidia_smi.py      [P1] NvidiaSmiDetector (HardwareDetector) incl. GPU compute processes
│   │   ├── sandbox/docker_runner.py    [P2] DockerSandbox (CodeSandbox): --network none, limits
│   │   ├── storage/sqlite_run_store.py [P2] SqliteRunStore, stdlib sqlite3, schema versioned
│   │   └── registry/yaml_registry.py   [P3] YamlModelRegistry
│   ├── config/
│   │   └── settings.py                 [P0] Pydantic Settings: YAML file + CRISOL_* env overrides
│   └── entrypoints/
│       ├── cli/main.py                 [P0] Typer root app; subcommands registered here
│       ├── cli/chat.py                 [P1] `crisol chat`
│       ├── cli/doctor.py               [P1] `crisol doctor` (non-zero exit on FAIL)
│       ├── cli/bench.py                [P1] `crisol bench` (appends to ~/.local/share/crisol/bench.csv)
│       ├── cli/loop.py                 [P2] `crisol loop run|eval`
│       ├── cli/server.py               [P3, deferred] `crisol server` (uvicorn)
│       ├── cli/ui.py                   [P3] `crisol ui start|stop|open`
│       └── http/app.py, openai_schemas.py  [P3, deferred] /v1/models, /v1/chat/completions (SSE)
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
Status: released 2026-12-18 (commits 51-73, including 68a-68c). Run end to end once by hand on a throwaway llama-swap; the paths listed as unverified in `docs/runtime.md` and `docs/backlog.md` have not been run on a real server.

Scope: install, describe, check and remove models from the CLI, and generate the llama-swap
config from `config/models.yaml`, so that file is the single source of truth. Facts and sources:
[`docs/research/phase-4-model-management.md`](research/phase-4-model-management.md) (29
sources). Decisions: ADR-0024 (generated config, compose mount), ADR-0025 (`ModelStore` port),
ADR-0026 (optional `huggingface_hub`), ADR-0027 (presets), ADR-0028 (runtime commands). The ADRs
are `Accepted`. Hardware: RTX 4060 8 GB. Phase 2 is dropped (ADR-0034).

Commands (new): `crisol model pull|list|remove|add|set|show <id>` and `crisol runtime
status|unload`.
- `pull` checks that the model fits before downloading: GGUF weights size plus the KV cache
  computed from the GGUF header. It warns (it never blocks silently). Flags: `--force`
  (download anyway, for example for another machine), `--dry-run` (check, download nothing),
  `--vram <size>` (check against other hardware).
- `show <id>` prints the parameters and the bench numbers read from `bench.csv`.
- `remove --file|--all` refuse while the model is loaded; `--presets` and `<base>:<preset>` do not.
- `add <id>`: with a base id (`qwen3-8b-q4_k_m --repo ... --file ...`) it registers a new base
  model; with a preset id (`qwen3-8b-q4_k_m:long --ctx-size 32768`) it creates a preset on an
  existing base and fails with an error if the base is not registered.
- `set <id>`: changes an EXISTING base model or preset, named by its full id (`set
  qwen3-8b-q4_k_m:long --ctx-size 32768`); it fails if the id is not found, so a typo never
  creates a stray preset. A preset stores only the flags that differ from its base and inherits
  the rest. `add`, `set` and `remove` only edit `models.yaml`; the llama-swap config is
  generated by `model apply` (68a-68c, ADR-0024 update 2026-12-18).
- `runtime status` shows the loaded model, its remaining TTL and GPU memory when readable.
  `runtime unload <model>` unloads one; no argument is an error with a hint and does nothing;
  `--all` unloads everything. There is no `runtime restart` (ADR-0028).
- `--ctx-size` stays explicit in every generated entry, because llama-server `--fit` is on by
  default and would otherwise make the result depend on free VRAM.
- The `code-moe` placeholder stays. The fit check does not estimate `--n-cpu-moe` models until
  an MoE GGUF header has been read (open item).

Commit order is test-first inside each commit (failing test, then code). Commits 51-61 are
checkpoint A, 62-68 are checkpoint B1, 69-73 are checkpoint B2.

**Checkpoint A: ports, fakes, generator, fit check**
51. `feat(domain): ModelStore port, model file entities and errors` (`remove` of an unknown name
    raises a domain error, consistent with ADR-0019; failures must not be silent)
52. `test(contracts): ModelStore contract` (lands with an empty `MODEL_STORE_FACTORIES` list,
    the precedent of commit 7, so the suite is collected and runs nothing yet)
53. `feat(infra): FakeModelStore` (passes the contract; registers the fake in the factory list)
54. `test(slow): preset id with ':' routes through real llama-swap` (first preset commit;
    the end-to-end routing of `:` ids is untested, see open items)
55. `feat(domain): model id grammar with optional preset (<family>-<size>-<quant>[:<preset>])`
56. `feat(infra): YamlModelRegistry reads presets, GGUF file, raw extra flags and shared settings from config/models.yaml` (registry contract reused)
56b. `feat(infra): optional ttl per model and per preset in models.yaml` (extra commit, added
    between 56 and 57: the generator needs the per-entry ttl; see "models.yaml schema")
57. `feat(app): generate llama-swap.yaml from models.yaml (one entry per model and preset, no comments in cmd, explicit --ctx-size, no groups)`
58. `feat(infra): write the generated config atomically, only when the content changed`
59. `feat(infra): validate the candidate with llama-swap -validate through docker exec when available`
60. `feat(infra): GGUF header reader (layers, KV heads, head dimensions)`
61. `feat(app): fit check, weights plus KV cache against VRAM`

Review-fix commits of checkpoint A (added after the review, `git log main..phase-4`):
`0cca310` (registry: duplicate runtime ids, `--ctx-size` and model flags, unsafe file names),
`c277527` (probe the container on stdout only, timeouts map to not validated, shared
`ExecResult`), `c54d265` (GGUF reader raises `InvalidGguf` for every malformed input),
`b4b1fb7` (ModelStore file names are plain names), `af09a2f` (fit check boundaries and flag
parsing), `4504356` (file ordering and stepdown; flags check every token).

**Checkpoint B1: download, model CLI**
62. `feat(infra): HttpModelStore (HEAD for size and SHA-256, ranged resume, verify, atomic rename)` (passes the contract, respx)
63. `feat(infra): HubModelStore behind the crisol[hf] extra` (passes the contract; lazy import; real-download case is `slow`)
64. `feat(config): model_download setting (http|hub), explicit choice, no fallback`
65. `feat(cli): 'model list' and 'model show' (parameters plus bench.csv numbers)`
66. `feat(cli): 'model pull' with fit check, --force, --dry-run, --vram`
67. `feat(cli): 'model add' and 'model set' (edit models.yaml, regenerate the config)`
68. `feat(cli): 'model remove' (refuses while the model is loaded)`

B1 follow-up (added 2026-12-18 after the user's decision that editing the registry must not
reload llama-swap; supersedes "regenerate on add|set", ADR-0024):
68a. `feat(cli): 'model add', 'set' and 'remove' only edit models.yaml`
68b. `feat(cli): 'model apply' regenerates the llama-swap config (asks first when a model is running)`
68c. `feat(cli): 'model list' says when the generated config is out of date`

**Checkpoint B2: runtime CLI, compose, doctor, release** (commits 69-73 done)
69. `feat(cli): 'runtime status', 'runtime unload <model>' and 'runtime unload --all'`
70. `fix(doctor): orphaned GPU process hint names 'crisol runtime unload --all'`
71. `ops: compose mounts the config's parent directory, not the single file` (one-time recreate with `crisol ui start`)
72. `feat(doctor): 'Model files present' check` (it is already in the §7 table, never implemented)
73. `docs: runtime.md id-grammar legend, presets, model management; CHANGELOG; release v0.4.0`

The legend table in `docs/runtime.md` explains every letter and symbol of the id grammar
(family, size such as `8b` or `30b-a3b`, quant such as `q4_k_m`, the `:<preset>` suffix) so the
strongest model is easy to spot at a glance.

**`models.yaml` schema (as implemented in commits 56 and 56b)**

Unknown keys are rejected everywhere, naming the file and key.
- Per model: `alias`, `id`, `roles`, `context_length`, plus the optional `file` (a plain
  relative path under the models dir: segments of letters, digits, `.`, `_`, `-` joined by `/`;
  no leading `-`, no `.` or `..` segment), `source` (`repo`, `file`, `revision`; for `model
  pull`), `flags` (raw llama-server flags, one list item per line of `cmd`), `ttl` (seconds,
  at least 1) and `presets`.
- `flags` may not contain `--ctx-size`/`-c` or `--model`/`-m` in any spelling (`-c 5`,
  `--ctx-size=5`, `-c5`): `context_length` and `file` own them. Every word of an item is checked.
- `presets`: name -> `{flags, context_length, ttl}`, only what differs from the base. Served
  as `<id>:<name>`. The `id` of a model has no `:preset` part.
- Top level `shared`: `base` (the command macro), `health_check_timeout`, `ttl`.
- `ttl` precedence: preset, then model, then `shared.ttl`. A preset without a ttl inherits the
  model's.
- Duplicate aliases or runtime ids (presets included) are errors, and a preset id may not
  equal any alias.

```yaml
shared:                          # values common to every generated entry
  base: >
    /app/llama-server --host 127.0.0.1 --port ${PORT} --n-gpu-layers 99
  health_check_timeout: 300
  ttl: 900                       # lowest precedence
models:
  - alias: qwen3-8b-q4_k_m
    id: qwen3-8b-q4_k_m
    file: Qwen3-8B-Q4_K_M.gguf   # plain relative path
    source: {repo: Qwen/Qwen3-8B-GGUF, file: Qwen3-8B-Q4_K_M.gguf, revision: main}
    roles: [chat]
    context_length: 16384
    ttl: 600                     # beats shared.ttl
    flags: [--no-mmap]           # not --ctx-size or --model
    presets:
      long:                      # served as qwen3-8b-q4_k_m:long
        context_length: 32768
        ttl: 300                 # beats the model's 600
```

**Model id grammar (as implemented in commit 55)**

`<base>[:<preset>]`, characters `[A-Za-z0-9._-]` in both parts, one `:`, no empty part, `@` and
`/` rejected. Parsing is lenient (`ModelId.parse` accepts every existing id, `code-moe`
included) and `ModelId.is_canonical()` is the strict check, used only by `model add` for new
bases. A canonical base is lowercase `<family>-<size>-<quant>`: the family has no hyphen
(`[a-z0-9.]+`, so `qwen3.5` yes, `qwen-coder` no); the size is `\d+(\.\d+)?b` with an optional
MoE suffix `-a<n>b` (`8b`, `1.7b`, `30b-a3b`); the quant is lowercase letters and digits with
groups joined by `_` (`q4_k_m`, `q8_0`, `bf16`). The preset name is never checked for shape.
Split GGUF files (`-00001-of-0000N`) are not supported: the GGUF reader raises `InvalidGguf`.

**Write, validate, replace (commits 58 and 59)**

No port: plain functions in `infrastructure/` (`write_if_changed`, `write_validated`) take the
shell runner as an injected callable. A candidate is written to a temp file beside the live
file, validated, then renamed over it; unchanged content is never rewritten. Validation runs
`llama-swap -config /dev/stdin -validate` in the container with the candidate on stdin,
because the single-file mount hides temp files. Outcomes: `VALID`; `NOT_VALIDATED` when docker
is missing, the container is not running or the probe times out; `ConfigInvalid` when
llama-swap rejects the text or the validate command itself times out (a hung check is not a
pass). `write_validated(..., allow_unvalidated=True)` writes even when it could not validate
and reports `NOT_VALIDATED`. Decision pending with the user: whether the default stays True.
The risk: with no running container a broken config is written unchecked, and llama-swap only
logs a warning and keeps its old config when it reloads, so the failure is visible only in a
log line.

**Fit check (commit 61)**

`check_fit` is pure: weights + KV cache + a fixed `OVERHEAD_BYTES` of 656 MiB, against the VRAM
offered. The 656 MiB was calibrated on exactly two measured models (1.7B-Q8 and 8B-Q4, real
overheads about 780 and 535 MiB; the estimate lands within 150 MiB of both), so those tests are
calibration checks, not independent validation. A third data point is needed before trusting it
on other architectures. A model with `--n-cpu-moe` or `--cpu-moe` is not estimated: the result
is `NOT_ESTIMATED`, `fits` is True, the byte fields are an upper bound with all weights in
VRAM, and the message says so. Commit 66 (`model pull`) must print that message. K and V cache
types must be equal and one of f16, q8_0, q4_0.

**Open items (honest list, none blocks the plan)**
- RESOLVED: routing of a `:` model id through llama-swap is VERIFIED by the slow test of
  commit 54 (`60a1d06`), and `@` also routes. `:` stays (ADR-0027). Open WebUI and `crisol
  chat` with a `:` id have not been exercised separately.
- The bind-mount rename trap (research A3) is inferred from Docker behavior, not tested here.
  Commit 71 verifies it once on the real container.
- RESOLVED: write-then-validate-then-replace needs NO port. It is plain functions with the
  runner injected as a callable (see "Write, validate, replace").
- RESOLVED: `huggingface-hub` 2.8.0 requires `httpx2>=2`, `hf-xet`, `click`, `filelock`,
  `fsspec`, `packaging`, `pyyaml`, `tomli<3.11`, `tqdm`, `typing-extensions`; no torch. Pinned
  `>=2.8,<3` (ADR-0026).
- Whether `hf_hub_download` re-checks the SHA-256 after a fresh download is unverified. The
  contract test verifies the hash for every store, so this does not matter for correctness.
- RESOLVED: who edits `models.yaml` for `model add|set`: a small writer in infrastructure
  (`yaml_writer`) so `ModelRegistry` stays read-only; `add|set|remove` only edit it and
  `model apply` writes the llama-swap config (ADR-0024 update 2026-12-18).
- The slow routing test (commit 54) is approved by the user to run on the GPU.
- MoE GGUF header keys and the VRAM saved by `--n-cpu-moe` are unverified (no MoE file yet).
  The `code-moe` model keeps the placeholder file `moe-30b-a3b-Q4_K_M.gguf`.
- The fit-check overhead rests on two data points (see "Fit check").
- Whether `allow_unvalidated` defaults to True is pending with the user (see "Write, validate,
  replace").
- A reload of the generated config unloads the running model and does not drain in-flight
  requests. The image ENTRYPOINT enables `-watch-config`, so a rewritten config reloads within
  about 2 s and unloads the running model. A single-file bind mount of `./llama-swap.yaml`
  would hide our atomic rename (the "rename trap"), so commit 71 mounts the parent directory
  (one-time recreate with `crisol ui start`) and `model apply` now says it reloads by itself, with a one-time migration note.
  Done in B2: the stale doctor `RESTART_HINT` was replaced in commit 70. Resolved by 68b: `apply` asks first (`--yes` skips)
  when a model is running; `add|set|remove` no longer touch the config.

**Checkpoint B1 decisions (commits 62-68)**
- `pull` fit check: the GGUF header is read with ranged requests (`ModelStore.read_head`), 4
  MiB doubling to 64 MiB, about 124 MiB in total in the worst case because each retry
  re-fetches the prefix. `--dry-run` exits 1 when the model does not fit without `--force`.
  `--force` without `--vram` skips the fit check and needs no GPU. `pull` refuses when
  `spec.file` differs from `source.file`. The `hardware` setting defaults to `fake`, so `pull`
  needs `--vram` unless `hardware=nvidia-smi`.
- `remove`: `<base> --file|--presets|--all` (`--file` and `--presets` combine; `--all` stands
  alone); `<base>:<preset>` removes that preset; there is no entry-only flag. It refuses while
  the model is loaded or when llama-swap is unreachable (after 68a only for `--file` and
  `--all`), and refuses a file shared with another entry. Write order: `models.yaml`, then
  the file last (68a; before it the config came first). Deleting an entry also deletes the
  comment lines glued directly above it; comments inside a re-emitted entry (`add`, `set`,
  `--presets`) are lost.
- Update 2026-12-18 (68a-68c): `add|set|remove` only edit `models.yaml`; `model apply`
  generates and validates the config and asks before unloading a running model; `model list`
  reports an out-of-date config. `remove --file|--all` keep the loaded check; presets do not.
- `add|set` edit `models_file` even when `registry=fake`. The `models.yaml` writer is text
  splicing (PyYAML only, no ruamel), keeps CRLF, and refuses flow-style `models: [...]`.
  This settles the "who edits `models.yaml`" item above.
- Known limits: `models_dir` (`CRISOL_MODELS_DIR`) can drift from the compose `MODELS_DIR`
  (`doctor` checks it since commit 72); a spec `file` in a subfolder always shows as missing;
  `bench.csv` can hold old ids that `model show` rejects; the fit-check overhead is calibrated
  on two models and MoE is not estimated; `crisol model list|show` show repo models only with
  `CRISOL_REGISTRY=yaml`.

### Phase 5: Connect the local models to other programs → `v0.5.0` (5a)
Status: 5a built and released as `v0.5.0` (2026-12-19, merged and tagged); the
manual editor session of the DoD is still to do by hand
(`docs/editor.md`, section 9). First real session (2026-12-19): the harness
picker must be Local and the models are on the Crisol tab; agent mode sends
about 36k tokens, so a 16384 model fails with HTTP 400; added a doctor WARN
("Editor agent context"), a `connect` warning on stderr (both only when no
tool-use entry reaches 40000 tokens), an `agent` preset (40960) for the 1.7B
and a clear message for the llama-server context error. Checkpoint A is built:
commits 74-79, 86 and 87. Commit 79
(`connect continue --write`) was built after the user asked for it, and `connect copilot
--write` with `--editor` was added on top of the plan at the same request (the plan listed no
Copilot `--write`). Both writes share one safe-write routine (a backup that never overwrites an
older one, a checked temp file in the same directory, an mtime and size guard, an atomic swap;
see commit 79 below). Further additions to the plan: `40628dd` (`fix(domain):
capabilities can opt out of the derived tool_use`: `capabilities` is None when absent and `[]`
opts out) and the extraction of the pure launch command helpers (`expand`, `build_cmd`,
`effective_command`, `has_flag`) from the llama-swap config generator into
`application/launch_command.py`, so the generator and the editor entries read the same command.
The Copilot item is as VS Code writes it (see the Copilot item below).
Checkpoint B (80-83, 85, 88, 89, 90): 89 (`43a4957`, `2e42857`), 90 (`20ce841`), 80-83 and 88 are built; 84 was dropped by the user; 85, the release, was built last (`docs/editor.md`, version 0.5.0). Facts and sources:
[`docs/research/phase-5-editor-integration.md`](research/phase-5-editor-integration.md).
Decision: [ADR-0029](adr/0029-localhost-only-client-server-kept-open.md).

Goal: the models Crisol serves are usable from other programs on the same machine, without a
new server. For now only VS Code (through Continue.dev and the Copilot Chat custom endpoint); other programs come later. The clients talk to llama-swap's
OpenAI-compatible API directly (`http://127.0.0.1:8080/v1`), so Crisol's job is to generate and
check the client configuration, not to proxy requests. Crisol stays localhost-only: no server,
no authentication, no `0.0.0.0` bind (ADR-0029). The design keeps client-server open: the
integration reads `Settings.base_url` (never a literal `127.0.0.1`), the generated client
config takes its `apiKey` from one place, and no check assumes there is no key. Building the
remote setup is out of scope (Phase 8 placeholder and backlog: remote/client-server access).

**5a: VS Code through Continue.dev and Copilot Chat (first, ships as `v0.5.0`)**

Continue is the only VS Code client of the researched ones that covers chat, edit and tab
autocomplete against a local server (research B). The VS Code Custom Endpoint (Copilot Chat
BYOK) gives chat and agent mode but not inline suggestions with a local model, and it is a goal
of 5a too (decision 5): `crisol connect copilot` below. Cline and Roo Code are agent-only
(Roo's repo is archived) and stay out of 5a (backlog).

New command: `crisol connect continue [--model <alias>]... [--presets]`.
- It PRINTS a complete Continue `config.yaml` (`name`, `version`, `schema: v1`, `models:`) to
  stdout. It writes nothing unless `--write` is passed. The printed output includes instructions on what to copy
  and where, as leading YAML comments so the text stays valid YAML (for example "paste the
  entries under `models:` in `~/.continue/config.yaml`") (decision 2).
- Each model entry: `provider: openai`, `apiBase` from `settings.base_url` (the route Continue
  documents for OpenAI-compatible servers, with `/v1`), `model` the llama-swap id, a dummy
  `apiKey` (`unused`, as Open WebUI uses), `roles`, `capabilities` and
  `defaultCompletionOptions.contextLength` from the registry.
- Roles: `chat`, `edit` and `apply` for every chat model. `autocomplete` only for a model the
  user marks in `models.yaml` (a model must list it to be used for tab completion; research
  A3, A4). No model is marked by default, but the role is supported on ANY registry model, so
  an existing model does autocomplete once marked (decision 1). `summarize` and `embed` are never generated, so background requests do not pick a
  model on their own.
- Capabilities: `tool_use` when the effective `llama-server` command has `--jinja` (the
  `shared.base` macro has it today). A model can opt out in `models.yaml`.
- Presets (`<base>:<preset>`) are skipped unless `--presets`, because selecting one swaps the
  resident model (8 GB, no `groups`; research A6). With `--presets` the entries are ONE flat
  list whose names tell them apart and keep a model next to its presets, for example
  "Qwen3 8B" and "Qwen3 8B · long". A true two-level dropdown is not offered by Continue as far
  as known (unverified) and is out of scope (decision 7).
- Optional additions to `config/models.yaml`, validated by the registry and rejected when
  unknown (existing rule): `editor_roles` (list of `chat|edit|apply|autocomplete`, default
  `[chat, edit, apply]`) and `capabilities` (list, default derived from `--jinja`). They are
  separate from the existing `roles` (`chat|code|critic`, what the model is for in Crisol), so
  nothing existing changes.
- `--write` (commit 79, built at the user's request, decision 2) merges into
  `~/.continue/config.yaml` (or `--path`) with a timestamped backup. It touches a file outside
  the repo, so it never runs without the flag. YAML comments of the file are lost on rewrite (the
  backup keeps them).

New command: `crisol connect copilot [--model <alias>]... [--presets]` (decision 5).
- It PRINTS the `chatLanguageModels.json` fragment of the VS Code Custom Endpoint (Copilot Chat
  BYOK) and tells the user where to paste it (open it from "Chat: Manage Language Models", Add
  Models, Custom Endpoint). Instructions go to stderr so stdout is the fragment only. As built,
  and checked against a file VS Code 1.150.0 wrote, the fragment is an array with one
  `customendpoint` group named Crisol (`apiType` `chat-completions`, one model per entry with
  `id`, `name`, `url`, `toolCalling`, `vision`, `maxInputTokens`) and no `apiKey`: VS Code keeps
  the key in its own secret storage. The URL rule (VS Code appends `/chat/completions`, so the
  `url` ends in `/v1`) was verified against that file. It writes nothing unless `--write`.
- `--write [--editor code|insiders|vscodium] [--path P] [--yes]` (added on top of the plan)
  merges the group into VS Code's `chatLanguageModels.json`. Default paths per platform come from
  `infrastructure/editors/copilot_editor.py` (`copilot_config_path`; it was `application/copilot_paths.py` before commit 89); named VS Code profiles are not detected (use `--path`). A file
  with `//` comments (JSONC) is refused on purpose, because `--write` is strict JSON and a rewrite
  would drop the comments.
- It reuses the entries of commit 76 (same `--model` and `--presets` rules, flat names as for
  Continue), `url` from `settings.base_url`, `toolCalling` from the same capability as
  `tool_use`. The dummy key is not written (see above).
- It gives chat and agent mode only. No inline suggestions: Copilot tab completion cannot use
  llama-swap (research).
- Tried 2026-12-19 in VS Code with Copilot Chat (Agent mode answers with `Qwen3 1.7B · agent`); Continue untested; tool-calling quality UNVERIFIED.
  The URL rule and the file layout were verified against a file VS Code 1.150.0 wrote.
  `maxOutputTokens` is left out. The printed text says so, and `docs/editor.md` records the
  result.

New shell completion (commit 88, decision 1b): `crisol ... --model <TAB>` completes model ids
(aliases and runtime ids) and, after `:`, the presets of that model (two steps). It uses Typer
`autocompletion=` callbacks on every argument that takes a model id (`chat`, `bench`,
`model show|pull|set|remove`, `runtime unload`, and `connect continue|copilot --model`), reading the registry through the
existing container. No new dependency and no new port. Typer's `--install-completion` already
exists (`add_completion` is not disabled in `main.py`).
- How bash treats `:` (read in the installed sources, then confirmed in a throwaway interactive bash):
  bash's default `COMP_WORDBREAKS` contains `:`, so `qwen3:lo` reaches the completion function
  as the three words `qwen3`, `:`, `lo`. The generated Click and Typer bash scripts pass
  `COMP_WORDS="${COMP_WORDS[*]}"` and do no colon handling (no `__ltrim_colon_completions`),
  so the callback would receive only `lo` as the incomplete text. Whether Typer/Click can
  rebuild `qwen3:lo` is UNVERIFIED. Plan: the first step completes ids and keeps the `:` in
  the candidates; if bash splits them, the callback joins the previous words itself, or
  `docs/editor.md` documents the limit. Zsh and fish do not split on `:` by default (not
  verified). The commit's manual check in an interactive bash decides.
  Result of the check (commit 88, throwaway interactive bash with a temp HOME, bash 5.2,
  Typer 0.29): with the default `COMP_WORDBREAKS` the callback is never called for
  `qwen3:` or `qwen3:lo` (the words are split, Click sees `:` as a stray argument and bash
  falls back to file names); ids without a colon complete. With
  `COMP_WORDBREAKS=${COMP_WORDBREAKS//:}` set before loading the script, the callback gets
  `qwen3-8b-q4_k_m:l` whole and `...:long` completes. So the limit is documented in the
  CHANGELOG, not worked around. Zsh and fish are still not verified.

`crisol doctor` gains an editor group (all against `settings.base_url`, status codes, JSON
shape and SSE framing only; never generated text):
- Always on, no model load, from `GET /v1/models`: the endpoint answers; every id in the
  generated config is listed; `function_calling` is advertised for models generated with
  `tool_use`; `context_length` is advertised and not below the configured window; the key
  setting is consistent (no key: 200; 401 is reported as a key problem).
- `doctor --deep` (opt-in, loads a model, `slow` in tests): streamed chat (`stream: true`,
  `max_tokens: 1`, SSE then `[DONE]`), a forced tool call returns `tool_calls`,
  `/v1/completions` (what Continue autocomplete sends through the `openai` provider),
  `/infill` (a clear "not supported by this model" is a WARN, not a FAIL), and one request to a
  preset id.

Ports: none new. The `/v1/models` read (capabilities, context) and the deep requests go
through one small infrastructure client passed to the checks as a callable (the precedent of
`write_validated`, plan §4 Phase 4), with a fake in `src/crisol/infrastructure/fakes/`. If
review decides this needs a port, stop and flag it (P4). `MCPClient` stays out (5b).

Commit order is test-first inside each commit (failing test, then code). Numbers are
identifiers: 86-88 were appended after the first plan (decisions of 2026-12-18) and nothing was
renumbered. Execution order: checkpoint A is 74-79, 86, 87 (79 was built at the user's request);
checkpoint B is 89, 90 (ADR-0030, accepted), 80-83, 88, then 85, the release commit, last (84 was dropped by the user).

**Checkpoint A: registry fields, `connect continue` and `connect copilot`**
74. `feat(domain): editor roles and capabilities on ModelSpec` (new `EditorRole` and
    `ModelCapability` enums, optional fields with defaults, validation in `__post_init__`;
    `domain` only; unit tests, no contract change)
75. `feat(infra): YamlModelRegistry reads editor_roles and capabilities from models.yaml` (the
    registry contract is reused and gains a case; unknown values and empty lists are errors;
    `config/models.yaml` comments document the keys)
76. `feat(app): editor model entries from the registry` (pure function: one entry per model,
    presets only on request, `tool_use` from `--jinja` in `shared.base` plus model flags,
    context length, id and role defaults; tested with `FakeRegistry`-style in-memory specs;
    no I/O)
77. `feat(app): render the Continue config.yaml fragment` (pure: entries, `base_url`, dummy
    key as a parameter, to text; tests parse the output with PyYAML and check keys and values,
    plus one golden file; no model-generated content involved)
78. `feat(cli): 'connect continue' prints the fragment` (`--model` filter, `--presets`;
    `bootstrap` wires registry and settings; tests use the fake registry and `CliRunner`;
    exit 1 with a hint on an unknown alias or an empty registry)
79. `feat(cli): 'connect continue --write' merges into ~/.continue/config.yaml with a backup`
    (BUILT at the user's request, decision 2; path overridable for tests; never overwrites a
    model entry with the same name without `--yes`; tests use a temp dir). Its follow-ups, not
    in the plan: `connect copilot --write` and `--editor`, and one shared safe write for both
    (`infrastructure/files/safe_write.py`, injected through `bootstrap.build_safe_writer`)
86. `feat(app): render the Copilot chatLanguageModels.json fragment` (pure: the entries of
    commit 76, `base_url`, dummy key as a parameter, to JSON text and the paste instructions;
    tests parse the output with `json` and check keys and values, plus one golden file)
87. `feat(cli): 'connect copilot' prints the fragment and where to paste it` (`--model` filter,
    `--presets`; instructions on stderr; same exit-1 hints as commit 78; the URL rule is marked
    UNVERIFIED in the output)

**Checkpoint B: editor integration port, doctor, tab completion and release**
89. `refactor(app): EditorIntegration port with Continue and Copilot adapters` (the port was moved to `domain/ports.py` by a follow-up, `refactor(domain): the EditorIntegration port lives in domain/ports.py with the other ports`)
    ([ADR-0030](adr/0030-editor-integration-port.md), accepted 2026-12-18, placement amended 2026-12-19. Does not change
    the behavior of `connect continue|copilot`: same options, output and exit codes; the
    CLI tests and write safety stay as they are. The `Protocol` has `name`, `render`,
    `locate`, `merge` and `check` and lives in `domain/ports.py` with the other ports; the
    adapters are in `infrastructure/editors/` (`continue_editor.py`, `copilot_editor.py`)
    and hold the render, path, merge and check code moved from `application`, with their
    tests; the shared value types (`EditorEntry`, `VsCodeEdition`, `MergeResult`,
    `InvalidEditorConfig`, `normalise_base_url`) go to `domain`, because infrastructure may
    not import application; one `MergeResult` replaces `ContinueMerge` and `CopilotMerge`;
    the two CLI write modules become one; `bootstrap.build_editors` builds both; contract
    test `tests/contracts/test_editor_integration.py` over both adapters. No generic
    `crisol connect <name>`, no new command or option)
90. `test(integration): connect continue and copilot end to end on real adapters and a
    recorded VS Code file` (not `slow`, no network, `tmp_path` only: the repo's
    `config/models.yaml` through the real registry, adapters and safe write; a fixture
    recorded from VS Code 1.150.0; second run changes nothing, other groups, the apiKey
    reference and a symlink survive, a failing replace leaves the original byte-identical)
80. `feat(infra): read model entries from /v1/models (id, capabilities, context length)`
    (respx tests with the recorded local response; fake in `infrastructure/fakes/`; the 8B
    entry that shows no capability fields is a fixture)
81. `feat(app): doctor editor checks from /v1/models` (the always-on group above; pure checks
    over the entries; the decision table in §7 gets the new rows)
82. `feat(infra): deep editor probes (streamed chat, tool call, /v1/completions, /infill,
    preset id)` (status, JSON shape and SSE framing only; real-server cases are `slow`)
83. `feat(cli): 'doctor --deep' and the editor group in the output and --json`
84. DROPPED by the user (not built; backlog: verify the capability key with
    `llama-swap -validate` first). Was: `feat(app): the generated llama-swap config carries
    capabilities and context length` (optional, droppable: first verify the key name that `/v1/models` reads (research A5,
    `ModelCapConfig`, unverified) with a `slow` test against `llama-swap -validate` and a
    throwaway server, like commit 54; if it is not accepted, drop this commit, because
    `connect continue` reads the registry, not `/v1/models`, so nothing else depends on it).
88. `feat(cli): tab completion for model ids and presets` (Typer `autocompletion=` callbacks
    on the model arguments, registry read through the container; unit tests call the callbacks
    with a fake registry and check ids, then `<id>:<preset>` candidates; no new dependency or
    port; the bash `:` behavior above is checked by hand and recorded)
85. `docs: editor.md (Continue and Copilot setup, roles, what loads a model, tab completion),
    README, runtime.md, CHANGELOG; release v0.5.0` (also the walkthrough and the manual session
    of the DoD; last commit of 5a although its number is lower than 86-88)

Definition of done for 5a (on top of §8): a real Continue session on this machine, with the
printed config, shows chat, edit and apply working, and the llama-swap log shows the ids and
endpoints the research expects; the first manual session also tries Qwen3-8B as chat and as
autocomplete (FIM quality unverified, plus swap and contention) and records the result and
whether thinking output needs option B or C (decision 8); a Copilot Chat session with the
printed `connect copilot` fragment shows chat and agent working, and records the URL rule;
`crisol --model <TAB>` completion was tried in an interactive bash; the manual checks of
decisions 3 and 6 and everything that failed are recorded in `docs/editor.md`. Copilot Chat was
tried in a real VS Code session on 2026-12-19. Continue was tried the same day (chat works; agent edits failed; edit, apply and the 8B untested); that is moved to `docs/backlog.md` and the user is not pursuing it now.

**Decisions (answered 2026-12-18)** (from research section E; the user answered each one)
1. Code autocomplete (editor). No model is marked for autocomplete by default. The
   `autocomplete` editor role is supported on ANY registry model, so existing models can do
   autocomplete once marked, and `connect` prints an autocomplete entry only for marked
   models. The first manual editor session tries the existing Qwen3-8B as chat and as
   autocomplete. Rationale: tab completion fires on nearly every pause and, with one resident
   model on 8 GB and no `groups`, interleaving it with chat swaps the model each time (a
   `groups` entry would need its own ADR); FIM quality of Qwen3-8B is unverified and a
   dedicated model needs a download and a license choice. A small model that runs on
   integrated graphics or CPU, so PCs without a GPU can use it, is a later separate idea
   (backlog: it needs a CPU/Vulkan image, outside 5a).
1b. Shell tab completion for `crisol` (new request): commit 88 above. Rationale: model ids
   and `<id>:<preset>` names are long, and the registry already knows them.
2. Print only. The printed output includes instructions on what to copy and where (for
   Continue: paste under `models:` in `~/.continue/config.yaml`; for Copilot: where to open
   `chatLanguageModels.json`). Answered as print only; later the user asked for `--write`
   (commit 79 and the Copilot `--write`), which is opt-in and never runs without the flag.
   Rationale: writing touches files outside the repo, so printing stays the default.
3. Dummy `apiKey` `unused`: accepted (the value Open WebUI already uses). Whether Continue's
   `openai` provider starts with an empty key is unverified; checked in the real session.
4. API keys: deferred. No `apiKeys` in llama-swap now (ADR-0029). Rationale: Open WebUI and
   the probes would need the key and there is no remote client to protect against. The work
   is the placeholder Phase 8 (below) and a backlog entry.
5. Copilot Chat custom endpoint (VS Code BYOK): YES, a goal of 5a next to Continue (commits
   86, 87). It gives chat and agent mode, not inline suggestions (research). The URL rule
   (`/v1` at the end of the url) was verified against a file VS Code 1.150.0 wrote; the whole
   flow was tried on 2026-12-19 with Copilot Chat (Continue untested); tool-call quality is UNVERIFIED.
6. `tool_use` capability generated when `--jinja` is on: accepted. `docs/editor.md` says agent
   quality with an 8B Q4 model is unverified, and the manual session tests it. The capability
   can be turned off per model.
7. Presets: base models only in the dropdown by default; `--presets` opts in, as ONE flat list
   with names that distinguish them ("Qwen3 8B" and "Qwen3 8B · long", model and preset
   adjacent). Rationale: choosing a preset swaps the resident model; Continue offers no
   two-level dropdown as far as known (unverified), so that is out of scope.
8. Thinking (ADR-0021 `think` switch): option A, leave as is. After the first editor session
   decide whether B (switch thinking off for the editor) or C (both entries) is needed. How
   Continue shows reasoning output is unverified.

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

Status: **DRAFT for the user's review, nothing built (2026-12-19).** All decisions below
were answered by the user on 2026-12-19; the commit list, numbering and versions are
proposals. Research and spike record:
[`docs/research/phase-6-benchmarks.md`](research/phase-6-benchmarks.md).

#### Goal

Choose the default model and preset with data measured on this machine, and keep the
numbers so later runs can be compared. Step 1 hardens `crisol bench` (repeats, memory
baseline, preset comparison, a report). Step 2, only if Step 1 works and the user still
wants it, adds small quality checks copied from public sets.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** the project objective of a local AI platform whose defaults are
  chosen by measurement, not by guess (`qwen3-1.7b-q8_0` is the default today without a
  recorded comparison).
- **Use case or feature:** a platform feature. It measures Crisol's own models and
  presets through its own endpoint. It needs nothing from another project and adds no
  other project's logic (ADR-0031, keep Crisol lean).
- **Smallest capability:** repeated, comparable speed and memory numbers per model and
  preset, stored in an append-only CSV, with a side-by-side table. Quality checks are
  Step 2 and optional.
- **Existing tools considered:** `llama-bench` (manual cross-check only, never in
  tests), `lm-evaluation-harness` (optional external cross-check, separate
  environment), `llama-perplexity` (cut: it does not rank different models), and the
  public sets IFEval, GSM8K and BFCL (copied in Step 2). See the research doc, section 5.
- **Spikes done (2026-12-19, this machine, recorded in the research doc):**
  S1 tool calls through llama-swap (4 of 5 right tool in both modes, `timings` present);
  S2 VRAM polling adds nothing (maximum equals the post-case reading within about 5 MiB;
  idle baseline 448 MiB); S3 variance over 11 runs (generation spread about 1 percent on
  the 1.7B, about 10 percent on the 8B; prompt speed from the long case only; the
  `agent` preset costs about 1.5 GB more VRAM and its fingerprint differs; this closes
  spike S5, presets route correctly); S4 the iGPU exists (Intel UHD Graphics 630, Mesa
  Vulkan works) and is deferred. UNVERIFIED: that `system_fingerprint` is the llama.cpp
  build id.
- **Definition of done:** below ("Phase 6 DoD").
- **What would make us cut it:** if variance or run time makes Step 2 impractical, stop
  after Step 1; if a license forbids a copy, that item is dropped, and only then is the
  user asked about a small authored set; if three repeats do not give stable speeds on
  the real stack, report that and stop.

#### Decisions (user, 2026-12-19)

1. **Scope B-reduced.** Step 1 (core, release `v0.6.0`): harden
   `crisol bench`, VRAM baseline plus post-case reading, preset comparison, report.
   Step 2, only if Step 1 works and the user still wants it: copied public subsets.
2. **No tests authored by the assistant in Phase 6.** Speed, memory and presets are
   measured through the real endpoint with the existing fixed prompts. Step 2 copies
   (IFEval, GSM8K, BFCL). Only if none of them works, the user is asked about a small
   authored set. Reason: a public item has a known license, a published scoring rule and
   numbers others have reported; an item written here has none of that.
3. **Quality evals** (lm-eval, perplexity, KL) cut to the backlog. `lm-evaluation-harness`
   is an optional external cross-check, in its own environment. `llama-bench` is a manual
   cross-check only and never runs in tests.
4. **Integrated graphics deferred** (backlog, merged with "small model for PCs without a
   GPU"). This machine has an Intel UHD Graphics 630 with a working Mesa Vulkan driver
   (checked with `lspci` and `vulkaninfo`, 2026-12-19). It would need a Vulkan llama-swap
   image, device access in the container and a second `HardwareDetector` adapter beside
   `nvidia_smi.py`. Whether it beats the CPU is unmeasured.
5. **A real MoE model deferred** (needs a model and license choice).
6. **Results storage:** append-only CSVs under `~/.local/share/crisol/`, never
   overwritten; each row carries model, preset id (`model` or `model:preset`), think,
   ctx, date and llama.cpp build. Summaries are written by hand in `docs/runtime.md`.
7. **Presets are compared side by side with the base model**, because the user wants to
   know how presets affect performance.
8. **Thinking models:** `--think/--no-think` is recorded and the answer length is
   reported separately.
9. **No new dependencies, sync only, `rich` for tables.** The tool-eval and quality CSVs
   are separate files from `bench.csv`, which stays readable by `crisol model show`.
10. **Default model for now:** the lightest available, `qwen3-1.7b-q8_0` (already the
    default). Phase 6 ends with an ADR that confirms or changes it from the data.
11. **Phase 10 later reuses this harness and CSV.**
12. **Step 2 decisions (user, 2026-12-19).**
    - IFEval: our own checks for the simple string-rule ids only (the 20 listed as
      easy, including `number_words` counted with `re.findall(r"\w+")`). Prompts that
      need `langdetect` or `nltk` are dropped. No new dependency. Strict scoring only.
    - GSM8K: the prompt asks the model to end with `#### <number>`. The answer is that
      number; if the marker is missing, the last number in the text.
    - BFCL: 30-50 items from `simple_python` and `multiple`, from the GitHub v4 files
      pinned to one commit hash. Types are converted to JSON Schema (`dict` to `object`,
      `float` to `number`, `tuple` to `array`, `any` unconstrained) and the conversion
      is marked as a modification. Dotted function names are escaped for the request and
      mapped back when checking.
    - The license summary in the research note is accepted.
    - The Step 2 pieces are built in parallel branches and merged.

#### Composition of the bench

| What is measured | How | Source of the items | Authored here? | Step |
|---|---|---|---|---|
| Generation speed (tok/s) | Median and spread of 3 repeats after a warmup, through the real endpoint | Existing `short` and `long` prompts (`config/bench/prompts.yaml`) | No (already in the repository) | 1 |
| Prompt speed (tok/s) | `long` case only; the `short` value is flagged as not meaningful | Existing `long` prompt | No | 1 |
| Prompt-eval time (`ttft_s`) and wall time to the first token | Server `prompt_ms` kept under a documented name; client-side wall time added | Existing prompts | No | 1 |
| Model load time | Time of the first call after `unload_all`, if it can be separated (UNVERIFIED) | Existing prompts | No | 1 |
| Memory (VRAM) | Idle baseline before the run plus one reading after each case; named as such, not a peak | Hardware port, existing | No | 1 |
| Preset effect | Same measures for `model` and `model:preset`, shown side by side with the base | Registry presets | No | 1 |
| Answer length and think | Completion tokens reported separately; `--think/--no-think` recorded | Existing prompts | No | 1 |
| Instruction following | Count of pass over about 60-100 prompts, ported easy checkers | IFEval subset (Apache 2.0, license text to read first) | No (copied, with attribution and a NOTICE) | 2 |
| Math reasoning | Count of pass over about 50 problems | GSM8K sample (MIT, VERIFIED 2026-12-19) | No (copied, with attribution) | 2 |
| Tool selection and arguments | Right tool and valid arguments over copied simple and multiple items, native `tools` | BFCL items (Apache-2.0, VERIFIED 2026-12-19; counts and format in the research page) | No (copied, with attribution and a NOTICE) | 2 |

#### The two steps

**Step 1 (checkpoint A, release `v0.6.0`).** Everything is measured through
the real endpoint. A CSV with an old header must still be read, and `crisol model show`
must keep working (tested with an old-format fixture).

**Step 2 (checkpoint B, provisional, only after the user confirms).** Copied public
subsets with counts and confidence ranges. Cut if Step 1 shows that variance or run time
makes it impractical. Licenses and formats of the three sets:
`docs/research/phase-6-eval-sources.md`.

#### Commits (numbering continues after 90; 91 and up are free again)

Each commit is one behavior, test first, no port unless first used here (none is
planned). Every commit title is a proposal. Commits marked (provisional) may change after
the user's review.

*Step 1, checkpoint A:*

91. `feat(domain): BenchResult records think, ctx, preset, memory baseline and server build`
92. `feat(bench): CSV schema version with an additive header migration` (old-format fixture; old rows still read; `crisol model show` still works)
93. `feat(openai_compat): read the server build from system_fingerprint` (UNVERIFIED that it is the build id; verify first, else leave the column empty)
94. `feat(bench): warmup and repeats with median and spread` (3 repeats by default)
95. `feat(bench): VRAM baseline and a post-case reading with honest names` (the old column stays readable)
96. `feat(bench): prompt-eval time documented, wall time to first token and load time added` (load time only if it can be measured)
97. `feat(cli): bench --repeat and --think/--no-think`
98. `feat(cli): bench checks that a model:preset id exists`
99. `feat(cli): bench several models or presets in one run`
100. `feat(cli): bench report, a table by model, preset and fingerprint beside the base model`
101. `test(slow): bench against a throwaway llama-swap on another port` (never the user's stack on 8080)
102. `docs: runtime.md bench procedure, architecture.md, CHANGELOG, ADR-0032; release v0.6.0`

*Step 2, checkpoint B (built on `phase-6b`; the titles below are the plan's, the built ones differ slightly):*

103. `docs: license and format checks for IFEval, GSM8K and BFCL, recorded` (docs only; before any copy)
104. `feat(domain): eval item and eval result types`
105. `feat(config): IFEval subset with attribution and NOTICE`
106. `feat(app): IFEval checkers (the easy ones)`
107. `feat(config,app): GSM8K sample and answer check`
108. `feat(config,app): BFCL-derived tool items and check` (or the user's decision on an authored set)
109. `feat(app,cli): bench eval with its own CSV`
110. `feat(app): paired item-by-item comparison with a confidence range`
111. `docs: ADR-0033 default model from the data, runtime.md summary, CHANGELOG; release v0.6.1` (built as the release commit; the default stays `qwen3-1.7b-q8_0` and the real comparison is deferred, see ADR-0033)

Extra commits of Step 2 that the plan did not list:
- `91c3f54 feat(openai_compat): send tools and read tool calls` (tool-call support in
  `ChatRequest.tools` and `ToolCall`, needed by the BFCL items).
- `3ac369a feat(cli): bench eval report, pass counts with ranges by model and preset`.
- `71d8dc9 feat(cli): bench eval compare, paired item-by-item with a confidence range`.
- The review fix batch of checkpoint B: `cfb70f6` (exact sign test for
  "distinguishable"), `7d8b70f` (truncated replies marked, prompt cache off),
  `a3b0a9a` (the `run_id` column, so a run is one `bench eval` entry and not a block of
  rows without a repeated item id), `4cbc5ec` (one write per append, foreign headers
  refused on read), `3e76540` and `b94366d` (the `--jinja` note and hint, the BFCL
  optional rule, one detail helper), `69d5995` (pinned upstream commits), then the
  boundary tests from the mutation pass.
- Further fix batches of checkpoint B: the review of the eval messages and the boundary
  tests of the checkers, the report and the CLI (`5d580c8`, `a3b3668`, `169e922`,
  `a08b36f`, `b33ee43`, `7e6498d`, `9e9d7e8`, `38f59bf`, `5fd1a35`, `ceb7aba`), the
  refactor that decides "distinguishable" by the sign test alone (`5e2949b`) and the
  tool-call merging tests (`bd9128c`).

Confidence arithmetic for 110 (half-width of a 95 percent interval near 50 percent,
1.96 x sqrt(p(1-p)/n)): n=30 about 18 points, 50 about 14, 100 about 10, 541 about 4.
Differences under about 10 points on 100 items are noise unless paired.

#### Checkpoints

- **A:** 91-102 (`v0.6.0`). CI green on GitHub, `crisol-reviewer`, `mutation-checker`,
  `make mutate FILES=<changed modules>`, `docs-auditor`, a walkthrough in
  `docs/walkthrough/`, then the report.
- **B:** 103-111 (`v0.6.1`), same checks, only after the user confirms Step 2.
- Live runs (101, and the real runs that fill the numbers in `docs/runtime.md`) need the
  user's GPU free; the user leaves the PC for them and is told when it is free again.

#### ADRs

- ADR-0032: bench CSV schema (version, additive migration, preset id, columns) and the
  VRAM method (baseline plus one post-case reading, no polling), from spike S2.
- ADR-0033 (Step 2): the default model confirmed or changed from the data, and which
  public sets were copied with their licenses.

#### Phase 6 DoD

The template in `docs/dod.md`, plus:
- [x] Spikes recorded in the research doc (done: S1-S4)
- [x] An old-format `bench.csv` is still read; `crisol model show` still works
- [x] No unit test asserts on model output
- [ ] `make check` green, CI green on GitHub
- [ ] `mutate`, `crisol-reviewer`, `mutation-checker`, `docs-auditor` and a walkthrough at each checkpoint
- [ ] Preset-versus-base table in `docs/runtime.md` from real runs, with the llama.cpp build (deferred 2026-12-19: the full eval is too slow with thinking on; one entry, `qwen3-1.7b-q8_0`, is recorded)
- [ ] Backlog updated (iGPU, MoE, quality evals, `llama-bench` cross-check, optional authored set)
- [x] The ADR on the default model (Step 2), or a note that Step 2 was not done and the default is unchanged (ADR-0033: default unchanged, comparison deferred)

#### Risks

- **Run time and GPU use:** repeats, warmup and cold loads make a full comparison take a
  long time and occupy the GPU. Mitigation: 3 repeats, a model list chosen by the user.
- **Noise:** one unexplained 108.9 tok/s outlier in S3; the first 8B run was about 5
  percent above the next two. Mitigation: median and spread, not a single value.
- **`system_fingerprint` may not be the build id** (UNVERIFIED). The column stays empty
  rather than guessed.
- **Load time may not be separable** from prompt processing from the client side
  (UNVERIFIED). It is dropped if it cannot be measured honestly.
- **Licenses and formats of IFEval, GSM8K and BFCL** were checked on 2026-12-19: Apache-2.0,
  MIT and Apache-2.0 (VERIFIED, `docs/research/phase-6-eval-sources.md`), and each folder
  under `config/bench/` carries its attribution. The scoring rules ported from the
  originals are not all ported (UNVERIFIED against real use; see the module docstrings).
- **Small samples:** a 50-item sample cannot rank close models; the report prints counts
  and intervals, never a bare percentage.
- **Thinking models** can spend `max_tokens` on thinking and truncate answers; answer
  length is reported and truncation is labeled.
- **Scope growth:** Step 2 can stop at any commit; Phase 10 reuses the harness later.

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

Status: **PLAN APPROVED by the user (2026-12-20, all open questions answered); built and released as `v0.8.0` (2026-12-20); the first baseline is in `docs/perf-baseline.md`. Two gaps stay open: `cli.ui_start` has no row (refused) and the tooling `check`, `mutate` and CI timings are not taken.** Execution order
(user, 2026-12-20): this phase runs FIRST after Phase 7 and is tagged `v0.8.0`, so the
baseline is the "before" of the consolidation; Phase 9 runs after it and is tagged
`v0.9.0`. Commit numbers (207-239) are stable slots that continue Phase 9's range; they
do not follow the execution order. Commit titles are proposals.

#### Goal

Find where the time and memory go, with numbers, so later improvements are aimed at a real
bottleneck. It measures the project as a system and its tooling, not the models: Phase 6
measures models (tok/s, TTFT, quality) and Phase 7 tunes server settings; Phase 10 times
Crisol's own commands, the load, unload and swap of a model through the real stack, the
memory of the CLI process and the GPU, and the time of `make check`, `make mutate` and CI.
It optimizes nothing; it writes a baseline and a report.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** a platform whose speed is known, not guessed (the backlog item
  "Execution-time measurement" and "Per-call timeouts: revisit with the timing data").
- **Use case or feature:** a platform feature plus a developer tool. It needs nothing
  from another project.
- **Smallest capability:** one CSV of timings, one command to fill it, one report that
  compares a run with the baseline. No tracing, no profiler UI, no dashboard.
- **Existing tools considered:** `python -X importtime` (import time, used as is),
  `time`, `hyperfine` (an external binary, rejected: not installed everywhere and one more
  thing to explain; our probe is a loop of `subprocess` calls with `time.perf_counter`),
  `cProfile` (kept as a manual step after the report points at a command), `py-spy` and
  `scalene` (rejected: new tools; manual use only), `llama-bench` (a manual cross-check, it
  bypasses llama-swap), and the Phase 6 harness for tokens/s and first token.
- **Spikes needed (need the user's GPU; listed under "Spikes"):** P1 the cost of one model
  swap, P2 how much `nvidia-smi` itself costs per call, P3 run-to-run spread of the CLI
  startup.
- **Definition of done:** below ("Phase 10 DoD").
- **What would make us cut it:** if the spread of a probe is larger than any difference we
  could act on, report that and stop; if a probe needs root or a restart of the user's
  stack without asking, it is dropped.

#### Decisions already made (user, 2026-12-19/20)

1. Order (2026-12-20): after Phase 7 comes this phase (`v0.8.0`), then Phase 9
   (`v0.9.0`), then a backlog review. The first baseline is taken on the Phase 7 code,
   before any consolidation, and Phase 9 re-runs it as its "after".
2. The PC is the user's personal machine: FAST runs only. A sitting is at most about 20
   minutes, says how long it will take and asks first; the GPU sitting is separate from
   the sittings that need no GPU.
3. CLI only, sync code, standard library only. No new dependency without an ADR.
4. It reuses Phase 6's harness and CSV conventions (header is the schema, append-only,
   `read` by column name) instead of a second harness.

#### What we measure

| Group | Probe | How | GPU |
|---|---|---|---|
| CLI | startup of `crisol --help` and `crisol --version` | N subprocess runs, wall time | no |
| CLI | import time per module | one `python -X importtime` run, parsed to the top 15 | no |
| CLI | `doctor`, `doctor --deep`, `connect continue`, `model apply`, `model list`, `ui start` (to ready, then stop) | subprocess wall time against the real stack, one at a time | stack up, model not needed |
| Stack | model load, unload, swap between two models | `RuntimeControl` and one tiny chat request through the provider, timed | yes |
| Stack | first token (wall) and tokens/s | the Phase 6 `bench` runner, read back from `bench.csv`; not re-implemented | yes |
| Memory | RSS peak of the `crisol` process per command | `resource.getrusage` of the child | no |
| Memory | VRAM before, after load, after unload | `HardwareDetector` | yes |
| Tooling | `make check` (lint, types, imports, tests), `make mutate` for one fixed module | wall time of a subprocess, 3 runs | no |
| Tooling | the slowest 20 tests (`pytest --durations=20`) and the total of the fast and the slow suite, so test speed is measured as a first-class part of the project (user, 2026-12-20) | wall time of a subprocess, 3 runs | no |
| Tooling | CI time per job | `gh run list --json` of the last 20 runs on `main`, read only | no |

Every probe reports N, min, median and max. The median is the figure; the range says
whether a difference is real. A probe never runs the first time without one warmup run
discarded, and it says so.

#### How: a command or a script? (decision, justify)

Decision: TWO entry points, split by who needs them.

- `crisol perf` (a CLI group: `perf run`, `perf report`, `perf compare`) for everything
  about Crisol at run time: CLI timings, load, swap, first token, memory. A user can time
  their own stack with it, so it belongs in the product, and it reuses the ports
  (`RuntimeControl`, `LLMProvider`, `HardwareDetector`) and the bench runner.
- `scripts/perf_tooling.py` (stdlib, run by `make perf-tooling`) for `make check`,
  `make mutate` and CI time. These measure the developer's tools, mean nothing to a user
  of the CLI, and need `make`, `uv` and `gh`; shipping them in the CLI would be dead code
  for everyone but us. It writes rows in the SAME CSV with `group=tooling`.

Alternative not chosen: everything as scripts. It is simpler, but the runtime probes then
duplicate the wiring that `bootstrap.py` already builds and are untested like the rest of
the code. In one sentence: the script times the developer's tools (`make check`,
`make mutate`, CI) and `crisol perf` times the product, and both write the same
`perf.csv`. Alternative not chosen: everything in the CLI; it would put `make` and `gh` calls
in the shipped package.

#### The CSV (`~/.local/share/crisol/perf/perf.csv`, header is the schema)

Columns: `timestamp, git_sha, crisol_version, machine (cpu, ram, gpu, driver), llama_swap
build, group, probe, n, warmup, min_s, median_s, max_s, rss_peak_mb, vram_mb, status,
note`. Append-only; a missing column reads as unknown (the rule of `results_csv.py`);
appending to an older file rewrites it with the current header. A baseline is a set of rows
tagged by `git_sha`; `perf compare A B` prints median and range of each probe for two
commits and marks a change only when the ranges do not overlap.

#### Baselines and the report

`crisol perf report` prints one table per group, sorted by median, with the range, and
writes `docs/perf-baseline.md` ONLY when told (`--write-doc`); the baseline file records the
machine, the build and the date. Reports never say "slow" or "fast"; they give numbers and
the ratio to the baseline. The first baseline is taken before any optimization and is the
reference of the phase.

#### Pieces for parallel build

One branch `phase-10`, one worktree per piece off it after the foundation, `git merge
--no-ff`, one PR (the method of Phase 6 Step 2 and Phase 7). A piece touches ONLY its
files; `bootstrap.py`, `main.py`, `fakes/__init__.py`, `CHANGELOG.md`, `domain/ports.py`,
`pyproject.toml` and every `__init__.py` belong to F or I or Z. No new port is expected.

| Piece | Commits | Files (owned) | Depends on | Can run with |
|---|---|---|---|---|
| F Foundation | 207-208 | `domain/perf.py` (probe, sample, summary records), `application/perf/__init__.py`, `entrypoints/cli/perf.py` (empty group shell), `tests/unit/domain/test_perf.py` | none | nothing (first) |
| T Timing core | 209-211 | `application/perf/{timer,stats}.py` (injected clock, warmup, min/median/max, parse of `-X importtime`) and tests | F | C, P1, P2, P3, W |
| C CSV | 212-214 | `application/perf/perf_csv.py` (header is the schema, append, read, upgrade) and tests | F | T, P1, P2, P3, W |
| P1 CLI probes | 215-218 | `application/perf/cli_probes.py` (subprocess startup, import time, doctor, connect, model apply, ui start) and tests with a fake runner | F, T | C, P2, P3, W |
| P2 Stack probes | 219-222 | `application/perf/stack_probes.py` (load, unload, swap through `RuntimeControl` and `LLMProvider`; first token and tok/s read from the bench runner result) and tests on the fakes | F, T | C, P1, P3, W |
| P3 Resource probes | 223-225 | `application/perf/resource_probes.py` (RSS of a child, VRAM before and after through `HardwareDetector`) and tests | F, T | C, P1, P2, W |
| W Tooling script | 226-228 | `scripts/perf_tooling.py`, `tests/unit/scripts/test_perf_tooling.py`, `Makefile` target `perf-tooling` (only this file edits the Makefile) | F (record shape) | all |
| R Report and compare | 229-231 | `application/perf/{report,compare}.py` and tests | F, C | T, P1-P3, W |
| K CLI | 232-234 | `entrypoints/cli/{perf_run,perf_report,perf_compare}.py` and tests (against fake tools) | F | all |
| Q Profile and tooling extras | 240-246 | `application/perf/{profile,profile_csv}.py`, `scripts/mutate_progress.py`, `entrypoints/cli/perf_profile.py` and tests; the profile record is added to `domain/perf.py` by Q after F merges | F, C | T, P1-P3, W, R, K |
| I Integration | 235-237 | `bootstrap.py`, `entrypoints/cli/{main,perf}.py`, `infrastructure/fakes/__init__.py`, `tests/unit/test_bootstrap.py`, `tests/integration/test_perf_flow.py` | every piece | nothing |
| Z Release | 238-239 | `README.md`, `docs/*`, `docs/perf-baseline.md`, `CHANGELOG.md`, `pyproject.toml`, `src/crisol/__init__.py` | I and the sittings | nothing |

Dependency graph: `F`, then `T C P1 P2 P3 W R K` in parallel, then `I`, then the baseline
sittings, then `Z`. Practical number of coders: four to six; W, C and P3 are small and
go to whoever finishes first.

#### Spikes (the user's GPU free, one sitting of about 20 minutes; docs-only commits)

Recorded in `docs/research/phase-10-spikes.md` before P2 merges.

- **P1** One swap between the 1.7B and the 8B (and back): seconds to the first token,
  and whether the first call after a swap differs from the second. Cut: if a swap takes
  over 60 s the swap probe runs once per sitting and says so.
- **P2** The cost of one `nvidia-smi` call (20 reads), so the VRAM probe's own time is
  subtracted or at least reported.
- **P3** Startup of `crisol --help`, 20 runs, to see the spread before choosing N.
- **P4** The cost of profiling: `crisol --help` and `tune plan`, 10 runs each with and
  without `cProfile`, to report the overhead factor beside every profile table (no GPU).

#### Per-function profile (user, 2026-12-20)

Goal: know which functions take the most time and which are called most often, so the total
execution time can be cut by aiming at the slowest or at the most recurring one.

- Tool: the standard library `cProfile` and `pstats` (no dependency). A command runs in the
  same process under `cProfile.Profile()`; the stats give, per function, `ncalls`,
  `tottime` (own time) and `cumtime` (with its callees).
- What is profiled (no GPU): `crisol --help`, `doctor`, `connect continue`, `tune plan` and
  `tune report` on the shipped example and a recorded fixture, `bench report` and the eval
  scorers on recorded results, and the fast test suite once (`python -m cProfile` around
  pytest), which shows which application functions dominate the suite time. A load or swap
  profile (GPU) shows mostly time waiting in `httpx`; that is reported as such.
- Output: `perf profile <command>` and `perf report --profile` print two tables, the top 20
  by own time and the top 20 by call count, each row `module:function:line`, `ncalls`,
  `tottime`, `cumtime`, share of the total. Rows go to `profile.csv` next to `perf.csv`
  (header is the schema).
- Honesty rule: profiling slows the run (spike P4 measures by how much), so the table ranks
  functions and is never read as real seconds; the real seconds come from the timing probes.
- Slowest tests: `pytest --durations=20` of the fast suite and the suite total, in `perf.csv`
  with `group=tooling`.
- Mutation progress: `scripts/mutate_progress.py` wraps `make mutate`, prints modules done
  of total, mutants tested of total, elapsed time and the time left from the rate so far,
  and writes a per-module timing log.

#### Sittings (what needs the user and how long)

| Sitting | Needs | Length | What runs |
|---|---|---|---|
| 1, no GPU | nothing special | about 10 min | CLI startup, import time, memory, `make check` x3 |
| 2, stack up, no model load | Docker stack running | about 5 min | `doctor`, `doctor --deep`, `connect`, `model apply`, `ui start` |
| 3, GPU | free GPU, the 1.7B (and the 8B for swap) | at most 20 min | load, unload, swap, first token and tok/s via the bench runner with `--repeats 3` |
| 4, tooling, no GPU | `gh` logged in | about 10 min | `make mutate` of one fixed module, CI times |

Each sitting says its length and asks before it starts; a stopped run resumes by appending
and the report ignores a partial probe (it shows N). Nothing long runs unless the user
schedules it.

#### Commits (numbering continues Phase 9's range, 207-239, although this phase runs first; titles are proposals)

*Built titles differ from the proposals (the commit titles below are the plan's; see `git log` for the built ones).*

*F Foundation:*

207. `feat(domain): perf probe, sample and summary records`
208. `chore(perf): empty package and an empty perf command group`

*T Timing core:*

209. `feat(perf): timer with an injected clock and a discarded warmup`
210. `feat(perf): min, median and max of repeated timings`
211. `feat(perf): parse python -X importtime output into per-module times`

*C CSV:*

212. `feat(perf): perf.csv, header is the schema, append one row per probe`
213. `feat(perf): read perf.csv by column name, missing columns read as unknown`
214. `feat(perf): upgrade an older perf.csv header and pad its rows`

*P1 CLI probes:*

215. `feat(perf): time the startup of crisol --help and --version in a child process`
216. `feat(perf): import-time probe, the 15 slowest modules`
217. `feat(perf): time doctor, doctor --deep and connect against the running stack`
218. `feat(perf): time model apply and ui start to ready`

*P2 Stack probes:*

219. `feat(perf): time a model load through RuntimeControl and one tiny chat request`
220. `feat(perf): time a model unload`
221. `feat(perf): time a swap between two models`
222. `feat(perf): first token and tokens/s read from a bench runner result`

*P3 Resource probes:*

223. `feat(perf): peak resident memory of a child crisol command`
224. `feat(perf): VRAM before load, after load and after unload`
225. `feat(perf): refuse a GPU probe when other programs hold GPU memory`

*W Tooling script:*

226. `feat(scripts): time make check three times, per step`
227. `feat(scripts): time make mutate for one fixed module`
228. `feat(scripts): CI time per job from gh run list, read only; make perf-tooling`

Candidate additions (user, 2026-12-20; not numbered yet, the numbers 207-239 may shift when they are
planned in detail): a probe of the slowest tests and the suite totals, and a progress line with a
remaining-time estimate and a per-module timing log for `make mutate` and the mutation checker (a
run took over an hour with no way to tell slow from stalled). Tests are part of the project, and a
faster suite means faster iteration, so their speed belongs in the baseline that Phase 9 re-runs.

*R Report and compare:*

229. `feat(perf): report one table per group with median and range`
230. `feat(perf): compare two commits, a change only when the ranges do not overlap`
231. `feat(perf): write docs/perf-baseline.md on request`

*K CLI (against fake tools):*

232. `feat(cli): perf run asks first, says the length and whether the GPU must be free`
233. `feat(cli): perf report`
234. `feat(cli): perf compare`

*I Integration:*

235. `feat(bootstrap): build the perf tools from the pieces`
236. `feat(cli): register the perf group`
237. `test: whole perf flow on fakes (run, report, compare)`

*Z Release:*

238. `docs: runtime.md performance section, perf-baseline.md from sittings 1 to 4, README, backlog`
239. `chore: CHANGELOG and version 0.8.0`

*Q Profile, slow tests and mutation progress (added 2026-12-20; numbered after 239 so the
slots 207-239 stay stable):*

240. `feat(domain): function profile record with calls, own time and cumulative time`
241. `feat(perf): run a command in process under cProfile and read the stats, runner injected`
242. `feat(perf): top functions by own time and by call count, with the profiling overhead`
243. `feat(perf): profile.csv, header is the schema, append and read by column name`
244. `feat(perf): slowest tests and suite totals from pytest durations`
245. `feat(scripts): mutate progress line, remaining-time estimate and per-module timing log`
246. `feat(cli): perf profile and perf report --profile`

#### Tests

Per commit, test first. No test measures real time: the clock is injected and scripted,
subprocesses are a fake runner, `RuntimeControl`, `LLMProvider` and `HardwareDetector` are
the existing fakes. Hand-computed medians and ranges, a fixed `-X importtime` text sample,
a CSV file written by an older header, the refusal when foreign GPU memory is held, and
`perf run` refusing without the user's yes. The slow tests (marked `@pytest.mark.slow`)
run one probe of each group on the user's stack, only in sitting 3, never in CI.

#### Checkpoints

- **A:** 207-234 (foundation, pieces, CLI shells). CI green on GitHub, `crisol-reviewer`,
  `mutation-checker`, `make mutate FILES=<changed modules>`, `docs-auditor`, walkthrough.
- **B:** 235-237 (integration), same checks. Then sittings 1 to 4 with the user.
- **C:** 238-239 (baseline and release `v0.8.0`). The baseline `perf.csv` rows (tagged
  with the `git_sha`) are the input Phase 9 needs before it starts.

#### ADRs

One ADR at the start of F: "Performance measurement: a `perf` command for the runtime and a
script for the tooling, one CSV" (the decision above). No other.

#### Phase 10 DoD

The template in `docs/dod.md`, plus:
- [x] Spikes P1-P4 recorded in `docs/research/phase-10-spikes.md`
- [x] No new port and no new dependency (`uv.lock` unchanged apart from the version)
- [x] No unit test depends on real time; the clock and the runner are injected
- [x] `perf.csv` header is the schema, an older header is upgraded (tested)
- [x] `perf run` asks first and refuses a GPU probe with foreign GPU use (tested)
- [ ] A baseline for every probe group exists in `docs/perf-baseline.md` with machine,
      build, date, N and range. PARTLY: cli, stack, swap, memory and the fast-suite
      tests have rows (N 1 to 7); `cli.ui_start` has no row (refused) and the
      tooling `check`, `mutate` and CI timings are not taken.
- [ ] `perf profile` ranks functions by own time and by call count (stdlib `cProfile`),
      with the overhead factor from spike P4; the fast test suite is profiled once PARTLY: the command exists and is tested; no profile of the fast suite is recorded in the baseline.
- [x] Slowest tests and the mutation progress line exist and are documented
- [x] `docs/runtime.md` says how to run each sitting and how long it takes
- [x] The backlog items "Execution-time measurement" and "Per-call timeouts" are updated
      with the numbers
- [x] `make check` green, CI green on GitHub, mutation and docs checks at each checkpoint

#### Risks

- **Noise larger than the change we look for.** Mitigation: warmup discarded, N and range
  shown, `compare` marks only non-overlapping ranges, spike P3 sets N.
- **The user's other work on the PC** disturbs timing and the GPU. Mitigation: a GPU
  probe refuses when foreign GPU memory is held; sittings are scheduled; each row keeps
  the note.
- **Measuring changes the measurement** (`nvidia-smi` calls, subprocess start). Mitigation:
  spike P2 and the cost is reported beside the VRAM figure.
- **First call after a swap is cold** (page cache). Mitigation: the swap probe records the
  first and the second call apart.
- **The tooling script depends on `make`, `uv`, `gh`.** Mitigation: it checks each is
  present and says what is missing; it is not part of `make check` or CI.
- **Scope growth into optimizing.** Mitigation: the phase ends with a baseline and a
  ranked list of bottlenecks; every fix is a later plan.

#### Out of scope

Optimizing anything, tracing and external profilers (the stdlib `cProfile`
per-function profile is in scope, see above), a dashboard or web UI, model quality (Phase 6), setting tuning (Phase 7),
long runs, CPU-only or other GPU vendors, remote machines, `llama-bench` in tests, a second
CSV harness, and any dependency.

#### Open questions for the user

Answered 2026-12-20:

1. **Order:** this phase first (`v0.8.0`), then Phase 9 (`v0.9.0`).
2. **`crisol perf` plus a script:** both, same `perf.csv` (see "How: a command or a
   script?").
3. **Models for load and swap:** the 1.7B and the 8B for now (a swap needs two); lighter
   models are the backlog item "Lighter models for measurement runs".

Answered 2026-12-20 (the user accepted every recommendation):

4. **N per probe:** 7 for CLI probes, 3 for load and swap, 3 for `make check`; spike P3 may
   change it.
5. **Where the baseline lives:** `docs/perf-baseline.md` in the repository (small, dated,
   with machine); the CSV rows stay in `~/.local/share/crisol/perf/`.
6. **CI time:** read from `gh run list`; skipped silently when `gh` is absent.
7. **Version:** `v0.8.0` (a new command).
8. **Code of the baseline:** the latest `main` (v0.7.1 plus this phase's `perf` code); each
   row keeps the git SHA.
9. **Per-function timing (user, 2026-12-20):** measure the time per method and function, to
   find the slowest and the most called ones. See "Per-function profile" below.
10. **Two additions:** the slowest-tests probe and the mutation progress line are in this
    phase (commits 240-246 below).
11. **Stack for the load, swap and `ui start` probes:** the real stack on port 8080, only
    inside the GPU window, restoring `config/models.yaml` and the generated llama-swap
    config afterwards; never the user's own `open-webui` container on port 3000.
12. **CPU runs** (`make check` x3, `make mutate` of one small fixed module, the profile of
    the fast test suite): `nice -n 19`, each capped at 10 minutes.
13. **GPU window:** once this plan is merged, 40 minutes (spikes and sitting 3) plus 5
    minutes for the live `tune noise` run left open in 0.7.1 (status, 2026-12-20: the live
    run at limit 300 was done and every run was dirty; the example now sets 1000, which
    should not mark runs dirty on a desktop session; a re-run at 1000 is still open),
    hard stop, the stack left idle. Nothing else on the GPU may be running; the desktop
    (about 700 MiB) is fine.
14. **Autonomy while the user is away:** when the build is done, the coordinator merges the
    PR and tags `v0.8.0` without asking if CI is green, the reviewer has no HIGH finding,
    the mutation survivors are triaged and the baseline is recorded; otherwise it stops and
    waits. When a stop condition fires, independent pieces continue and the blocked one is
    parked and reported.
15. **Parallel coders:** at most 4, six only for small independent pieces; the coordinator
    cannot see the token budget, so it stays frugal unless told the reset is near.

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

```toml
[project]
name = "crisol-ai"                  # distribution name; import package and CLI stay `crisol` (ADR-0017)
version = "0.1.0"
description = "Local LLM platform: chat, reflection loop, OpenAI-compatible surface over llama.cpp."
readme = "README.md"
requires-python = ">=3.12"
dependencies = [
  "typer>=0.12",
  "rich>=13.7",
  "httpx>=0.27",
  "pydantic>=2.7",
  "pydantic-settings>=2.3",
  "pyyaml>=6.0",
  "psutil>=5.9",
  "fastapi>=0.111",   # server (deferred, ADR-0022); kept in core to avoid extras complexity
  "uvicorn>=0.30",
]

[project.scripts]
crisol = "crisol.entrypoints.cli.main:app"

[dependency-groups]
dev = [
  "pytest>=8.2",
  "pytest-cov>=5.0",
  "respx>=0.21",
  "ruff>=0.5",
  "mypy>=1.10",
  "types-PyYAML",
  "types-psutil",
  "import-linter>=2.0",
  "openai>=1.30",     # compatibility test only
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[tool.hatch.build.targets.wheel]
packages = ["src/crisol"]

[tool.ruff]
line-length = 100
target-version = "py312"
src = ["src", "tests"]

[tool.ruff.lint]
select = ["E", "W", "F", "I", "B", "UP", "SIM", "N", "RUF", "PT", "C90", "ARG", "PTH", "TID"]

[tool.ruff.lint.mccabe]
max-complexity = 8          # forces small functions

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"

[tool.mypy]
python_version = "3.12"
strict = true
files = ["src", "tests"]
warn_unreachable = true

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-ra --strict-markers -m 'not slow'"   # `pytest -m slow` overrides
markers = [
  "slow: requires running llama-swap/GPU or Docker sandbox",
  "contract: port contract test",
]

[tool.coverage.run]
source = ["crisol"]
branch = true

[tool.importlinter]
root_package = "crisol"
include_external_packages = true

[[tool.importlinter.contracts]]
name = "Domain is pure"
type = "forbidden"
source_modules = ["crisol.domain"]
forbidden_modules = ["crisol.application", "crisol.infrastructure", "crisol.entrypoints",
                     "crisol.config", "crisol.bootstrap", "httpx", "pydantic", "fastapi", "yaml"]

[[tool.importlinter.contracts]]
name = "Application depends only on domain"
type = "forbidden"
source_modules = ["crisol.application"]
forbidden_modules = ["crisol.infrastructure", "crisol.entrypoints", "crisol.bootstrap",
                     "httpx", "fastapi"]

[[tool.importlinter.contracts]]
name = "Infrastructure does not reach up"
type = "forbidden"
source_modules = ["crisol.infrastructure"]
forbidden_modules = ["crisol.application", "crisol.entrypoints", "crisol.bootstrap"]

[[tool.importlinter.contracts]]
name = "Entrypoints wire through bootstrap"
type = "forbidden"
source_modules = ["crisol.entrypoints"]
forbidden_modules = ["crisol.infrastructure"]
```

---

## 7. Runtime configuration (Linux, RTX 4060 8 GB)

Two independent layers:
- **Server layer:** one Compose file, `restart: unless-stopped`, Docker enabled at boot by systemd (`systemctl enable docker`). An idle llama-swap has **no `llama-server` process, so no CUDA context on the GPU**.
- **Model layer:** per-model `ttl` in `llama-swap.yaml`. When it expires, llama-swap **terminates** the `llama-server` process. By default llama-swap runs one model and swaps on demand. Do not configure `groups` (they allow concurrent models).

> Endpoint names, CLI flags and the in-image binary path differ between llama-swap releases. Pin the image tag, verify against that release's README, and keep all endpoint knowledge inside `LlamaSwapRuntime`.

### `deploy/runtime/compose.yaml` (Phase 1; Open WebUI added in Phase 3)
```yaml
services:
  llama-swap:
    image: ghcr.io/mostlygeek/llama-swap:${LLAMA_SWAP_TAG}  # pinned versioned CUDA tag; never a floating tag
    network_mode: host               # listens on 127.0.0.1 only; Open WebUI and `crisol server` (deferred) reach it on loopback
    restart: unless-stopped
    volumes:
      - ${MODELS_DIR}:/models:ro
      - ./llama-swap.yaml:/app/config.yaml:ro
    command: ["--config", "/app/config.yaml", "--listen", "127.0.0.1:8080"]
    deploy:
      resources:
        reservations:
          devices: [{ driver: nvidia, count: all, capabilities: [gpu] }]
```
Prerequisite: `nvidia-container-toolkit`. Device reservation does not create a GPU context. Only a running `llama-server` does, and `doctor` verifies that.

### `deploy/runtime/llama-swap.yaml` (the hardware-tuning file)
```yaml
healthCheckTimeout: 300
macros:
  "base": >
    /app/llama-server --host 127.0.0.1 --port ${PORT}
    --n-gpu-layers 99 --flash-attn on
    --cache-type-k q8_0 --cache-type-v q8_0
    --parallel 1 --jinja
    --threads 6
models:
  "qwen3-1.7b-q8_0":                # small first-run model: 1.8 GB download, the default
    cmd: |
      ${base}
      --model /models/Qwen3-1.7B-Q8_0.gguf
      --ctx-size 16384
    ttl: 900
  "qwen3-8b-q4_k_m":                # dense ~8B, fully in VRAM at Q4: the opt-in upgrade
    cmd: |
      ${base}
      --model /models/Qwen3-8B-Q4_K_M.gguf
      --ctx-size 16384
    ttl: 900
  "code-moe":                       # ~30B-A3B MoE: higher quality, experts partly in system RAM
    cmd: |
      ${base}
      --model /models/<moe-30b-a3b>-Q4_K_M.gguf
      --ctx-size 32768
      --n-cpu-moe 28
    ttl: 900
```
Model ids are `<family>-<size>-<quant>` in lowercase (user decision, 2026-12-14); the first chat model in `config/models.yaml` is the default. Notes: `--threads 6` = the i7-8700's physical cores (not its 12 hyperthreads). `--n-cpu-moe 28` is only a starting point; set it from `crisol bench`. Comments must stay outside `cmd` blocks, because text inside a YAML block scalar is passed to `llama-server` verbatim.

Specific models are deliberately left open. Pick two candidates per slot and let `bench` + `loop eval` decide. The MoE slot needs enough **system RAM** for the offloaded experts: 64 GB is sufficient (§10).

### Tuning procedure (`docs/runtime.md`)
1. For the MoE model, run `crisol bench --model code-moe` at several `--n-cpu-moe` values (edit, `docker compose restart`, re-run).
2. Pick the fastest setting that leaves ~0.8–1 GB VRAM headroom at your target context. Running at the limit causes instability.
3. Each bench row stores a fingerprint of the launch command, so results stay comparable after you change flags or hardware.
4. After a GPU upgrade, re-run the same procedure. The likely outcome is fewer CPU-offloaded experts and a larger context. The tuning file changes, the code doesn't.

### Batch and idle behavior
- `bench` and `loop eval` call `ModelRuntime.unload_all()` when they finish, so the GPU is released immediately.
- Known gap: Open WebUI sends background requests (title/tag generation) that reset the model's TTL and can load a model by themselves. Point its task model at `qwen3-8b-q4_k_m` or disable those features. Documented in `runtime.md`.

### `deploy/linux/crisol-server.service` (deferred with the server, ADR-0022; systemd user unit)
```ini
[Unit]
Description=crisol OpenAI-compatible server (reflection loop)
After=network-online.target docker.service

[Service]
ExecStart=%h/.local/bin/crisol server --host 127.0.0.1 --port 8090
Restart=on-failure

[Install]
WantedBy=default.target
```
Install: `uv tool install .`, then `systemctl --user enable --now crisol-server`, plus `loginctl enable-linger $USER` so it starts without a login session. It uses no GPU: it only calls llama-swap.

### `doctor` checks (decision table)
| Check | Source | Condition | Status | Fix hint |
|---|---|---|---|---|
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

### ADRs to write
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
| 0009 Protocols, no plugin framework | Add a loader only after a second real implementation of a port exists. |
| 0010 Config and prompts as data | YAML + Pydantic Settings; no magic constants in code. |
| 0011 Reflection loop as virtual models | Expose `reflect/<alias>` through the OpenAI-compat server (deferred, ADR-0022). |
| 0012 One OpenAI-compatible client over httpx | Engine-agnostic inference adapter; `openai` SDK only as a dev dependency for compatibility tests. |
| 0013 SQLite via stdlib for runs | No ORM; schema version table + forward-only migrations. |
| 0014 uv + committed lockfile | Reproducible environments. |
| 0015 Runtime stack in pinned Docker Compose | llama-swap (bundled llama-server) + Open WebUI with versioned image tags; neither is a Python dependency. |
| 0016 Docker sandbox for generated code | Verifier runs model code with `--network none`, read-only root, CPU/memory/time limits. |
| 0017 Project name: Crisol | Brand, repo, CLI and import package `crisol`; PyPI distribution `crisol-ai` because `crisol` is taken. Rejected: LoLLA, Forja, Fragua (taken), Yunque (Tencent YunqueAgent conflict), Navaja, Taller (taken/crowded on GitHub). |
| 0018 Development workflow | Test-first per layer (§11); Claude writes tests and code, Adrian reviews tests before code; one behavior per commit; `make check` gates every commit and CI. |
| 0022 Defer the reflection loop and the server | Phase 2 and the server wait for a measured value; Phase 3 without them ships as v0.3.0. Partly superseded by 0034 (the loop). |
| 0023 Onboarding goal: setup time excluding downloads | The arbitrary 15 minutes depended on network speed; downloads are reported, not capped (user decision, 2026-12-14). |
| 0024 Generated llama-swap config | `config/models.yaml` is the single source of truth; `deploy/runtime/llama-swap.yaml` is generated (atomic write, validated with `-validate`, no ruamel.yaml); compose mounts the config's parent directory (rename trap). |
| 0025 ModelStore port | File download/remove is a port separate from `ModelRuntime`, with a fake and a contract test (plan deviation: §3 lacked it). |
| 0026 Plain HTTP download, optional `crisol[hf]` | Default `http` over httpx (HEAD for SHA-256, ranged resume); `huggingface_hub` only as an explicit optional extra, lazy import, no automatic fallback. |
| 0027 Presets | Named flag sets per model = extra llama-swap entries on the same GGUF, id `<family>-<size>-<quant>[:<preset>]`; routing of `:` ids untested. |
| 0028 Runtime commands | `crisol runtime status` and `unload [--all]`; no `restart` because llama-swap reloads on config change. |
| 0029 Localhost only, client-server kept open | llama-swap stays on loopback with no API key; Phase 5 adds no server or auth, reads `base_url` and leaves room for an `api_key` secret and `apiKeys`; what a remote bind needs is listed; Phase 8 is its placeholder. |
| 0035 Tuning by designed experiments | Two-level factorial designs with center points and replicates, stdlib only, CLI only, server settings only in V1; the best point maximizes one response within limits and must pass a confirmation and a quality guard before a preset is written. |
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
