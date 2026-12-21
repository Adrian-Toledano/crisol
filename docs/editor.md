# Connecting VS Code

How to use the models Crisol serves from VS Code, through Continue.dev or
the Copilot Chat custom endpoint. Crisol does not proxy anything: both
editors talk straight to llama-swap's OpenAI-compatible API (by default
`http://127.0.0.1:8080/v1`). Crisol generates and checks their settings.
It stays localhost-only: no server, no key, no `0.0.0.0` bind
([ADR-0029](adr/0029-localhost-only-client-server-kept-open.md)).

**Status: one real VS Code session so far (2026-12-19).** Copilot Chat
reached the Crisol models once the harness picker was set to Local and the
Crisol tab of the model dropdown was used (section 4). The file layouts and
the Copilot `url` rule were checked against a file VS Code 1.150.0 wrote;
the rest is covered by fakes, golden files and temp directories. See "Known limits and UNVERIFIED items" and the session
checklist at the end.

## 1. Set up the real run

`connect` reads `config/models.yaml`, and `doctor` needs the real server.
The defaults are the fakes, so for real runs set the three settings, as
environment variables:

```bash
export CRISOL_PROVIDER=openai_compat
export CRISOL_RUNTIME=llamaswap
export CRISOL_REGISTRY=yaml
```

or the equivalent keys in `~/.config/crisol/config.yaml` (see
`config/crisol.example.yaml`):

```yaml
provider: openai_compat
runtime: llamaswap
registry: yaml
```

With the fake registry `connect` exits 1 and says so. Start the stack with
`crisol ui start` first (see [runtime.md](runtime.md)) and make sure
`crisol model apply` has generated `deploy/runtime/llama-swap.yaml`.

## 2. Print the settings (nothing is written)

```bash
uv run crisol connect continue                    # every model
uv run crisol connect continue -m qwen3-8b-q4_k_m # only this one
uv run crisol connect continue --presets          # presets too
uv run crisol connect copilot
```

- `--model/-m` (repeatable) takes an alias, a runtime id or `base:preset`.
  `--presets` adds each preset after its model as one flat list ("Qwen3 8B"
  and "Qwen3 8B · long"). Choosing a preset in the editor swaps the model
  that is resident on the GPU.
- Standard output holds only the settings; the instructions go to standard
  error, so `> file` is safe.
- Roles come from `editor_roles` of each model (default `chat`, `edit`,
  `apply`). No model is an autocomplete model unless you mark it
  `autocomplete`. Tool use (`tool_use` for Continue, `toolCalling` for
  Copilot) is on when the model runs with `--jinja`; set `capabilities: []`
  in `config/models.yaml` to turn it off.
- The API key is the dummy `unused` for Continue. The Copilot fragment has
  no key: VS Code keeps keys in its own secret storage.

### Any other OpenAI-compatible client

```bash
uv run crisol connect env                    # print
eval "$(uv run crisol connect env)"          # set in this shell
```

It prints `export OPENAI_BASE_URL=...` (the `base_url` setting, ending in
`/v1`), `export OPENAI_API_KEY=unused` (the endpoint needs no key) and
`export OPENAI_MODEL=...` (the `default_model` setting), then the model ids
as comments. Values are quoted for a POSIX shell. `--model` and `--presets`
choose which ids are listed. It writes no file and has no per-tool code:
use the three variables in any client that reads them.

## 3. `connect ... --write`

`--write` merges the models into the editor's own file instead of printing.
It is opt-in and never runs without the flag.

```bash
uv run crisol connect continue --write
uv run crisol connect copilot --write
uv run crisol connect copilot --write --editor insiders
uv run crisol connect continue --write --path ./config.yaml --yes
```

| Flag | Meaning |
|---|---|
| `--path P` | Write this file instead of the default one. |
| `--editor code\|insiders\|vscodium` | Copilot only: which VS Code build's folder to use (`Code`, `Code - Insiders`, `VSCodium`). |
| `--yes` | Replace a same-name (Continue) or same-id (Copilot) model instead of skipping it. |

Default files: Continue `~/.continue/config.yaml`; Copilot
`~/.config/Code/User/chatLanguageModels.json` on Linux
(`$XDG_CONFIG_HOME` when set), `~/Library/Application Support/Code/User/`
on macOS, `%APPDATA%\Code\User\` on Windows.

Safety rules, the same routine for both files:

- **Backup.** An existing file is copied to `<name>.bak-<YYYYMMDD-HHMMSS>`
  first (`-1`, `-2` is added if the name is taken; a backup is never
  overwritten). If nothing would change, the file is left alone and no
  backup is made.
- **Check before swap.** The new text goes to a temp file in the same
  directory. It is read back and checked (valid YAML mapping or JSON array,
  our models present, every other key, model or group equal to the
  original). Only then is it swapped in with an atomic `os.replace`. On any
  failure the temp file is deleted, the old file stays and the exit code is
  1.
- **Others are kept.** Other keys, models and groups stay. A same-name
  model is skipped and listed; `--yes` replaces it. In Copilot's file our
  group is the one with `vendor` `customendpoint` and `name` `Crisol`: it
  keeps its other fields (the `apiKey` reference, `apiType`), models merge
  by `id`, empty placeholder models (the row VS Code adds for a new group)
  are dropped, and the file is written tab-indented like VS Code.
- **Nothing to change.** The command prints `unchanged` and touches
  nothing (no backup). A missing file and its folder are created.
- **JSONC is refused.** `chatLanguageModels.json` with `//` or `/* */`
  comments exits 1 untouched, on purpose: a rewrite would drop the
  comments. Remove the comments or paste the printed fragment yourself.
  Bad JSON, a top level that is not an array, or a file that is not UTF-8
  also exit 1 untouched.
- **Comment loss in Continue YAML.** `config.yaml` is rewritten with
  PyYAML, so its comments are lost. The backup keeps them.
- **Races.** If the file changed between reading and swapping, the command
  exits 1 with "changed while writing; run again". A save inside the last
  few microseconds before the swap could still be lost (the backup has the
  previous version). Close the file's editor tab before writing.
- **Symlinks.** A symlinked file stays a link and the real file is
  updated. A link to a missing file exits 1.
- **Profiles.** Named VS Code profiles live in `User/profiles/<id>/` and are
  not detected. Pass their file with `--path`.

## 4. In the editor

Continue: reload the window or open the Continue panel; the models appear in
its dropdown. Copilot Chat: open "Chat: Manage Language Models", find the
Crisol group (Custom Endpoint), and pick a model in the chat model picker.
VS Code may ask for an API key for the group: type any text, such as
`unused`.

### The Local harness and the Crisol tab

In VS Code's chat view the picker at the bottom left chooses the harness
(Local, Copilot, Claude, Codex, Cloud). It must be **Local**: that is the
one that talks to a custom endpoint like llama-swap (verified by the user).
Then the model dropdown has a **Crisol** tab, with the pinned models
(Qwen3 1.7B and Qwen3 8B) and the presets. The models are on that tab, not
on the default one, so look there if the list seems empty.

### Agent mode needs a bigger window

Agent mode sends the system prompt and the tool definitions before you type:
a bare "Hello" was about 36,441 prompt tokens. A model served with
`--ctx-size 16384` refuses it with HTTP 400 `exceed_context_size_error`
(`crisol chat` shows it as "the request is larger than the model's context
(36441 > 16384 tokens)"). So:

- **Ask mode** works with the base models at 16384.
- **Agent mode** needs a preset of at least 40000 tokens. `config/models.yaml`
  gives `qwen3-1.7b-q8_0` an `agent` preset at 40960 (served as
  `qwen3-1.7b-q8_0:agent`). Measured on the RTX 4060: `llama-server`
  4986 MiB, GPU 5657 of 8188 MiB. Connect it with
  `crisol connect copilot --write --presets` and pick "Qwen3 1.7B · agent"
  on the Crisol tab.
- **The 8B cannot fit that window on 8 GB** (16384 already puts the whole
  GPU at about 6.4 GiB), so it has no agent preset and cannot do agent work
  on this GPU. That is fine: agent mode needs one model, not all of them.
- Presets are separate launches of the same weights and only one model is
  loaded at a time, so they do not add up in VRAM. Switching between the
  base and its preset (or to the 8B) swaps the resident model, which is
  also what `doctor --deep` can do.

`crisol doctor` warns ("Editor agent context") and `crisol connect ...`
prints a warning on standard error only when no listed tool-use entry (a
model or one of its presets) reaches 40000 tokens
(`AGENT_CONTEXT_TOKENS` in `application/agent_context.py`), because then
agent mode is impossible. When one reaches it the doctor is PASS and says
which entry works and which tool-use models stay below it (information, not
a problem). `connect` judges what it lists, so add `--presets` to include
the `agent` preset. To make a preset:
`crisol model add <id>:agent --ctx-size 40960`, `crisol model apply`.
llama-server caps `--ctx-size` at the model's trained context, 40960 for
Qwen3-1.7B; going higher needs rope scaling.

Copilot Chat custom endpoints give chat and agent mode, not inline
suggestions: Copilot tab completion cannot use llama-swap. Continue
autocomplete works only on models you mark with the `autocomplete` role.

## 5. `crisol doctor`

```bash
uv run crisol doctor
uv run crisol doctor --deep
```

The editor group (headed "Editor"; `group: editor` in `--json`) reads
`GET /v1/models`, loads no model, and judges only status codes and JSON
shape. Its six checks (endpoint answers, key consistent, models listed, tool
calling advertised, context length, agent context), with their results and
fixes, are in the one `doctor` table in
[runtime.md](runtime.md#how-doctor-relates). One detail that lives only here:
"Editor agent context" reads the generated models, not the server, and its
PASS names the entries that work and the tool-use models below 40000 tokens.

With the fake runtime these are skipped with a WARN.

`doctor --deep` is **opt-in** and **not read-only**. It sends what the
editors send: a streamed chat, a forced tool call, `/v1/completions`,
`/infill` (a clear "not supported" is a WARN) and one request to a preset id.
That loads a model, and the preset probe can **swap the model that is
resident now** for another one. Run it when you do not mind that, and check
`crisol runtime status` afterwards. It judges only status, JSON shape and SSE
framing, never the generated text.

## 6. Tab completion

```bash
uv run crisol --install-completion      # then restart the shell
```

`crisol chat|bench --model`, `model show|pull|set|remove`, `runtime unload`
and `connect continue|copilot --model` complete aliases and runtime ids, and
`<id>:<TAB>` the presets. Any error gives no candidates, never a traceback.

**Bash caveat.** Bash's default `COMP_WORDBREAKS` contains `:`, so bash
splits `qwen3-8b-q4_k_m:lo` into three words and the Typer script does not
rejoin them: ids without a colon complete, but after the colon nothing does.
To complete presets, add this to `~/.bashrc` before the completion script is
loaded (Crisol never edits your `~/.bashrc`):

```bash
COMP_WORDBREAKS=${COMP_WORDBREAKS//:}
```

Then `qwen3-8b-q4_k_m:l` completes to `qwen3-8b-q4_k_m:long`. Checked in a
throwaway interactive bash 5.2 with Typer 0.29. Zsh and fish are not
verified.

## 7. Troubleshooting

| Symptom | Likely cause and fix |
|---|---|
| `connect` exits 1 and mentions `CRISOL_REGISTRY=yaml` | The fake registry is on. Set the three settings in section 1. |
| `connect` exits 1: model without `context_length` | Register it with `--ctx-size` (`crisol model set <id> --ctx-size N`). |
| `connect ... --write` exits 1: comments / not an array | JSONC or another top level. Remove the comments or paste the printed fragment by hand. |
| "changed while writing; run again" | The editor saved the file during the write. Close its tab and run again. |
| Models missing in Continue | Reload the window; check the file with `crisol connect continue --write --path` to a scratch file and diff it. |
| Copilot group not shown | Open the file from "Chat: Manage Language Models"; with a named profile use `--path`. |
| doctor: "Editor models listed" FAIL | Run `crisol model apply`, then check that llama-swap loaded the new config (`docker compose logs llama-swap`). |
| doctor: "Editor tool calling advertised" WARN | llama-swap may not advertise `function_calling` (name UNVERIFIED). Agent mode may still work; try it. |
| doctor: "Editor agent context" WARN, or the same warning from `connect` | No tool-use entry has a window of 40000 tokens (with `connect`, also check that you passed `--presets` if an agent preset exists). Add a preset (`crisol model add <id>:agent --ctx-size 40960`), `crisol model apply`, `crisol connect copilot --write --presets`. A model that does not fit 8 GB at that size cannot do agent work. |
| HTTP 400 "the request is larger than the model's context" in agent mode | The model's window is smaller than the prompt agent mode sends (about 36k tokens). Use the `agent` preset, or Ask mode. |
| The Crisol models are not in the model list | In the chat view set the harness picker (bottom left) to Local, then open the Crisol tab of the model dropdown. |
| doctor: "Editor context length" FAIL | The advertised window is below `--ctx-size`; run `crisol model apply`. |
| doctor: key problem (401) | An `apiKeys` entry is in the llama-swap config. Crisol does not send keys yet; remove it. |
| First reply in the editor is slow | llama-swap is loading the model. A preset or another model swaps the resident one each time. |
| Bash does not complete after `:` | See section 6. |

## 8. Known limits and UNVERIFIED items

Known limits:

- Localhost only, no API key (ADR-0029). Phase 8 is the placeholder for
  remote access.
- Agent mode needs about 36k tokens of context before you type; only the
  `agent` preset of the 1.7B reaches it on 8 GB.
- Only one model is resident on the 8 GB GPU. Switching models in the
  editor, a preset, or an autocomplete model next to a chat model swaps the
  resident one each time. There are no llama-swap `groups`.
- `maxOutputTokens` is left out of the Copilot fragment (Crisol does not
  know it). The input plus output must fit the window.
- Copilot Chat has no inline suggestions on llama-swap.
- Named VS Code profiles are not detected.
- Qwen3 thinking output (ADR-0021) is left as the model sends it; the
  first session decides whether it needs another option.
- MCP tool loop and DOM automation: moved out of Crisol (ADR-0031).

Tried on 2026-12-19 in a real VS Code session with Copilot Chat in the Local
harness: Agent mode answers with `Qwen3 1.7B · agent`.

Continue was tried on 2026-12-19 in the same VS Code session.
`crisol connect continue --presets --write` wrote `~/.continue/config.yaml`
with 3 models (Qwen3 1.7B, Qwen3 1.7B · agent, Qwen3 8B); the extension
loaded them and chat with Qwen3 1.7B worked (reply in 0.9 s). Agent mode
failed with both 1.7B entries: "Error streaming edit diffs: Token limit
reached. File/range likely too large for this edit". The preset has the
bigger window, so the context window is not the cause; the cause is
UNVERIFIED (see the backlog item "Continue agent edits (maxTokens)"). Edit,
apply and Qwen3 8B as chat or autocomplete were not tried. Continue is not
being pursued for now.

UNVERIFIED:

- That Copilot Chat loads the generated file and shows the models (Continue
  did load its file and show the models).
- Tool-calling quality of an 8B Q4 model in agent mode (the 8B cannot fit
  the agent window on 8 GB; the 1.7B `agent` preset's quality is unverified).
- The capability key `function_calling` that `/v1/models` should advertise.
  The commit that would add `capabilities` to the generated llama-swap
  config was dropped; backlog: verify the key with `llama-swap -validate`
  first.
- The context window: Crisol writes the context length from
  `config/models.yaml` (16384 now). If a file written earlier shows a
  smaller `maxInputTokens` (an 8192 seen in a real
  `chatLanguageModels.json` came from a stale earlier write, not from the
  editors), run `crisol connect copilot --write --yes` to replace it.
  Whether the editors limit the window themselves was not observed.
- Whether Continue's `openai` provider starts with the dummy key `unused`,
  and whether VS Code accepts an empty one.
- Qwen3-8B as an autocomplete model (FIM quality, swap and contention).
- Zsh and fish completion.

## 9. Manual session checklist (the definition of done of 5a)

Do this by hand in VS Code, then record the result below and in the plan.
Do not point it at `~/.config/Code` or `~/.continue` unless you want the real
files changed: use `--path` on a scratch file first if in doubt.

1. `crisol doctor` (with the three settings): editor group has no FAIL;
   "Editor agent context" is PASS (the `agent` preset works; the 8B is
   named as below the window, which is information).
2. Continue (tried 2026-12-19: models load and chat works; agent edits
   failed, edit and apply untested): `crisol connect continue --write`,
   reload VS Code. The models
   show in the dropdown. Chat gets a reply; edit (Ctrl+I) changes a
   selection; apply puts a code block into the file.
3. While chatting, read the llama-swap log (`docker compose -f
   deploy/runtime/compose.yaml logs llama-swap`): the ids and endpoints
   (`/v1/chat/completions`) are the ones expected.
4. Try Qwen3-8B as chat, then mark it `autocomplete`, run `crisol model
   apply`, `connect continue --write --yes`, and try tab completion. Note
   FIM quality, the swap when you chat in between and any lag.
5. Note whether Qwen3 thinking text shows up in chat and whether it needs
   another option (decision 8).
6. Copilot Chat: `crisol connect copilot --write`; open "Chat: Manage
   Language Models", see the Crisol group and the models, pick one. Chat and
   agent mode both answer. Note whether the key prompt appears, and that the
   `url` ending in `/v1` works.
7. Agent mode: set the harness picker to Local, pick the "Qwen3 1.7B ·
   agent" preset on the Crisol tab (40960 tokens; the base 16384 is refused
   with HTTP 400), and ask for a tool-using task (read a file). Note whether
   tool calls happen and whether the model uses them sensibly. Ask mode
   works on the base models.
8. `crisol doctor --deep` once (it loads a model and may swap it): see which
   probes pass.
9. `crisol chat --model <TAB>` in an interactive bash, with and without
   `COMP_WORDBREAKS=${COMP_WORDBREAKS//:}`.
10. Write down everything that failed.

Result of the first session: not run yet.
