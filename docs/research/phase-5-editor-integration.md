# Research: Phase 5a editor integration

Retrieved: 2026-12-18. Scope: facts to design Phase 5a (let VS Code, and later
other programs, use the local models served by llama-swap at
`http://127.0.0.1:8080/v1`). Crisol stays localhost-only; section C only keeps a
future client-server option open.
Target runtime: llama-swap v280 (commit acb9e0b), the pinned image.

Confidence tags: `[verified-primary]` = read in official docs or source code, or
checked on this machine. `[secondary]` = summary by a doc-reading tool, not the
raw text. `[unverified]` = could not confirm.

Method notes. I cloned llama-swap at tag v280 into a scratch folder and read the
Go source. I read Continue and llama.cpp source and docs from their GitHub
`main` branch (not pinned to a release, so details can drift). Doc pages were
read through WebFetch, which summarizes; quotes below come from that output.
I did one read-only `GET /v1/models` against the running llama-swap. I did not
load any model, did not install any editor extension, and did not test any
editor. Nothing in this note was tested in a real editor.

Review note (2026-12-18, by the plan author): claims tagged
`[verified-primary]` that cite a doc page (S1-S3, S5, S7, S14-S16) were read
through WebFetch, which summarizes, so read them as `[secondary]` until
re-read in the raw page. Claims that cite source code (S4, S6, S8-S11) or a
local file were read in the raw text. `llama-swap` is pinned in
`deploy/runtime/.env.example` as `v280-cuda-b13119`, which matches the v280
tag read here. Section A5 and C1 name a few things nobody traced (which
routes `apiKeys` wraps, the `ModelCapConfig` key name); they stay
`[unverified]`.

Source IDs: S1..S16 at the end.

---

## A. Continue.dev (VS Code extension)

### A1. Config file: `config.yaml`, not `config.json`

- Location `~/.continue/config.yaml` (Linux/macOS), `%USERPROFILE%\.continue\config.yaml`
  (Windows). `config.json` is listed under "Legacy Configuration Methods
  (Deprecated)", same folder. [verified-primary, S1 (WebFetch summary), S2]
- Required top-level keys: `name`, `version`, `schema: v1`. [verified-primary, S2]
- Model entry keys: `name`, `provider`, `model`, `apiBase`, `apiKey`, `roles`,
  `capabilities`, `defaultCompletionOptions` (`contextLength`, `maxTokens`,
  `temperature`, `topP`, `topK`, `stop`, ...), `promptTemplates`. [verified-primary, S2, S3]
- Default `roles` when omitted: `[chat, edit, apply, summarize]` (`summarize` is
  unused). Autocomplete and embed are NOT default: they must be listed. [verified-primary, S2]
- `capabilities: [tool_use]` is "required for Agent mode" and overrides
  Continue's autodetection. [verified-primary, S2]

### A2. Provider settings for llama-swap

Two providers fit. They hit different endpoints.

| Provider | Endpoint it calls | Notes |
|---|---|---|
| `openai` + `apiBase: http://127.0.0.1:8080/v1` | `{apiBase}/chat/completions`; `{apiBase}/completions` when `useLegacyCompletionsEndpoint: true` or when the request is `raw` (autocomplete) | The documented route for "OpenAI API compatible providers". [verified-primary, S3, S4] |
| `llama.cpp` + `apiBase: http://127.0.0.1:8080/` | `POST {apiBase}/completion` (llama-server native, no `/v1`), body has `model`, `prompt`, `stream` | Source: `LlamaCpp.ts` has `new URL("completion", this.apiBase)`. Docs example only shows `provider: llama.cpp`, `apiBase: http://localhost:8080`. [verified-primary, S4, S5] |

- `apiKey`: the docs example for `openai` shows it. The `llama.cpp` provider and
  the OpenAI class send `Authorization: Bearer ${apiKey}` (the OpenAI class only
  if apiKey is set; the llama.cpp class always, so "undefined" if unset).
  llama-swap does not check keys by default, so any dummy value works.
  [verified-primary for source on `main`, S4, S5; whether the extension
  refuses to start with an empty key is [unverified]]
- `model` must be the llama-swap id, e.g. `qwen3-8b-q4_k_m` or
  `qwen3-8b-q4_k_m:long`; llama-swap routes on the body `model` field. [verified-primary, S6]
- Sketch (not tested in an editor):

```yaml
name: Crisol local
version: 0.0.1
schema: v1
models:
  - name: Qwen3 8B chat
    provider: openai
    model: qwen3-8b-q4_k_m
    apiBase: http://127.0.0.1:8080/v1
    apiKey: unused
    roles: [chat, edit, apply]
    capabilities: [tool_use]
```

### A3. Roles

`chat`, `edit`, `apply`, `autocomplete`, `embed` (also `summarize`, unused).
One model entry can carry several roles. A model must list `autocomplete` to be
used for tab completion. [verified-primary, S2, S7]

### A4. Autocomplete: FIM requirements

- Autocomplete needs a model "trained on ... fill-in-the-middle (FIM)". Continue
  recommends Qwen2.5-Coder 1.5B and 7B as open models, Codestral and Mercury
  Coder as closed ones. [verified-primary, S7]
- Continue builds the FIM prompt itself from `promptTemplates.autocomplete`
  (Handlebars; vars `{{{prefix}}}`, `{{{suffix}}}`, `{{{filename}}}`,
  `{{{reponame}}}`, `{{{language}}}`). Docs example:
  `<|fim_prefix|>{{{prefix}}}<|fim_suffix|>{{{suffix}}}<|fim_middle|>`. [verified-primary, S7]
- Flow in the Continue source: if `llm.supportsFim()` it calls `streamFim`,
  else `streamComplete(prompt, {raw: true})`. `supportsFim()` is `false` in the
  base class. For `provider: openai`, `raw: true` makes `_streamChat` take the
  legacy branch and POST `{apiBase}/completions`. The OpenAI class also has a
  `_streamFim` posting to `{apiBase}/fim/completions`; llama-swap does not
  list that route (see C3). [verified-primary on `main`, S4, S8, S9; which
  providers return `supportsFim() == true` I did not trace: [unverified]]
- Consequence: with `openai` or `llama.cpp` provider, autocomplete reaches
  llama-swap as `/v1/completions` or `/completion` with a Continue-built FIM
  prompt, NOT as `/infill`. Both routes are proxied by llama-swap (C3). [verified-primary]
- llama-server `/infill` (native FIM) exists, but returns "Infill is not
  supported by this model" if the vocab lacks FIM pre/suf/mid tokens. It builds
  the FIM prompt server-side. Continue does not call it with these providers. [verified-primary, S10, S11]
- Which Qwen models have FIM: Qwen2.5-Coder has FIM tokens and is Continue's
  recommended model. Whether `Qwen3-8B` (our current chat model) answers FIM
  well is [unverified]; it is a general chat model, so do not assume it. Needs a
  real test (section E).

### A5. Tool / agent mode

- Agent mode needs `tool_use` capability on the model (autodetected or set via
  `capabilities`). [verified-primary, S2]
- llama-server: `--jinja` is documented as default-enabled in current `main`
  ("default: enabled"); native function calling needs the jinja chat template.
  Our `llama-swap.yaml` base macro already passes `--jinja`. [verified-primary, S10, local file `deploy/runtime/llama-swap.yaml`]
- llama-swap's `/v1/models` already advertises `capabilities.function_calling`,
  `supported_parameters: [tools, tool_choice]` and `context_length` for
  `qwen3-1.7b-q8_0` on this machine; the 8B entry showed none of these fields.
  So the capability block is per-model config, and Crisol would have to
  generate it for all models. [verified-primary, local GET; config key name in
  llama-swap: see `ModelCapConfig` in `internal/config/model_config.go`, S6]
- Tool-call quality of an 8B Q4 model in agent loops is not something I can
  verify from docs. [unverified]

### A6. Model switching on an 8 GB GPU

- Our config forbids `groups`, so one llama-server runs at a time; a request for
  another model id makes llama-swap stop the current process and start the
  other (`ttl: 900` unloads after 15 min idle). [verified-primary, local
  `llama-swap.yaml` header comments; swap semantics S6, S12]
- Therefore a chat model (8B) plus a separate autocomplete model (e.g. a 1.5B
  coder) means every switch between "chat" and "tab completion" pays an unload
  plus a load. Autocomplete fires on nearly every keystroke pause, so an
  interleaved chat and autocomplete setup can thrash. The cost of one swap on
  this GPU is not measured here: [unverified]; Phase 4 `tuning-and-benchmarks.md`
  may have load times.
- Options to decide (section E): (a) autocomplete off, chat only; (b) one model
  for both roles (same id, no swap, FIM quality unknown); (c) a small coder
  model in a llama-swap `groups` entry so it stays resident beside the chat
  model. (c) conflicts with the current "no groups" rule and with 8 GB VRAM
  budgets; needs an ADR if chosen.
- Also: Continue sends background requests (e.g. title/summarize use the
  `summarize`-style default role model) that can load a model. Same caveat as
  our Open WebUI settings that disable title generation. [unverified for
  Continue specifics]

---

## B. Other VS Code clients (one table)

| Client | Config location | Needs tool calling | License |
|---|---|---|---|
| Continue | `~/.continue/config.yaml` (S1, S2) | Only for Agent mode; chat/edit/autocomplete work without | Apache-2.0 (GitHub API, S13) |
| Cline | Extension settings panel (API Provider "OpenAI Compatible": Base URL, API Key, Model, context window, max output) (S14) | Docs page does not state it as strict; Cline is an agent, so assume it relies on tools [unverified] | Apache-2.0 (S13) |
| Roo Code | Extension settings panel (same fields) (S15) | Yes, strictly: "If a model does not support native tool calling, it cannot be used with Roo Code" (S15) | Apache-2.0, but the GitHub repo is ARCHIVED (last push 2026-05-15, S13) |
| VS Code Chat "Custom Endpoint" (Copilot Chat BYOK) | `chatLanguageModels.json`, opened from "Chat: Manage Language Models" > Add Models > Custom Endpoint; keys `url`, `apiKey` (use `${input:...}`), `apiType` (`chat-completions`, `responses`, `messages`), `toolCalling`, `vision`, `maxInputTokens`, `maxOutputTokens` (S16) | Yes for agent mode: models without tool calling are hidden from the agent model picker (S16) | VS Code is MIT (not re-checked); Copilot Chat extension license not checked |

Notes on the VS Code row [secondary, S16 via WebFetch summary]:
- It says Custom Endpoint "replaces the OpenAI Compatible provider".
- BYOK models, including local ones, work without a Copilot plan for chat.
- "Currently, you cannot connect to a local model for inline suggestions":
  Copilot tab completion cannot use llama-swap. Inline completion also still
  needs a GitHub account.
- Docs say to include the full API path in `url`, else VS Code appends one by
  `apiType`. Exact append rule [unverified]; test with `/v1`.
- The older setting name `github.copilot.chat.customOAIModels` (older VS Code
  builds): I did not find it in the current docs. [unverified]

Reading: Continue is the only one of these that covers chat, edit and tab
autocomplete against a local server. Cline and Roo are agent-only. Roo's
archived repo makes it a poor target to document.

---

## C. llama-swap facts (v280 source, tag clone)

### C1. API keys

- Top-level `apiKeys: [ "..." ]`; empty by default and "llama-swap is
  default-allow". Env macros keep secrets out of the file:
  `"${env.API_KEY_1}"` (config load fails if the env var is unset). An `auth:`
  hook chain exists but "cannot be combined with apiKeys". [verified-primary, S6, S12]
- Accepted headers: `Authorization: Bearer <key>`, `Authorization: Basic`
  (password field), or `x-api-key: <key>`. Failure: HTTP 401
  "unauthorized: invalid or missing API key". Source: `internal/server/auth.go`. [verified-primary, S6]
- So Continue (Bearer) and the OpenAI-style clients work once a key is set. [verified-primary by source reading; not run]
- Does auth cover `/v1/models`, `/ui` and the llama-server paths? The
  middleware is a generic chain; which routes it wraps I did not trace.
  [unverified]. Our own doctor/probes (`infrastructure/compose/probes.py`,
  Open WebUI `OPENAI_API_KEY: "unused"`) would need the key if it is enabled.

### C2. Listen address

- Flag `-listen` (`--listen`), default `:8080`, or `:8443` with TLS. Our compose
  passes `--listen 127.0.0.1:8080` with `network_mode: host`. [verified-primary, S6 `llama-swap.go`, local compose]
- The image default is `0.0.0.0:8080`. When the address is not loopback,
  llama-swap logs "reachable by all hosts on the network, use -listen
  localhost:PORT to restrict to loopback only". [verified-primary, S6]
- TLS flags exist (`:8443` default implies it); exact flag names not read:
  [unverified]. A `-listen-tailcat` option (Tailscale-style virtual
  listener; needs `tailcat.models`) was named by the first pass but its
  spelling was not re-checked: [unverified]. Not evaluated.

### C3. Endpoints proxied (model id read from the JSON body)

From `modelPostJSONRoutes` in `internal/server/server.go` (v280):
`/v1/chat/completions`, `/v1/responses`, `/v1/completions`, `/v1/messages`,
`/v1/messages/count_tokens`, `/v1/embeddings`, rerank routes, `/infill`,
`/completion`, audio and image routes. Also `GET /v1/models`. [verified-primary, S6]
- Anthropic-style `/v1/messages` is supported (README says so, S12), so
  Anthropic-protocol clients can point at it. [verified-primary]
- `/fim/completions` (used by Continue's `_streamFim`) is NOT in the list. [verified-primary]
- Any model id is a body field, so `/infill` and `/completion` swap models just
  like chat requests.

### C4. CORS

- `security.cors`: headers sent "only when the request carries an Origin
  header"; `allowedOrigins` omitted = any origin; `[]` is an error; `"*"`
  cannot be combined with `allowCredentials`. [verified-primary, S12 example config; v280 code in `internal/swaputil/cors.go`, S6]
- Editor extensions (Node) do not send CORS preflight, so this matters only for
  browser clients such as Open WebUI in the browser.
- The Basic-auth path rejects cross-site browser requests (security advisory
  referenced in `auth.go`); Bearer and `x-api-key` are unaffected. [verified-primary, S6]

### C5. What changes if bound beyond 127.0.0.1 (future option only)

1. Anyone on the network can load/unload models and run generations unless
   `apiKeys` is set. Set `apiKeys` from `${env.X}`, never inline.
2. llama-server children are started with `--host 127.0.0.1`; only llama-swap's
   own port would be exposed. Keep it that way (our `base` macro does).
3. Compose uses `network_mode: host`, so `--listen` is the only knob; no port
   mapping to review. The compose file mounts the whole config folder
   read-only into the container, so a key must reach llama-swap as an
   environment variable (`${env.X}` in `apiKeys`), not as text in a file in
   that folder.
4. TLS: without it the key travels in clear text on the LAN. [reasoned, not from a source]
5. llama-server has its own `--tools` / agent options that need an API key off
   loopback (`--allow-unauthenticated-tools`). Crisol does not enable them. [verified-primary, S10]
6. Open WebUI uses `OPENAI_API_KEY: "unused"` now; it would need the real key.

---

## D. What Crisol could generate and validate

Generate (idea list, for a design decision, not a promise):
- A `~/.continue/config.yaml` snippet built from the registered model ids in
  `llama-swap.yaml` (one `models:` entry per id; `apiBase`; `roles`;
  `capabilities: [tool_use]` only for models whose `/v1/models` entry shows
  `function_calling`). Print to stdout; do not overwrite the user's file.
- A VS Code `chatLanguageModels.json` fragment for the Custom Endpoint with
  `url`, `toolCalling`, `maxInputTokens` taken from `ctx-size`. Note the
  "input + output must not exceed the window" rule. [verified-primary, S16]
- `capabilities` and `context_length` in the generated llama-swap config, so
  `/v1/models` carries them (today the 8B entry has none). [verified-primary, local GET]

Doctor checks for an editor client (all against `http://127.0.0.1:8080`):

| Check | Request | Pass means | Cost |
|---|---|---|---|
| Endpoint up | `GET /v1/models` | 200, JSON `data[].id` | none, no model load |
| Ids match | same | every id in the generated client config is listed | none |
| Capability advertised | same | `capabilities.function_calling` present for models used in agent mode | none |
| Context advertised | same | `context_length` present and >= the client's configured window | none |
| Auth consistent | `GET /v1/models` without key | 200 if no `apiKeys`; 401 if keys configured | none |
| Chat streams | `POST /v1/chat/completions` `stream: true`, `max_tokens: 1` | SSE `data:` chunks then `[DONE]` | loads a model (slow) |
| Tool call works | chat with a trivial `tools` array, `tool_choice` forced | `tool_calls` in the response | loads a model |
| Legacy completions | `POST /v1/completions` (what Continue autocomplete sends via `openai`) | 200 with `choices[0].text` | loads a model |
| Native FIM | `POST /infill` with `input_prefix`, `input_suffix` | 200, or a clear "Infill is not supported by this model" | loads a model |
| Preset id | one request with `qwen3-8b-q4_k_m:long` | 200, a swap happens | loads a model |

Rules: never assert on generated text (project rule); check only status codes,
JSON shape, SSE framing. The checks that load a model are `@pytest.mark.slow`
in tests and opt-in (`--deep`) in a doctor command. No-load checks can run
every time. Whether llama-swap v280 returns `status.value` that can tell
"loaded model id" without a request: the `/v1/models` entries carry
`status.value` ("unloaded" seen locally). [verified-primary, local GET]

---

## E. Open questions (human decision or a real-editor test)

1. Autocomplete at all? On 8 GB with one resident model, tab completion plus
   chat means swap thrash. Decide: off, same model, or `groups` for a small
   coder model (needs an ADR; conflicts with the "no groups" rule).
2. Which autocomplete model? Qwen2.5-Coder-1.5B/7B are the documented picks.
   A new model needs the user's choice (license, size) and a download.
   Does Qwen3-8B give usable FIM through `/v1/completions`? Test in a real editor.
3. Measure: seconds for one swap (8B <-> small coder) on this GPU, and the
   first-token latency of autocomplete after an idle unload (`ttl: 900`).
4. Does Continue's `openai` provider start with a dummy or empty `apiKey`? And
   does it request `{apiBase}/completions` for autocomplete as the source
   suggests? Check llama-swap logs during a real session.
5. Does Continue Agent mode work with Qwen3-8B Q4 tool calls through llama-server
   `--jinja`? Needs a real session; also reasoning ("think") output handling in
   Continue [unverified].
6. Do the `qwen3-8b-q4_k_m:long` preset ids show up in `/v1/models`? Only the
   two base ids were listed locally (presets may not exist in the current
   config). Confirm, since the client config generator depends on it.
7. Auth: enable `apiKeys` now (cheap, Open WebUI and probes must carry it) or
   stay without keys until a non-loopback bind is planned?
8. Copilot Chat BYOK vs Continue: do we support both in 5a, or only Continue
   (the only one covering autocomplete)? Copilot inline suggestions cannot use
   a local model, per VS Code docs.
9. Does the VS Code Custom Endpoint need the `/v1` in `url`? Test.
10. Where does the generated client config live: print only, or write into
    `~/.continue/` (touches files outside the repo; needs user consent).

---

## Sources

- S1 Continue docs, configuration (location, legacy config.json): https://docs.continue.dev/customize/deep-dives/configuration
- S2 Continue config.yaml reference: https://docs.continue.dev/reference
- S3 Continue OpenAI provider (apiBase, useLegacyCompletionsEndpoint): https://docs.continue.dev/customize/model-providers/top-level/openai
- S4 Continue source `core/llm/llms/OpenAI.ts` (main, read 2026-12-18): https://github.com/continuedev/continue/blob/main/core/llm/llms/OpenAI.ts
- S5 Continue source `core/llm/llms/LlamaCpp.ts` and llama.cpp provider doc: https://github.com/continuedev/continue/blob/main/core/llm/llms/LlamaCpp.ts , https://docs.continue.dev/customize/model-providers/more/llamacpp
- S6 llama-swap source at tag v280 (commit acb9e0b), files `llama-swap.go`, `internal/server/server.go`, `internal/server/auth.go`, `internal/server/api.go`, `internal/swaputil/cors.go`, `internal/config/model_config.go`: https://github.com/mostlygeek/llama-swap/tree/v280
- S7 Continue autocomplete role docs: https://docs.continue.dev/customize/model-roles/autocomplete
- S8 Continue source `core/autocomplete/generation/CompletionStreamer.ts` (supportsFim vs raw streamComplete): https://github.com/continuedev/continue/blob/main/core/autocomplete/generation/CompletionStreamer.ts
- S9 Continue source `core/llm/index.ts` (`supportsFim`, `supportsCompletions`): https://github.com/continuedev/continue/blob/main/core/llm/index.ts
- S10 llama.cpp `tools/server/README.md` (`/infill`, `--jinja`, `--tools`): https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- S11 llama.cpp `tools/server/server-context.cpp` (infill FIM-token check): https://github.com/ggml-org/llama.cpp/blob/master/tools/server/server-context.cpp
- S12 llama-swap README and `docs/config.example.yaml` (main, `apiKeys`, `security.cors`, endpoints): https://github.com/mostlygeek/llama-swap
- S13 GitHub repo API (license, archived, last push), continuedev/continue, cline/cline, RooCodeInc/Roo-Code
- S14 Cline OpenAI-compatible docs: https://docs.cline.bot/provider-config/openai-compatible
- S15 Roo Code OpenAI-compatible docs: https://roocodeinc.github.io/Roo-Code/providers/openai-compatible
- S16 VS Code model providers and language models docs: https://code.visualstudio.com/docs/agent-customization/model-providers , https://code.visualstudio.com/docs/copilot/customization/language-models
- Local: `deploy/runtime/compose.yaml`, `deploy/runtime/llama-swap.yaml`, `GET http://127.0.0.1:8080/v1/models` (read-only, 2026-12-18).
