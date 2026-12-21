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
[`docs/research/phase-5-editor-integration.md`](phase-5-editor-integration.md).
Decision: [ADR-0029](../adr/0029-localhost-only-client-server-kept-open.md).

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
    ([ADR-0030](../adr/0030-editor-integration-port.md), accepted 2026-12-18, placement amended 2026-12-19. Does not change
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

