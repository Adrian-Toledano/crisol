# Scope and tab completion

Moved from the README (2026-12-21): what each command does today, what Crisol
deliberately is not, and how tab completion works.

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
- `crisol runtime` shows and unloads the models llama-swap has loaded;
  `crisol runtime recover` frees a GPU that stays held (unloads every model,
  then recreates the llama-swap container; asks first).
- `crisol connect` prints the settings that connect other programs to the
  local models: `continue` and `copilot` (with `--write` to merge them into
  the editor's file) and `env` (shell `export` lines for any OpenAI-compatible
  client).
- `crisol model route` shows which model the routing rules would pick,
  without sending anything; `--model auto` (in `chat` and `bench eval`) lets
  those rules choose the model.
- `crisol bench eval --quick` runs a fixed sample of each suite, and
  `--against` compares the result with a reference model.
- A CPU backend (`backend: cpu` in the settings) runs llama-swap on the CPU
  with a light model; see [install.md](install.md#cpu-backend-opt-in).
- `crisol ui` starts Open WebUI on llama-swap, waits until it answers (up to
  30 s) and opens the browser.

Deliberately not:

- No custom UI: Open WebUI is the UI
  ([ADR-0004](adr/0004-integrate-open-webui.md)).
- No model stays loaded forever: every model has a ttl
  ([ADR-0005](adr/0005-finite-ttl-one-resident-model.md)).
- No Ollama and no router mode: the engine is llama.cpp behind llama-swap
  ([ADR-0003](adr/0003-llama-cpp-llama-swap-runtime.md)).

## Not built and tab completion

Not built: `crisol server` (deferred, ADR-0022) and the reflection loop (dropped, ADR-0034).
Tab completion: `crisol --install-completion` installs it for your shell (restart the shell). Then
`crisol chat --model <TAB>` (also `bench`, `bench eval`, `model show|pull|set|remove`, `runtime unload` and
`connect continue|copilot --model`) completes aliases and runtime ids, and `<id>:<TAB>` the presets. In
bash, `:` splits words, so after the colon nothing completes unless you add
`COMP_WORDBREAKS=${COMP_WORDBREAKS//:}` to `~/.bashrc` before the completion script (Crisol does not edit
it).
