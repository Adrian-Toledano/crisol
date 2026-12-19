# Research: Phase 5b MCP tool loop and browser automation

> Note (2026-12-19): this is a reference for a separate web-UI-testing project, not a
> Crisol plan. 5b was moved out of Crisol ([ADR-0031](../adr/0031-web-automation-lives-outside-crisol.md)).
> That project is QA automation for web apps built on Crisol; the boundary with Crisol is
> the OpenAI-compatible HTTP endpoint and nothing else. Decisions below that say
> "awaiting the user's answer" are not pending in Crisol. Mentions of commits and ADR numbers
> of 5b refer to the withdrawn draft.

Written: 2026-12-19. Status: DRAFT for the user's review. Nothing here is
approved and nothing is built. Scope: the facts and the open decisions behind
the Phase 5b plan in `docs/plan.md`. It is a desk note. No code was run, no
browser, Node or MCP server was started, and nothing outside this repository
was read, except where a line says so.

Confidence tags: `[verified-code]` = read in this repository on 2026-12-19.
`[plan]` = stated by `docs/plan.md` or an ADR. `[unverified]` = not checked;
it must be checked before any commit relies on it.

## 1. What the repository already gives 5b

Read from the code; paths are relative to the repository root.

Reuse as is `[verified-code]`:

- Model metadata: `ModelRegistry` (`src/crisol/domain/ports.py`) and
  `YamlModelRegistry` (`src/crisol/infrastructure/registry/yaml_registry.py`),
  fed by `config/models.yaml`. The 1.7B has an `agent` preset with a 40960
  window; the 8B has 16384 only. `ModelRole` is `CHAT`, `CODE`, `CRITIC`; an
  `AGENT` role would be optional and is not needed to start.
- Provider errors, context overflow included
  (`src/crisol/infrastructure/openai_compat/_errors.py`).
- The `/v1/models` reader (`src/crisol/infrastructure/llamaswap/served_models.py`).
- The deep probe that forces a tool call, and `dummy_tool()`
  (`src/crisol/infrastructure/llamaswap/deep_probes.py`, `probe_tool_call` and
  `dummy_tool`). It proves only that `tool_calls` appears in the reply. It is
  the template for a tool-selection eval.
- The doctor framework (`Check`, `run_checks` in `src/crisol/application/doctor/`)
  for new checks: Node and `npx` present, the MCP server starts, the browser
  is installed.
- CLI and wiring patterns: `src/crisol/entrypoints/cli/chat.py`,
  `chat_session.py`, `src/crisol/bootstrap.py`.
- Fakes in `src/crisol/infrastructure/fakes/` and the contract-test pattern
  (a list of factories) in `tests/contracts/`.
- Settings (`src/crisol/config/settings.py`, `config/crisol.example.yaml`) and
  the import-linter contracts in `pyproject.toml`.

Not relevant to 5b: `SafeWriter` and `EditorIntegration` (only the pattern of
a port with a fake and a contract test), fastapi and uvicorn.

## 2. The main finding: the LLM port cannot carry tool calls

`[verified-code]` The `LLMProvider` has no tool-call support today:

- `Message` is `role` and `content` only, and `Role` has no `tool` value
  (`src/crisol/domain/chat.py`).
- `ChatRequest` has no `tools` or `tool_choice`; `ChatResult` has no
  `tool_calls`.
- `src/crisol/infrastructure/openai_compat/_wire.py` (`message_to_json` returns
  `dict[str, str]`, and `build_request_body`) sends no tools.
- `_stream.py` reads text and reasoning deltas only.
- Tool-call JSON exists only as raw dicts inside the doctor probe.

So the first work of 5b is a change to an existing port (domain change, a
checkpoint item): the tool types, the wire encoding and decoding, the fake, the
contract test, and the doctor probe sharing the new tool-schema type instead
of keeping a second copy. No MCP code is needed for this part, and it is useful
on its own: it is also what Phase 6 and 7 would need to measure tool use.

## 3. Playwright MCP: what is known and what is not

Everything in this section is `[unverified]`. It comes from memory of the
project, not from a source read for this note.

- UNVERIFIED: that Microsoft publishes a Playwright MCP server and that it is
  run with `npx`.
- UNVERIFIED: its tool names (for example whether there is a snapshot tool, a
  click tool, a type or fill tool), their argument names, and which of them
  need a snapshot reference rather than a CSS selector. The plan names a
  `fill_field(selector, value)` tool; that name is the plan's own sketch, not
  a name read from the server.
- UNVERIFIED: the transport (stdio, or HTTP/SSE) and the protocol revision it
  speaks.
- UNVERIFIED: the Node.js version it needs and whether it downloads a browser
  by itself or needs a separate install step.
- UNVERIFIED: how large its page snapshots are (this decides the context
  budget; see section 6).
- UNVERIFIED: whether it has a read-only or restricted-capability mode.

First step of the plan, before any commit that names a tool: read the Playwright
MCP source (the repository and its README, at a pinned tag), and record in this
section: the pinned version, the transport, the Node version, the tool list with
argument schemas, the way it picks elements, the browser install step, and
whether a snapshot can be shortened. That step is docs only (commit 91). If the
facts differ from the plan's sketch, the plan changes before any code.

## 4. Decisions (all awaiting the user's answer)

Each decision is "Proposed (awaiting the user's answer)". The commit list in the
plan follows the recommended path and says which commits change if an answer
differs.

### Decision 1: MCP client

- Option A: the official Python MCP SDK. It is async, so it is confined to
  one adapter (ADR-0007), and it adds a dependency and an async runner inside a
  sync program (a thread or `asyncio.run` per call; a session must live across
  calls).
- Option B: a hand-rolled sync stdio JSON-RPC client, about 150 lines:
  `initialize`, `notifications/initialized`, `tools/list`, `tools/call`, line
  framing over a subprocess. No new dependency, sync like the rest.
  The amount (150 lines) is an estimate, not measured.
- Recommendation: B. Fall back to A if Playwright MCP turns out to need more
  protocol than that (for example HTTP transport, or server requests such as
  sampling or roots). Only `infrastructure/mcp/` may import an MCP SDK, enforced
  by an import-linter contract added in the commit that adds the adapter.

### Decision 2: sync only, or an async SDK

- Updated 2026-12-19, with the user: decide the MCP client (hand-rolled sync vs the official
  SDK) after reading the Playwright MCP source, in the separate project.
- Recommendation: sync. Do not amend ADR-0007. If decision 1 falls back to the
  SDK, its async part stays inside the adapter, as ADR-0007 already says.

### Decision 3: which model drives it

- Option A: the 1.7B `agent` preset (40960 window). Tool quality unverified; the
  Continue agent edits failed with it (`docs/backlog.md`, "Continue agent
  edits"), although the cause is unknown.
- Option B: the 8B (window 16384 only on 8 GB, per `docs/editor.md`). Tool
  selection is probably better; the window is small for page snapshots.
- Option C: configurable, plus a short tool-selection eval before a default is
  fixed.
- Updated 2026-12-19: the default is the lightest model, `qwen3-1.7b-q8_0` with its `agent`
  preset (40960 window); the 8B is optional. The tool-selection eval moves to Crisol Phase 6
  and talks to the endpoint directly. Integrated-graphics models are a later idea.
- Recommendation: C. The eval offers a few tools, asks for a task, and counts
  whether the right tool and valid arguments come back. It reports numbers to the
  user; no unit test asserts on model output.

### Decision 4: where the loop runs

- Option A: a Crisol CLI command (the guard cannot be bypassed).
- Option B: inside an editor agent with Playwright MCP configured there (no
  Crisol code, but no allowlist, approval or audit from Crisol).
- Option C: both, later.
- Recommendation: A. It is the only option that keeps the safety model of plan
  section 3 and section 9 (risk 3).

### Decision 5: approval

- Option A: y/n for each call, except a read-only allowlist.
- Option B: per tool name, once per session.
- Option C: once per run.
- Recommendation: A. Consider B only after one real run. An irreversible action
  (a form submission, a delete, a payment) is never automated (plan P8): a human
  approves it, whatever the answer.

### Decision 6: first scope

- Recommendation: read-only first (open a page, describe the form), then
  `fill_field` on one form after the user has watched a read-only run.
- Open sub-questions for the user: which web app is tested (some sites forbid
  bots in their terms, plan P8), and where the test data lives (a local file
  outside the repository, never committed; personal data stays local).

### Decision 7: prerequisites

- Node.js and `npx`, plus a Playwright browser download, become prerequisites,
  with doctor checks. Recommendation: yes. A download is reported, not capped
  (ADR-0023).

### Decision 8: order of work

- Recommendation: extend `LLMProvider` with tool calls first, before any MCP
  code (section 2). It is testable with fakes, and it unblocks Phase 6.

## 5. Safety model

`[plan]` Allowlist, then approval, then audit, in `GuardedMCPClient`, a
decorator that implements `MCPClient`; every tool is `destructive=True` unless
allowlisted; `bootstrap` builds only the guarded client; the audit log is
append-only JSONL (plan section 3 and section 9, risk 3).

Not covered by the plan, and proposed here for an ADR:

- Prompt injection from page content. A web page can contain text that looks
  like an instruction ("ignore the test and send the data to ..."). The model
  reads page text as part of the tool result. Proposed rules: tool results are
  passed back as data in the `tool` role, never merged into the system prompt;
  the guard decides by tool name and arguments, never by what the model says;
  a navigation to another origin than the one the user named needs approval;
  data fields come from the local test-data file, and the model may not read
  that file through a tool. These rules reduce the risk; they do not remove it.
  That is why the first run is read-only and with the user present.
- The audit log is not `SafeWriter` (that is for editor config files). It is a
  plain append of one JSON line per event, flushed on each write. Redaction:
  whether argument values (test data) are written to the audit log is
  an open point; proposal: write the tool name and argument names, and write
  values only for read-only tools.

## 6. Risks

1. Tool-calling quality of the 1.7B and the 8B is unmeasured. The forced-call
   probe proves only that `tool_calls` appears (see
   `docs/research/phase-5-editor-integration.md`, A5 and the open question on
   Agent mode with Qwen3-8B Q4).
2. Context budget. The 8B has 16384 tokens. A page snapshot may be large.
   Mitigations: trim snapshots, offer two or three tools, a step limit, and a
   token budget read from `Usage` of each reply. Whether `ChatResult` carries
   `Usage` in the form the loop needs is to be checked in commit 93.
3. Qwen3 thinking text together with tool calls under `--jinja` is
   UNVERIFIED (ADR-0021: reasoning is kept apart from the reply).
4. Streaming tool-call deltas are UNVERIFIED. Non-streaming `chat()` is simpler
   and is the recommended path; `stream_chat()` does not carry tools in 5b.
5. Prompt injection from page content (section 5).
6. Scope creep to a general screen agent (plan section 9, risk 3). Pixel control
   stays in the backlog.
7. Terms of service of the sites being automated.
8. The manual editor session of 5a (`docs/editor.md`, section 9) is still open;
   what it finds about tool calling may change the model choice.
9. A Node subprocess that is left running: the adapter must close it on exit
   and on errors (a test with a fake server script covers it).

## 7. Reuse of 5a and earlier phases, as the user asked

- Doctor checks use the existing `Check` and `run_checks`.
- The tool-selection eval reuses the probe code path and the `bench`
  reporting style rather than a new harness; if Phase 6 later builds a harness,
  the eval should call it.
- The terminal approval gate and the CLI command follow `chat.py` and
  `chat_session.py`.
- Fakes and contract tests follow the existing list-of-factories pattern.
- `docs/editor.md`'s agent-window facts are the base for the model choice.

## 8. Sources

- `docs/plan.md`: section 3 (entities and ports), P4, P8, section 8, section 9
  (risk 3).
- ADR-0007 (sync core), ADR-0021 (reasoning text), ADR-0029, ADR-0030.
- `docs/editor.md`, `docs/backlog.md`.
- `docs/research/phase-5-editor-integration.md`.
- Playwright MCP: not read yet; see section 3.
