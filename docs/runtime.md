# Runtime: idle policy and tuning

How Crisol keeps the GPU free when idle, how to tune the launch flags for
your card, and how `crisol doctor` checks both. The decisions behind it are
ADR-0003 (llama.cpp + llama-swap) and ADR-0005 (finite ttl, one resident
model).

Status: the commands below (`doctor`, `bench`, `model`, `runtime`, `ui`;
`tune` has its own section; its slow live test passed on the real GPU in
16 s; the noise of this machine was measured, see the tuning section)
are tested against fakes and recorded responses. They were run end to end
on 2026-12-18 on a throwaway llama-swap with Qwen3-0.6B Q8_0: `model add`,
`pull`, `apply`, `chat` (including a preset id), `runtime`, `doctor` and
`remove`. Not yet verified on a real server: a gated repo with a token,
`pull --force`, `model_download: hub`, larger models, ttl expiry, and
`apply` against the user's own Compose stack.

## Docker setup

Crisol's server runs in Docker with the NVIDIA GPU. The NVIDIA driver must
already work (`nvidia-smi`); the script does not install it. For Ubuntu and
derivatives such as Linux Mint 22, `deploy/runtime/install-prereqs.sh`
installs Docker Engine, the Compose plugin and the NVIDIA container
toolkit. Review it first, then run it:

```bash
deploy/runtime/install-prereqs.sh --dry-run   # prints, changes nothing
deploy/runtime/install-prereqs.sh --yes       # or `make docker-setup ARGS=--yes`
```

First install: `make docker-setup ARGS=--yes`. Update later:
`make docker-setup ARGS="--upgrade --yes"` (upgrades only the installed
Docker and toolkit packages, restarts docker if something changed, never
touches the driver). Python dependencies: `make setup`.

It uses Ubuntu's codename (`UBUNTU_CODENAME` in `/etc/os-release`, so
"noble" on Mint 22, not "wilma"). If `docker.io`, `containerd`, `runc` or
similar packages are installed, it lists them and removes them only after
you agree (`--yes` or a prompt), as the official guide says. Each step is
skipped when already done. The commands it wraps:

```bash
# Docker: https://docs.docker.com/engine/install/ubuntu/
sudo apt-get remove docker.io docker-compose docker-compose-v2 docker-doc podman-docker containerd runc
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
# add the repo with the Ubuntu codename, then:
sudo apt-get update
sudo apt-get install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
# NVIDIA: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html
sudo apt-get install nvidia-container-toolkit
sudo nvidia-ctk runtime configure --runtime=docker
sudo systemctl restart docker
sudo usermod -aG docker "$USER"
```

Group membership needs a new session: log out and back in (or run
`newgrp docker`). Then verify:

```bash
docker compose version
docker run --rm --gpus all ubuntu nvidia-smi
```

`--verify` runs both checks with `sudo docker` at the end of the script.

## Models

Model ids are `<family>-<size>-<quant>` in lowercase. Put the files in
`~/models` and set `MODELS_DIR=~/models` (as an absolute path) in
`deploy/runtime/.env`. The context is 16384 tokens for both: the 8B supports
40960, but that does not fit in 8 GB. For an MoE model with `--n-cpu-moe`
see `docs/examples/models-moe.yaml`.

### `qwen3-1.7b-q8_0` (first-run default)

Uses `Qwen3-1.7B-Q8_0.gguf`, mounted as `/models/Qwen3-1.7B-Q8_0.gguf`.

- Source: https://huggingface.co/Qwen/Qwen3-1.7B-GGUF (Apache-2.0 per the
  model card metadata), 1,834,426,016 bytes (1.83 GB).
- sha256: `061b54daade076b5d3362dac252678d17da8c68f07560be70818cace6590cb1a`
  (the LFS hash reported by the Hugging Face API).
- Download time: measured, about 15 minutes (about 2.0 MB/s) with `curl -L` on the
  maintainer's connection (started 12:31, finished by 12:46; not timed to
  the second); the hash matched.

```bash
mkdir -p ~/models
curl -L -C - -o ~/models/Qwen3-1.7B-Q8_0.gguf https://huggingface.co/Qwen/Qwen3-1.7B-GGUF/resolve/main/Qwen3-1.7B-Q8_0.gguf
sha256sum ~/models/Qwen3-1.7B-Q8_0.gguf
```

### `qwen3-8b-q4_k_m` (opt-in upgrade)

Uses `Qwen3-8B-Q4_K_M.gguf`, mounted as `/models/Qwen3-8B-Q4_K_M.gguf`. Use
it with `crisol chat --model qwen3-8b-q4_k_m` or `default_model:
qwen3-8b-q4_k_m` in the settings.

- Source: https://huggingface.co/Qwen/Qwen3-8B-GGUF (Apache-2.0 per the
  model card metadata), 5.03 GB.
- sha256: `d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785`
- Download time, measured: 5,027,783,488 bytes in 2380.75 s (about 40
  minutes, about 2.1 MB/s, 16.9 Mbit/s) with `curl -L` on the maintainer's
  connection; the hash matched.

```bash
mkdir -p ~/models
curl -L -C - -o ~/models/Qwen3-8B-Q4_K_M.gguf https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/main/Qwen3-8B-Q4_K_M.gguf
sha256sum ~/models/Qwen3-8B-Q4_K_M.gguf
```

The printed hash must match the one above.

### Alternative first-run model (not registered)

`qwen3-1.7b-q4_k_m` is documented only. It is NOT in `config/models.yaml` or
the generated `deploy/runtime/llama-swap.yaml`, and nothing here is applied.
It could become the first-run default later (see `docs/backlog.md`).

- Source: https://huggingface.co/unsloth/Qwen3-1.7B-GGUF, file
  `Qwen3-1.7B-Q4_K_M.gguf`, 1,107,409,472 bytes (1.11 GB), Apache-2.0 per
  the model card metadata. It is a third-party re-quantization by Unsloth,
  not published by Qwen.
- sha256: `b139949c5bd74937ad8ed8c8cf3d9ffb1e99c866c823204dc42c0d91fa181897`
  (the LFS hash reported by the Hugging Face API, checked 2026-12-14; the
  file was not downloaded).
- Download time: not measured. At the measured 2.1 MB/s it would be about 8.8
  minutes, against about 15 for the official Q8_0 file.

Trade-offs against `qwen3-1.7b-q8_0`:

- Smaller, so a faster download and a bit faster generation.
- Lower quality than Q8_0, which matters more on a small model.
- Third-party source instead of the official Qwen repository.
- Not checked: its chat template with the thinking switch
  (`enable_thinking`).

To enable it (nothing applied), use the normal flow (see "Model
management"): register it, download it (the fit check runs first), and
generate the llama-swap config.

```bash
uv run crisol model add qwen3-1.7b-q4_k_m --repo unsloth/Qwen3-1.7B-GGUF --file Qwen3-1.7B-Q4_K_M.gguf --ctx-size 16384
uv run crisol model pull qwen3-1.7b-q4_k_m
uv run crisol model apply
sha256sum ~/models/Qwen3-1.7B-Q4_K_M.gguf   # compare with the hash above
```

### Measured on the RTX 4060 (8 GB), 2026-12-14

`crisol bench` with thinking off (`think: false`), context 16384, one model
resident: `qwen3-1.7b-q8_0` 116.6 tok/s (short) and 111.0 tok/s (long
prompt), 3432 to 3436 MiB VRAM used; `qwen3-8b-q4_k_m` 49.6 and 47.4 tok/s,
6444 to 6452 MiB. The VRAM figure is the whole GPU, so it includes about
500 to 650 MiB used by the desktop; after the ttl or `crisol runtime unload --all` it
returned to 506 MiB. On that day `doctor` was 7 PASS with the 1.7B as the default (it had 7
checks then; it has 15 without `--deep`, see "How `doctor` relates").

## Hardware tuning notes (RTX 4060 8 GB, i7-8700)

`deploy/runtime/llama-swap.yaml` is generated from `config/models.yaml` by
`crisol model apply` and says so at the top, so it cannot hold comments.
The notes that used to sit in it live here:

- Never put a comment inside a `cmd` block or a macro: text in a YAML block
  scalar is passed to `llama-server` verbatim.
- Do not add `groups`: they let models run side by side on the GPU. One
  model is loaded at a time.
- Model ids are `<family>-<size>-<quant>` in lowercase. `qwen3-1.7b-q8_0`
  (the first-run default) uses `Qwen3-1.7B-Q8_0.gguf` and
  `qwen3-8b-q4_k_m` uses `Qwen3-8B-Q4_K_M.gguf` (see "Models").
- An MoE model (`--n-cpu-moe`) is not registered: see
  `docs/examples/models-moe.yaml`.
- `--threads 6` is the number of physical cores, not hyperthreads.
- The 1.7B at Q8_0 is about 1.9 GiB of weights, a 1.8 GB download.
- The 8B at Q4 is fully in VRAM, the fastest interactive option.
  `--ctx-size 16384` fits 8 GB: weights about 4.7 GiB, q8_0 KV cache about
  1.2 GiB, plus buffers. The model's maximum, 40960, does not fit.
- `ttl` is the seconds idle before llama-swap stops the process and frees
  VRAM.
- The 1.7B also has an `agent` preset at `--ctx-size 40960` for VS Code
  agent mode (see `docs/editor.md`). The 8B has none: it cannot fit that
  window on 8 GB. llama-server caps `--ctx-size` at the model's trained
  context, 40960 for Qwen3-1.7B; going higher needs rope scaling.

## Idle policy

- Inference runs in `llama-server`, started and stopped by llama-swap.
- Every model in `deploy/runtime/llama-swap.yaml` has a `ttl`: the seconds
  without requests after which llama-swap terminates the `llama-server`
  process. The process is gone, so it holds no VRAM. The default is 900.
- One model is resident at a time. Do not add llama-swap groups: concurrent
  models hold VRAM together and block GPU idle.
- The domain has no per-request residency field. A model with no `ttl`, or
  `ttl: 0`, never unloads.
- Batch jobs release the GPU themselves: `crisol bench` calls
  `ModelRuntime.unload_all()` when it finishes (`loop eval` will do the same
  once it exists).

How to verify: run `crisol doctor --provider openai_compat` with the
settings `runtime: llamaswap` and `hardware: nvidia-smi` (the defaults are
fake, and the fake runtime and detector check nothing real), wait longer
than the ttl, then check `nvidia-smi`. No `llama-server` compute process
should be listed.

## The models file

`config/models.yaml` is the source of truth for the models Crisol knows. It
has an optional `shared` block and a `models` list. The order of the list is
the priority order: the first model with a role is that role's default.
`crisol model list` shows `default_model` (the model `crisol chat` uses)
first and marks it `(default)`; the other models keep the file order, and
`crisol model apply` writes `llama-swap.yaml` in the file order too.

Each entry of `models`:

| Key | Meaning |
|---|---|
| `alias` | What you type (`crisol chat --model qwen3-8b-q4_k_m`). |
| `id` | The name llama-swap serves the model under. |
| `roles` | What the model is for: `chat`, `code` or `critic`. |
| `context_length` | Optional, tokens; becomes `--ctx-size`. |
| `file` | Optional, the GGUF name under `models_dir`. |
| `source` | Optional `{repo, file, revision}` for `crisol model pull`. |
| `flags` | Optional raw `llama-server` flags (not `--ctx-size` or `--model`). |
| `ttl` | Optional idle seconds before llama-swap unloads the model. |
| `editor_roles` | Optional list of `chat`, `edit`, `apply`, `autocomplete`: the jobs an editor client may give the model (`connect`). Default `[chat, edit, apply]`. |
| `capabilities` | Optional list (`tool_use`). When absent it is derived: `tool_use` if the launch command has `--jinja`. `[]` opts out. |
| `presets` | Optional `name -> {flags, context_length, ttl}`, served as `<id>:<name>`. |

`shared` holds `base` (the launch command every entry starts from),
`health_check_timeout` and `ttl`. Unknown keys are rejected with an error
that names the file and the key. The header of `config/models.yaml` explains
each field.

`crisol model apply` turns this file into `deploy/runtime/llama-swap.yaml`
(the flow is under "Model management"); the generated file is what
llama-swap reads, and `doctor` reads it for the ttl policy. A unit test
checks that every model of the repository's `models.yaml` is served by the
`llama-swap.yaml` in the checkout. Set `registry: yaml` in the settings to
use the file (`models_file` changes the path). The default `registry: fake`
ignores it. A missing or invalid file stops the command with an error that
names the file and the entry.

## Model ids and presets

An id is `<family>-<size>-<quant>` with an optional `:<preset>` suffix:

| Part | Meaning | Examples |
|---|---|---|
| family | the model line: lowercase letters, digits and `.`, no hyphen | `qwen3`, `qwen3.5` |
| size | parameters in billions; a MoE adds the active ones as `-a<N>b` | `8b`, `1.7b`, `30b-a3b` |
| quant | the quantization of the weights: lowercase letters and digits, groups joined by `_` | `q4_k_m`, `q8_0`, `bf16` |
| `:<preset>` | a variant of the base model (see below) | `qwen3-8b-q4_k_m:long` |

Rules for every id: the characters are `[A-Za-z0-9._-]`, the only
separator is one `:`, no part is empty, and `@` and `/` are rejected. Parsing
is lenient, so old ids such as `code-moe` still work. `model add` is strict:
a new base id must be canonical (lowercase, in the shape above); the preset
name is never checked for shape. See ADR-0027.

A preset is a variant entry of a base model. It shares the base's GGUF file
(no second download) and has its own flags, context length and ttl, stored
as only what differs from the base. llama-swap serves it as its own model
`<base>:<preset>`, so switching between the base and a preset, or between
two presets, unloads one `llama-server` and starts another: expect a reload.

## Model management

`config/models.yaml` is the source of truth. `deploy/runtime/llama-swap.yaml`
is generated from it and must never be edited by hand. The "generated, do
not edit" header is written by `crisol model apply` and the file in the
checkout has it; a hand edit is overwritten by the next `apply`. The
hardware notes it used to carry are in "Hardware tuning notes".

The flow for a new model:

```bash
uv run crisol model add qwen3-8b-q4_k_m --repo Qwen/Qwen3-8B-GGUF --file Qwen3-8B-Q4_K_M.gguf --ctx-size 16384
uv run crisol model pull qwen3-8b-q4_k_m      # checks the fit, then downloads
uv run crisol model apply                      # writes llama-swap.yaml
uv run crisol chat "hello" --model qwen3-8b-q4_k_m
```

`add`, `set` and `remove` only edit `models.yaml`; they never touch
llama-swap, so editing the registry does not unload the running model. Only
`apply` writes the generated file.

| Command | What it does |
|---|---|
| `crisol model list` | Every model and preset (the `default_model` first, marked `(default)`), whether its file is on disk, and a line when `llama-swap.yaml` is out of date or missing. |
| `crisol model show <id>` | One model's parameters and its numbers from `bench.csv`. |
| `crisol model add <id> [options]` | Registers a base (`--repo`, `--file`, `--source-file`, `--revision`, `--alias`, `--role`) or a preset on a registered base. `--ctx-size`, `--flag` and `--ttl` apply to both. |
| `crisol model set <id> [options]` | Changes an existing base or preset; an unknown id is an error, so a typo creates nothing. |
| `crisol model pull <id> [--force] [--dry-run] [--vram 8GiB]` | Checks that weights plus KV cache fit, then downloads. `--force` downloads anyway; `--dry-run` only checks. |
| `crisol model remove <base> --file\|--presets\|--all` | Deletes the GGUF, the presets, or both and the entry. `<base>:<preset>` removes that preset and takes no flag. `--file` and `--all` refuse while the model is loaded. |
| `crisol model apply [--yes\|-y]` | Generates the config, validates it with `llama-swap -validate` when the container runs, and writes it. |
| `crisol runtime status` | Loaded models, state, configured idle ttl and GPU memory when `nvidia-smi` can be read. |
| `crisol runtime unload <id>` / `--all` | Unloads one model or every model. With neither it prints a hint, unloads nothing and exits 1. There is no `restart` (ADR-0028). |

Any change to the generated file unloads the running model and cuts
in-flight requests: llama-swap watches the file and reloads it within about
2 seconds. So `apply` asks before writing when a model is running (or when
it cannot ask llama-swap which one is); `--yes` skips the question.

The folder mount also makes `deploy/runtime/.env` and `compose.yaml` visible
inside the llama-swap container (read-only, host network), so keep secrets
out of that folder.

One-time migration: Compose now mounts the `deploy/runtime` directory
(`./:/app/cfg:ro`) instead of the single file. If llama-swap was started
before this change, run `crisol ui start` once to recreate the container. It
works while Crisol's own Open WebUI is running (see `ui start` below).

Downloads and folders:

- `model_download: http` (default) uses plain HTTP. `model_download: hub`
  uses `huggingface_hub` and needs `pip install 'crisol-ai[hf]'`. There is
  no fallback from one to the other. Gated repositories need `HF_TOKEN` in
  the environment.
- `models_dir` (or `CRISOL_MODELS_DIR`) is where Crisol writes and looks for
  GGUF files. Compose mounts `MODELS_DIR` from `deploy/runtime/.env`. Keep
  them equal; `crisol doctor` warns when they differ.
- Real use needs `registry: yaml` (the default `fake` ignores
  `models.yaml` for `list` and `show`; `add` and `set` still edit it) and
  `hardware: nvidia-smi` (with the default `fake`, `pull` needs `--vram`).

Known limits:

- The fit check is calibrated on two models and does not estimate
  `--n-cpu-moe` (MoE) models (see `docs/examples/models-moe.yaml`).
- A `file` in a subfolder of the models folder always shows as missing.
- `bench.csv` can hold old ids that `model show` rejects.
- `--force` without `--vram` skips the fit check.
- Comments inside an entry changed by `add`, `set` or `--presets` are lost,
  and a flow-style `models: [...]` is refused.
- Only the path in the status note at the top was run on a real server;
  the rest is covered by fakes, recorded responses and one throwaway
  container for the mount.

## Connect VS Code (Continue)

The full guide (both editors, `--write` safety rules, `doctor` editor checks,
tab completion, troubleshooting, UNVERIFIED items and the manual session
checklist) is [docs/editor.md](editor.md); this section is the reference for
the commands.

Both `connect` commands read `config/models.yaml`, so they need the yaml
registry: set `CRISOL_REGISTRY=yaml` (or `registry: yaml` in the settings
file). With the default fake registry they exit 1 and say so.

```bash
export CRISOL_REGISTRY=yaml
uv run crisol connect continue                       # every model
uv run crisol connect continue -m qwen3-8b-q4_k_m    # only this one
uv run crisol connect continue --presets             # presets too
```

`--model/-m` (repeatable) takes an alias, a runtime id or `base:preset`;
`--presets` lists each preset after its model. The text goes to standard
output only and nothing is written to disk unless you pass `--write`.
Paste the entries under `models:` in `~/.continue/config.yaml`, or redirect
the output to that file if you have none. An unknown name, an empty `models.yaml` or a model
without `context_length` (`--ctx-size`) exits 1 with a hint on standard error.

### Writing the file (`--write`)

```bash
uv run crisol connect continue --write              # ~/.continue/config.yaml
uv run crisol connect continue --write --path ./c.yaml
uv run crisol connect continue --write --yes        # replace same-name models
```

- File missing: it is created (with its folder) with the full document.
- File exists: it is first copied to `config.yaml.bak-<YYYYMMDD-HHMMSS>`
  (a `-1`, `-2` is added if that name is taken; a backup is never
  overwritten). Every other key and model stays; only models whose `name`
  is not in the file are appended. A same-name model is skipped and listed,
  or replaced in place with `--yes`. If nothing would be added or replaced,
  the file is left as it is and no backup is made.
- The file is rewritten with PyYAML, so **its YAML comments are lost** (the
  backup keeps them). The instruction comment header is not written into an
  existing file.
- A file that is not valid YAML, is not a mapping, has a `models` that is
  not a list, or is not UTF-8 exits 1 with a message; nothing is changed
  and no backup is made. An empty or blank file is filled like a new one.
- Safe write (the same routine as the Copilot one): the old file is copied
  to the backup; the new text goes to a temp file in the same directory;
  that file is read back and checked (a YAML mapping, our models present,
  every other key and model equal to the original); only then is it
  swapped in with an atomic `os.replace`. On any failure the temp file is
  deleted and the old file stays; exit 1.
- A symlinked file stays a symlink: the file it points to is updated and
  the backup is made beside that file. A link to a missing file exits 1.
- The command prints the names added, skipped and replaced and the backup
  path.

## Connect VS Code (Copilot Chat)

```bash
export CRISOL_REGISTRY=yaml
uv run crisol connect copilot                        # every model
uv run crisol connect copilot -m qwen3-8b-q4_k_m     # only this one
uv run crisol connect copilot --presets > fragment.json
```

Same `--model/-m` and `--presets` as above. The output is the array VS Code
keeps in `chatLanguageModels.json`: one group (`name` Crisol, `vendor`
`customendpoint`, `apiType` `chat-completions`) with one model per entry
(`id`, `name`, `url` ending in `/v1`, `toolCalling`, `vision`,
`maxInputTokens`). It goes to standard output (so it can be piped or pasted)
and the paste steps go to standard error. Nothing is written unless you pass
`--write` (below). Paste
the group into the array of the file: `~/.config/Code/User/` on Linux,
`~/Library/Application Support/Code/User/` on macOS, `%APPDATA%\Code\User\`
on Windows. The same hints and exit code 1 apply as for `continue`. Copilot
gives chat and agent mode only, not tab completion.

### Write it for me: `--write`

```bash
uv run crisol connect copilot --write                    # VS Code
uv run crisol connect copilot --write --editor insiders  # or vscodium
uv run crisol connect copilot --write --path ~/x/chatLanguageModels.json
uv run crisol connect copilot --write --yes              # replace same ids
```

With `--write` the group is merged into VS Code's `chatLanguageModels.json`
instead of printed. The default file is `~/.config/Code/User/` on Linux
(`$XDG_CONFIG_HOME` when set), `~/Library/Application Support/Code/User/` on
macOS and `%APPDATA%\Code\User\` on Windows; `--editor insiders` and
`--editor vscodium` use `Code - Insiders` and `VSCodium` instead. `--path`
overrides all of that. Named VS Code profiles live under
`User/profiles/<id>/` and are not detected: pass their file with `--path`.

What it does to an existing file:

- Only a strict JSON array is accepted. A file with `//` or `/* */`
  comments (JSONC) is **refused on purpose**: `--write` does not support
  JSONC, because rewriting it would drop the comments. Bad JSON, another
  top level or a file that is not UTF-8 also exit 1 and leave the file as
  it was (no backup). An empty or blank file counts as `[]`. A symlinked
  file stays a symlink and the real file is updated; a link to a missing
  file exits 1.
- Our group is the one with `vendor` `customendpoint` and `name` `Crisol`.
  Without it, the group is appended (no `apiKey`). With it, the group keeps
  its other fields (the `apiKey` reference, `apiType`) and the models are
  merged by `id`: missing ids are added, same ids are skipped (`--yes`
  replaces them), and empty placeholder models (empty `id`, the row VS Code
  adds for a new group) are dropped. Other groups are not touched. The file
  is written tab-indented, like VS Code.
- Safe write: the old file is copied to `chatLanguageModels.json.bak-<time>`
  (an older backup is never overwritten); the new text goes to a temp file
  in the same directory; that file is read back and checked (strict JSON, an
  array, our group with every model, every other group equal to the
  original); only then is it swapped in with an atomic `os.replace`. On any
  failure the temp file is deleted and the old file stays; exit 1. The
  routine is shared with `connect continue --write`.
- Race with VS Code: just before the swap the file's modification time and
  size are compared with those taken when it was read; if they differ the
  command exits 1 with "changed while writing; run again" and leaves the
  file as VS Code saved it. The window between that check and the swap is
  a few microseconds and cannot be closed without file locking, so a save
  inside it would still be lost (the backup has the previous version). Close
  VS Code's editor tab of the file, or run again if you doubt it.
- When there is nothing to change it prints `unchanged` and touches nothing
  (no backup). A missing file (and its folder) is created the same way.

The fragment has no `apiKey`: VS Code asks for the key or keeps it in its own
secret storage, and the local server does not check it, so any text such as
`unused` works. The layout and the `url` rule (VS Code appends
`/chat/completions` itself) were checked against a file VS Code 1.150.0
wrote.

UNVERIFIED: `maxOutputTokens` is left out because Crisol does not know it;
whether the server needs a key at all; how well each local model calls tools.

## Troubleshooting

- `apply` validates the new config in the running container of the
  Compose service `llama-swap` found through `deploy/runtime/compose.yaml`
  (`docker compose -f ... ps llama-swap`). A container started another
  way or under another Compose project is not found, and `apply` then
  writes the file and says "NOT validated". The service name is not a
  setting.
- Crisol's stack uses host networking, so it cannot run next to another
  llama-swap on the same host: both want the same port. Stop the other one
  or change the port in both the Compose file and `CRISOL_BASE_URL`.

## How `doctor` relates

`crisol doctor` checks the policy above. This is the one table of its checks (what each looks at, what a bad result is, and the fix); the README, the editor guide and the plan link here. The fifteen checks that run without `--deep`, in the order they run (an orphaned-GPU check that finds no GPU says "skipped: no GPU detected"):

| Check | Looks at | Result | Fix |
|---|---|---|---|
| Server reachable | the server's model list | FAIL if it does not answer | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Default model configured | the registry and the server | FAIL if the alias is unknown or not served | Set `default_model` to a registered alias; add it to `llama-swap.yaml` or start the server |
| Model files present | the registered models and `models_dir` | WARN for each model whose GGUF is not in the folder (a `file` in a subfolder is "not checked") | `crisol model pull <id>`, or `crisol model remove <id> --all` if abandoned |
| Models folder matches the .env | `CRISOL_MODELS_DIR` and `MODELS_DIR` in the `.env` | WARN if they differ; "not checked" when it cannot tell | Set both to the same folder, then `crisol ui start` |
| TTL policy | the llama-swap YAML | WARN if a model has no ttl or `ttl: 0` | Set a `ttl` on the model ([ADR-0005](adr/0005-finite-ttl-one-resident-model.md)); set `llama_swap_config` if the file cannot be read |
| Multiple models running | running models | WARN if more than one | Remove llama-swap groups or matrix entries |
| Orphaned GPU process | `nvidia-smi` and running models | WARN if the GPU is held while no model runs | `crisol runtime unload --all`, then recreate the container if it stays held |
| Open WebUI reachable | `GET http://127.0.0.1:3001` (2 s) | WARN if it does not answer 2xx (the UI is optional) | `crisol ui start`; on the first start wait a minute or two |
| Image pinned | `LLAMA_SWAP_TAG` and `OPEN_WEBUI_TAG` in `deploy/runtime/.env` | WARN if a tag is missing, empty or floating (`latest`, `main`, `cuda`, ...) | Pin a versioned tag in `deploy/runtime/.env` ([ADR-0015](adr/0015-runtime-stack-in-pinned-docker-compose.md)); run from the checkout root |
| Editor endpoint answers | `GET /v1/models` | FAIL if it does not answer (a 401 counts as an answer) | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Editor key consistent | `GET /v1/models` without a key | FAIL on a 401 (a key problem); WARN when nothing answers | Remove `apiKeys` from the llama-swap config (crisol sends no key) |
| Editor models listed | the generated config and `/v1/models` | FAIL naming each generated id (presets too) that is not listed | `crisol model apply`, then check that llama-swap loaded it |
| Editor tool calling advertised | models generated with tool use | WARN if `function_calling` is not advertised (key name unverified) | Informational: llama-swap may not advertise it |
| Editor context length | the `--ctx-size` and `context_length` | FAIL below the window, WARN when none is advertised | Compare `--ctx-size` with the entry; `crisol model apply` |
| Editor agent context | the generated models (no request) | WARN only when no tool-capable entry (model or preset) has a window of 40000 tokens (VS Code agent mode sends about 36k before you type); PASS names what works | `crisol model add <id>:agent --ctx-size 40960`, then `crisol model apply`; a model that does not fit 8 GB at that size cannot do agent work |

`crisol doctor --deep` adds five editor checks that send real requests and
load a model (the first registry model with a preset, else the first one),
so it is opt-in and can take a minute. Every other check is read-only;
this one is not: the preset probe asks for another id than the first four,
so llama-swap can swap the model that is loaded now for a different one
(check `crisol runtime status` afterwards). "Editor deep: streamed chat" (SSE then
`[DONE]`), "tool call" (`tool_calls` returned), "/v1/completions", "/infill"
(a clear "not supported" is a WARN, never a FAIL) and "preset id" (a request to
`<id>:<preset>`; a WARN when no model has a preset). They judge only the
status, the JSON shape and the SSE framing, never the generated text. In
`--json` each check has a `group` (`server` or `editor`).

Checks that depend on a running server are reported as skipped when the
server is down. `doctor` exits with 1 when a check is a FAIL.
Open WebUI is optional, so its check is never a FAIL. On the first start
the container can take a minute or two to answer (it downloads an embedding
model): wait, then run `crisol doctor` again. There is no VRAM headroom check, so check the headroom by hand when you tune.

## Thinking models (Qwen3)

Qwen3 thinks before it answers. llama-server (v280) sends that text as
`reasoning_content`, apart from `content`, and it counts as completion
tokens: a short question took 268 tokens with thinking and 4 without.
`think: false` in the settings (or `CRISOL_THINK=false`, or
`crisol chat --no-think`) sends `chat_template_kwargs: {enable_thinking:
false}`. `crisol bench` uses the same setting, so measure with the setting
you will use. `think: true` and `crisol chat --think` send nothing: the
server default (thinking on) applies, and `--think` just cancels
`think: false` from the settings. See ADR-0021.

## Tuning procedure with `crisol bench`

`crisol bench` sends the fixed prompts of `config/bench/prompts.yaml` (one
short, one long) through a model and prints generation speed, prompt speed,
the time to the first token, the load time and the VRAM in use. It appends
one row per prompt to a CSV file. Run it when nothing else uses the GPU: the
VRAM baseline is read once at the start and only when no model is running,
and other loads change the speeds.

The bench turns the server's prompt cache off (`cache_prompt: false`) on
every request, so the prompt numbers (prompt speed, prompt eval, and so the
wall time to the first token) are cold-prompt numbers: the whole prompt is
processed each time. A chat that repeats a long prefix can be faster than
the bench shows, because normal chat keeps the cache on.

### Settings for a real run

The defaults are fakes, so a real run needs the provider, the runtime, the
registry and the hardware detector (for VRAM). With the fake runtime `bench`
prints a warning on standard error: the fingerprint is `unknown`, the VRAM is
made up and nothing is unloaded.

```bash
export CRISOL_PROVIDER=openai_compat
export CRISOL_RUNTIME=llamaswap
export CRISOL_REGISTRY=yaml
export CRISOL_HARDWARE=nvidia-smi
# optional: CRISOL_BENCH_CSV=/path/to/bench.csv
```

### Running it

```bash
uv run crisol bench                              # the default model
uv run crisol bench -m qwen3-1.7b-q8_0 --repeat 5
uv run crisol bench -m qwen3-1.7b-q8_0 --presets # base, then each preset
uv run crisol bench -m <a> -m <b> --no-think     # several models, one run
```

- Each prompt gets one warmup request, which is discarded, and then
  `--repeat` measured requests (3 by default, at least 1). The row stores the
  median. If the model was not loaded, the warmup wall time is stored as the
  load time.
- `--think` and `--no-think` turn thinking on or off for every prompt and are
  recorded in the row. Without either, the `think` setting is used.
- `-m` can be repeated; the models run one after another, each cold. With
  `--presets` every preset of each given base model is benched too, as
  `<base>:<preset>`, after the base. A failing model stops the run; the rows
  already written stay.
- A `<model>:<preset>` id is checked against the registry before anything is
  sent, so a typo fails at once with a message instead of coming back from
  llama-swap. A plain name that is not in the registry is used as a
  llama-swap id and a warning goes to standard error; `--presets` warns when
  a base has no presets. A llama-swap id that contains `:` is read as a
  preset id.
- Reading the spread: it is `(max - min) / median * 100` over the measured
  repeats, for generation and for prompt speed. A small spread (a few percent)
  means the median can be trusted; a large one means the machine was busy or
  the run is too short, so repeat it. One repeat has no spread.

### Reading the results

```bash
uv run crisol bench report                 # latest run of each combination
uv run crisol bench report --all           # every run
uv run crisol bench report --wide          # add date, fingerprint, build
uv run crisol bench report -m qwen3-8b-q4_k_m
uv run crisol bench report --csv /path/to/bench.csv
```

The report is read only. It shows a table by model, preset, case and think
switch, with the presets next to the base model. The default columns fit a
100-column terminal: `model`, `preset`, `case`, `think`, `gen tok/s`,
`vs base %`, `prompt tok/s` (long case only; a short prompt gives a
meaningless speed), `prompt eval s`, `first token s` (wall time), `load s`,
`VRAM MiB`, `vs base MiB` and `runs`. A narrower terminal folds a long model
id onto a second line instead of cutting it. `--wide` adds `spread %`,
`base MiB` (the idle baseline), `build`, `date` and `fingerprint`; use it on
a terminal of about 150 columns or more. `--all` lists every run instead of
the latest of each combination (add `--wide` to tell the runs apart by date
and fingerprint). A `*` after a number marks a noisy row: one repeat, or a
spread above 10%. Do not trust small differences on those rows. A `-` means
unknown or not shown (for example columns missing in an old row).

Figures recorded on this machine on 2026-12-19, in the research spikes
(`docs/research/phase-6-benchmarks.md`), before the repeats and the median:
generation about 109-117 tok/s on `qwen3-1.7b-q8_0` and about 44-48 tok/s on
`qwen3-8b-q4_k_m`; the `agent` preset of the 1.7B used about 1.5 GB more
VRAM than the base (a 40960-token window). They are single runs, not a
preset-versus-base table; that table comes from real runs with the new bench
and is not filled in yet.

### Tuning the MoE model

Run the bench for the MoE model at several `--n-cpu-moe` values. For each
value, edit the model's flags in `config/models.yaml`, run
`crisol model apply` (llama-swap reloads the generated config within
about 2 seconds and unloads the running model), and run the bench again:

```bash
uv run crisol model apply
uv run crisol bench --model <your-moe-id>
```

`--n-cpu-moe 28` is only a starting point. `docs/examples/models-moe.yaml`
shows an MoE entry to merge into your own `config/models.yaml` (set the
real GGUF `file` and `source` first).

1. Pick the fastest setting that leaves about 0.8-1 GB of VRAM headroom at
   your target context. Running at the limit causes instability. Look at the
   `vram_after_case_mb` column (one reading of GPU 0 after each case, not a
   peak, so the real peak may be a little higher) and compare it with the
   card's total memory.
2. Each row stores a fingerprint of the model's launch command with the
   macros expanded, so results stay comparable after you change flags or
   hardware. Rows with the same fingerprint used the same flags.
3. After a GPU upgrade, repeat the procedure. The likely outcome is fewer
   CPU-offloaded experts and a larger context. The tuning file changes, the
   code does not.

Keep comments outside the `cmd` blocks of the YAML: text inside a block
scalar is passed to `llama-server` verbatim.

### The CSV

The default path is `~/.local/share/crisol/bench.csv` (setting
`bench_csv`). The header is written once; runs accumulate in the same file.
The header is the schema version (ADR-0032): an older file is read as it is
and rewritten with the current header the next time a row is appended; a
header Crisol does not know raises an error and the file is left alone.

| Column | Meaning |
|---|---|
| `at` | When the row was measured. |
| `model` | The llama-swap model id (`model` or `model:preset`). |
| `case` | The prompt case (`short` or `long`). |
| `prompt_tps` | Prompt processing speed, tokens per second (median). |
| `gen_tps` | Generation speed, tokens per second (median). |
| `ttft_s` | The server's prompt-evaluation time in seconds (`prompt_ms`). Not the wait the user sees, and it leaves out the load. The name is kept for old files. |
| `peak_vram_mb` | Legacy, empty in new rows. Old rows hold one reading, not a peak. |
| `flags_fingerprint` | Short hash of the launch command. |
| `think` | The thinking switch used: `true`, `false` or empty for the server default (the report shows `on`, `off` or `-`). |
| `ctx` | The context size of the model. |
| `preset` | The preset name, empty for a base model. |
| `vram_baseline_mb` | VRAM in use at the start of the run with nothing loaded, in MiB. |
| `server_build` | llama.cpp build from the reply's `system_fingerprint`, `b<build>-<commit>`; empty if it has another form. |
| `repeats` | Measured requests behind the medians. |
| `gen_spread_pct` | Generation spread, `(max - min) / median * 100`. |
| `prompt_spread_pct` | Prompt speed spread, same formula. |
| `vram_after_case_mb` | VRAM in use on GPU 0 right after the case, in MiB. One reading, not a peak; other GPUs are not read. |
| `wall_ttft_s` | Client-side seconds from the request to the first chunk with text. |
| `load_s` | Warmup wall time when the model was not loaded; empty otherwise. Approximate. |

The prompts must stay stable: rows are only comparable while the prompts do
not change.

## Quality eval with `crisol bench eval`

`bench` measures speed; `bench eval` measures whether a model gets small
public tasks right. It sends the copied items of three sets (ADR-0033) and
scores each reply with a rule, not with a model:

- **IFEval** (97 prompts): our own port of the string rules of the original
  checks. Strict scoring only (no loose variant).
- **GSM8K** (50 problems): the prompt asks the model to end with
  `#### <number>`. The answer is that number; if the marker is missing, the
  last number in the reply.
- **BFCL** (40 items): the model gets tools and must call the right function
  with the right arguments. It needs `llama-server` started with `--jinja`
  (without it no tool call comes back and every item fails); `bench eval`
  says so when that happens.

```bash
uv run crisol bench eval -m qwen3-1.7b-q8_0                 # all three suites
uv run crisol bench eval -m qwen3-1.7b-q8_0 --presets       # base, then presets
uv run crisol bench eval -m <a> -m <b> --suite gsm8k --limit 30
uv run crisol bench eval -m qwen3-1.7b-q8_0 --no-think      # much faster
uv run crisol bench eval report                             # pass counts, ranges
uv run crisol bench eval compare <a> <b> --suite ifeval     # paired
```

The settings of a real run are the ones of `bench` (provider, runtime,
registry, hardware). The results go to `~/.local/share/crisol/eval.csv`
(setting `eval_csv`, environment `CRISOL_EVAL_CSV`, or `--csv`); the file is
apart from `bench.csv`. `--limit N` runs the first N items of each suite.
`--think/--no-think` is recorded in each row. The server's prompt cache is
off for every request.

While an entry runs, one line per finished item is printed, for example
`  ifeval 12/97 ifeval-136 passed` (`failed`, and `(truncated)` when the reply
was cut at the token limit); the counter is per suite. A run with more than
60 items per model (no `--limit`, or a limit that leaves more) first prints
how many entries and items it will score, says it can take hours with
thinking on and what `--limit N` and `--no-think` do, and asks `Run it?`
(default No). Answering no ends the command with exit 0 and "nothing was
run"; no request is sent. `--yes` skips the question. When standard input is
not a terminal and `--yes` is absent, the command stops with exit 1 instead
of waiting.

Columns of `eval.csv`: `at`, `model`, `preset`, `think`, `suite`, `item_id`,
`passed`, `detail`, `completion_tokens`, `server_build` and `run_id`. The
`run_id` is the same for every row of one `bench eval` entry (one model or
preset), so two runs of the same id can be told apart. A reply cut at the
token limit is marked as truncated in `detail`; a truncated reply usually
fails, so many of them mean the limit, not the model, decided the score.

Reading the numbers: the report prints the passed count out of the total and
a 95 percent range (Wilson). With 50 items the range is wide (a half-width of
about 14 points near 50 percent), so two close scores are not different. For
two models, `bench eval compare A B --suite S` pairs the items both ran and
counts the ones only one passed; it calls the models different only after an
exact sign test. Thinking-on and no-think scores are not comparable: compare
runs with the same switch.

### Real numbers

Entry run on 2026-12-20 (UTC), server build `b13119-d26407674`, thinking on
(the default setting), all items of each suite, 95 percent range:

| Model | Think | IFEval | GSM8K | BFCL |
|---|---|---|---|---|
| `qwen3-1.7b-q8_0` | on | 66/97 (68%, 58-76%) | 44/50 (88%, 76-94%) | 38/40 (95%, 83-99%) |

Ten items were truncated at the 4096-token limit. Average completion tokens:
IFEval 1246, GSM8K 1169, BFCL 251.

A short run on 2026-12-19/20 (UTC), same server build `b13119-d26407674`,
thinking off (`--no-think`), the first 20 items of each suite, 95 percent
range:

| Model | Think | IFEval | GSM8K | BFCL |
|---|---|---|---|---|
| `qwen3-1.7b-q8_0` | off | 14/20 (70%, 48-85%) | 17/20 (85%, 64-95%) | 18/20 (90%, 70-97%) |
| `qwen3-1.7b-q8_0:agent` | off | 14/20 (70%, 48-85%) | 17/20 (85%, 64-95%) | 18/20 (90%, 70-97%) |
| `qwen3-8b-q4_k_m` | off | 17/20 (85%, 64-95%) | 18/20 (90%, 70-97%) | 20/20 (100%, 84-100%) |

Average completion tokens: 1.7B 274 (IFEval), 216 (GSM8K), 40 (BFCL); 8B 275,
286, 42. The `agent` preset only changes the context size, so its counts equal
the base model's.

Thinking-on and thinking-off scores are not comparable, so the two tables must
not be read against each other. With 20 items a range is wide (about 20 points
either side), so these numbers are a first look, not a ranking.

Paired comparison, 1.7B (A) against 8B (B), same 20 items per suite:

| Suite | Only A | Only B | Difference | Range | Sign test p |
|---|---|---|---|---|---|
| IFEval | 0 | 3 | -15.0 pts | -30.6 to +0.6 | 0.250 |
| GSM8K | 1 | 2 | -5.0 pts | -21.8 to +11.8 | 1.000 |
| BFCL | 0 | 2 | -10.0 pts | -23.1 to +3.1 | 0.500 |

None of the three differences can be told from noise. The 8B is ahead on every
suite, but that is not proven, and the default stays `qwen3-1.7b-q8_0`.

The full run (all items of every suite, thinking on, agent preset and
`qwen3-8b-q4_k_m`) was not run because it is too slow (hours: one entry takes
30 to 60 minutes or more). Deferred to Phase 11, which runs the long GPU
measurements on a separate computer (decided 2026-12-20), not on the owner's
personal PC. To run it, with the GPU free:

```bash
uv run crisol bench eval -m qwen3-1.7b-q8_0 --presets --limit 20
uv run crisol bench eval -m qwen3-8b-q4_k_m --limit 20
# a faster pass; its scores are not comparable with the thinking-on ones:
uv run crisol bench eval -m qwen3-1.7b-q8_0 -m qwen3-8b-q4_k_m --presets --no-think --yes
uv run crisol bench eval report
```

Run the full sets (no `--limit`) for numbers that can go in this table.

## Tuning server settings with `crisol tune`

`crisol tune` finds good server settings (context size, KV cache type,
batch sizes and so on) by measurement, with a small designed experiment
instead of guessing. The decision is ADR-0035 and the example experiment is
`config/tune/ctx-kv-batch.yaml` (context size, KV cache type and ubatch for
chat on `qwen3-1.7b-q8_0`; copy it and change it). Results go to
`tune_dir` (setting `tune_dir`, default `~/.local/share/crisol/tune`), one
folder per experiment.

Environment of a real run. The defaults are fakes, so a plain
`crisol tune noise` or `crisol tune run` fails with "no GPU sensor answered".
Set these first (the same four as for `bench`):

```bash
export CRISOL_PROVIDER=openai_compat   # real requests, not the fake model
export CRISOL_RUNTIME=llamaswap        # applies each scratch setting
export CRISOL_REGISTRY=yaml
export CRISOL_HARDWARE=nvidia-smi      # the GPU sensor (VRAM, power, heat)
```

`CRISOL_HARDWARE` is the one the error names. `tune` reads `models.yaml`
whatever `registry` is, so `CRISOL_REGISTRY` is not needed by `tune` itself
(it is needed by `bench` and `connect`); it does no harm. Each can also be
set in the settings file (`provider`, `runtime`, `registry`, `hardware`).

Rules of use:

- Fast runs only. This is a personal machine, so nothing long runs unless
  you start it, and every command that uses the GPU says how long it takes
  and asks first (`--yes` skips the question; it is required without a
  terminal).
- A block is one sitting of about 20 minutes. A stopped block resumes where
  it stopped and does not repeat a finished run.
- The GPU must be free. Close other programs that use it: the VRAM and the
  temperature are read before each run, and a run that starts dirty is
  marked and left out of the analysis.
- A short run is a hint, not proof. Every table shows its range, and the
  report never calls an effect real when it is smaller than the noise.

The commands, in order:

1. `crisol tune plan FILE` shows the design (runs, blocks, aliasing,
   estimated time) and runs nothing. It also reports a leftover scratch
   preset from a crashed run.
2. `crisol tune noise FILE` runs the baseline several times and shows how
   much each response varies. It states the smallest effect the experiment
   can see.
3. `crisol tune run FILE` runs one block, in random order, resuming where it
   stopped. `--block N` picks a block and `--max-minutes M` starts no new run
   after M minutes. Run it once per block, in separate sittings.
4. `crisol tune report FILE` shows the effects, interactions, a curvature
   check and the residuals of each response. It is read only.
5. `crisol tune choose FILE` shows the best point inside the tested box that
   meets every limit, and a Pareto listing of the measured means. It keeps
   the current setting when the gain is below the noise. It writes nothing.
6. `crisol tune confirm FILE` runs the best point and the baseline in one
   block, checks the measured values against the prediction and the limits,
   then runs the quality guard (the sign test of `bench eval compare`, 20
   items, thinking off). It exits with code 1 when the check fails. The guard
   is a veto, not proof: 20 items catch only big drops.
7. `crisol tune apply FILE --name NAME` writes the preset `<model>:NAME` to
   `models.yaml`. It refuses without a passing confirmation and never
   overwrites a preset. The evidence goes to `applied.csv` in the experiment
   folder. Then run `crisol model apply` as usual.

How a setting reaches the server: `tune run` edits one scratch preset,
`<model>:tune` (the name is reserved), in `models.yaml` and removes it at the
end. llama-swap reloads its config by polling, so a change costs about 2 to
3 s (spike S1), and the runner waits until the server reports the new
setting before it sends a request. If a crash leaves the scratch preset,
`tune plan` reports it and the next run removes it.

What the numbers mean:

- Power comes from the `nvidia-smi` power samples. On this GPU
  `power.draw` is `[N/A]`, so the sensor reads the "Power Samples" block of
  `nvidia-smi -q -d POWER` (spike S2b). That value is smoothed over about
  2.4 s: short peaks are lost, and the energy per token of a short request
  reads low. Compare settings with each other, not with a power meter.
- The KV cache size and the extra context that still fits are computed from
  the model header and labeled as estimates. Against the load log of the
  1.7B the formula matched exactly (0 % error, f16, q8_0 and q4_0, spike
  S5). The estimate and the fit check round the context up to 256, as the
  server allocates it.
- Flags in the experiment file must exist in the pinned build (b13119, spike
  S4). There is no `--mlock` or `--no-mmap` in it: use `--load-mode`
  (`auto`, `none`, `mmap`, `mlock`, `mmap+mlock`, `dio`). When a flag is
  repeated the last one wins with no warning (spike S3), so do not repeat
  one.
- Quantized V cache needs flash attention on (the stack sets it).

Measured: the slow test that runs one block against a throwaway
llama-swap passed on the real GPU in 16 s, after the reload fix 50c3283
(the check accepts a context size rounded up to a multiple of 256; the
server does round to 256 with flash attention on and off, recorded in
spike S7).

Noise of this machine (1.7B Q8_0, 4 repeats of `tune noise`, 20 runs, spike
S6): tokens/s 109.0 with a pooled sd of 1.06 (1.0 %), VRAM 3596 MiB (sd 8),
power 102.4 W (sd 0.40), energy 0.937 J/token (sd 0.0089), temperature sd
2.8 C (mostly drift inside a block). Warm first-token time 26.7 ms (sd 1.0
to 1.4 ms). A setting change, from the file rename to the first token on
the new setting: mean 2.90 s, sd 0.27 s over 8 changes. An effect must be
larger than about 1.4 tokens/s (1.3 %), 8 MiB of VRAM, 0.6 W or 0.015
J/token to be told from noise with a 5-run baseline; two means of 3 runs
need about 2 tokens/s. The KV formula was checked against the load log
(S5). The numbers above were taken with the limit
`abort_if_foreign_gpu_mb_over` raised to 8000, before the foreign-memory
check was fixed (see S6); the check now reads the memory in use before the
scratch model loads. The shipped example sets the limit to 1000 MiB because
a desktop session holds 300 to 700 MiB of GPU memory with no model loaded
(376 MiB was seen), which a limit of 300 marks as dirty on every run. The
domain default stays 300 for a file that does not set it. The limit is
covered by unit tests. The limit of 300 was run live (every run was dirty);
1000 has not been run live. The spike data is in `docs/research/phase-7-spikes.md`.

Known limits: `tune run` and `tune noise` do not call the fit check first,
they print only the measured responses, and a failed run is not retried
automatically (run the block again to resume).

Known limits of the analysis (from review, recorded so nobody reads more into
a result than it holds):

- The pure-error estimate of the noise ignores the block term. This errs on
  the safe side (it can only make the noise look larger or equal) but it can
  hide a real effect. Backlog item only; no code change.
- Effects are kept by the rule |t| >= 2, while the effect bar shown in the
  report uses the exact t value for the degrees of freedom at hand; the two
  can disagree near the edge.
- The quality guard at 20 items vetoes only large losses: a 5-0 split in
  favor of the baseline still gives p = 0.0625, so it does not veto.
- The verdict compares the mean of 3 confirmation runs with an interval built
  from a single observation, so it is not a like-for-like comparison.
- Energy for short requests reads low: the Power Samples are smoothed over
  about 2.4 s. `tune plan` warns when `max_tokens` divided by the assumed
  speed is under 10 s and energy is a response.
- The block is coded as a numeric column in the model, not as a category.
- `Experiment.baseline` cannot be loaded from the experiment file yet.

## Measuring performance

`crisol perf` times Crisol's own commands, the stack and the memory it uses,
and keeps one row per probe in `~/.local/share/crisol/perf/perf.csv`
(`CRISOL_PERF_DIR` or `perf_dir` in the settings moves the folder). Each row
carries the commit (the whole sha), the version, the machine text (cpu, RAM,
GPU and driver) and the llama-swap build. Reports give numbers and ratios,
never a verdict.

### The sittings

Run them in this order. Every `run` says how long it takes and asks first;
`--yes` skips the question.

1. Sitting 1, no stack needed: `crisol perf run --yes`. With no `--group`
   it runs only the probes that need neither the stack nor the GPU:
   `cli.help`, `cli.version`, `cli.imports`, `memory.rss_help` and
   `memory.rss_tune_plan`.
2. Sitting 2: `crisol perf run --group cli --yes` with the stack up and the
   UI stopped. It runs `doctor --deep`, which loads a model, it rewrites
   the generated llama-swap config and then restores it, and it times
   `ui start` (the `cli.ui_start` probe belongs to this group). The probe
   refuses when port 3001 is in use, when an `open-webui` container of this
   project exists, or when llama-swap is down.
3. Sitting 3: `crisol perf run --group stack --yes` with the GPU free, at
   most 20 minutes. It times model load and swap.
4. Sitting 4, the developer tools, on the CPU only:
   `make perf-tooling ARGS="check"` (three `make check` runs), `ARGS="mutate"`
   (one small module), `ARGS="tests"` (the slowest tests and the suite
   total), `ARGS="ci"` (reads GitHub Actions, read only) or `ARGS="all"`. They
   run at `nice -n 19` with a 10-minute cap; a run cut by the cap is
   `partial`, not `ok`. `make mutate-progress FILES=...` is `make mutate` with
   a progress line and the time left. Both scripts are standard library only
   and write to the same CSV.
   A test run whose pytest exit code is not 0 marks the suite row and every
   test row `partial` (note `exit code N`); that is why the first baseline's
   `tooling.*` rows are `partial`.

### Profiles

`crisol perf profile [COMMAND]...` runs a command in this process under
`cProfile` and stores the slowest functions in `profile.csv`, as two tables:
by own time and by call count. Without a command it profiles all of them
(`help`, `doctor`, `connect continue`, `tune plan`, `tune report`,
`bench report`, `bench eval report`, `tests`). The profiler slows a command
down; the overhead factor (profiled time over plain time) is printed with the
tables, and profile seconds are not real seconds. Use the tables to find where
to look, and the timing rows for real times. `crisol perf report --profile
[--command C]` shows the stored profiles.

### Reading the results

- `crisol perf report [--group G] [--sha S] [--baseline S]` prints one table
  per group. `--baseline` adds the ratio to that commit. `--write-doc` writes
  `docs/perf-baseline.md` from the latest run.
- `crisol perf compare BEFORE AFTER` prints the probes of two commits. A
  change is marked only when the two ranges (min to max) do not overlap. A
  bigger median inside overlapping ranges reads "ranges overlap": the runs
  cannot tell it from noise, so the two are not comparable on that probe.
  "only in A" or "only in B" means one commit has no row for the probe. A row
  whose status is `partial` or `failed` was cut or broken; do not compare it.
- Compare runs from the same machine. The machine text is in every row and the
  baseline document lists the machines it covers.
- Speed in tokens per second is stored and shown as seconds per token, with
  the speed in the label (for example `stack.tokens_per_s (s per token, 40.0
  tokens/s)`). Every probe is then a time, so a ratio above 1 always means
  slower.

## Open WebUI

`deploy/runtime/compose.yaml` also defines `open-webui`, the chat UI. It is
connected to llama-swap only (ADR-0004, ADR-0015):

- Image `ghcr.io/open-webui/open-webui:${OPEN_WEBUI_TAG}`, a pinned release
  from `.env` (`.env.example` has the pinned one, v0.14.0). Bump it on purpose. It has been run live once
  (2026-12-13): login, `qwen3-8b-q4_k_m` in the model picker and a reply from
  the model, started with `crisol ui start`.
- Host networking, with `HOST=127.0.0.1` and `PORT=3001`: the UI is at
  `http://127.0.0.1:3001` and is not reachable from other machines. Host
  networking is needed because llama-swap listens on 127.0.0.1 only.
- The only connection is `http://127.0.0.1:8080/v1` (llama-swap), so the
  model list is llama-swap's list. The Ollama connection is off, and so are
  telemetry, analytics and the version update check. It has no model
  backend other than llama-swap, but it may still download embedding
  models (and Whisper models if you use voice) from Hugging Face the first
  time you use them. `ENABLE_VERSION_UPDATE_CHECK` was verified in the
  Open WebUI source at tag v0.14.0; nothing was observed on the network.
- Auth: `WEBUI_AUTH=true`. The first account you create is the admin; keep
  login on even though the UI is local. Disabling it cannot be undone once
  accounts exist.
- Chats and settings live in the named volume `open-webui-data`. It survives
  `docker compose down`; `down -v` deletes it.
- Port 3001 must be free. Stop any other Open WebUI first.

Open WebUI stores most settings in its database after the first start, so
the variables in the Compose file only set the first-run values. Change
them later in the Admin Settings screen, or delete the volume.

Start and stop it with `crisol ui`, from the root of the checkout (the
Compose file path is relative to the current directory; Compose reads
`deploy/runtime/.env` because it sits next to the file):

```bash
crisol ui         # start, wait until Open WebUI answers (up to 30 s), then open
crisol ui start   # docker compose -f deploy/runtime/compose.yaml up -d llama-swap open-webui
crisol ui open    # opens http://127.0.0.1:3001 and prints it (no waiting)
crisol ui stop    # docker compose -f deploy/runtime/compose.yaml rm -s -f open-webui
```

- `start` names both services, so one command gives a working chat. Compose
  leaves a running, unchanged llama-swap alone.
- After `docker compose up -d`, `start` waits until Open WebUI answers
  HTTP on `http://127.0.0.1:3001` (2xx, asked once per second, up to 30 s)
  and prints "Waiting for Open WebUI to start (up to 30 s)..." once, then
  "Open WebUI is ready at http://127.0.0.1:3001". If it answers at once
  there is no waiting message. This wait was released in v0.4.1. On the timeout it says Open WebUI is
  still starting and exits 0 (the containers are up); bare `crisol ui` then
  does not open the browser. Check again with `crisol ui open` or
  `docker compose -f deploy/runtime/compose.yaml logs open-webui`.
- `open` does not wait: if Open WebUI does not answer it prints "Open WebUI
  is not answering yet; opening anyway" and opens the browser.
- `stop` touches `open-webui` only. It never removes llama-swap or the
  `open-webui-data` volume (`rm` does not delete named volumes).
- `start` with port 3001 in use: if the port is held by this Compose
  project's own `open-webui` (checked with `docker compose ps --status
  running -q open-webui`), `start` says so and still runs `docker compose up
  -d`, which is idempotent and recreates only the services whose Compose
  definition changed. If something else holds the port (for example an old
  standalone container), `start` refuses and tells you to stop it.
- Errors are one line: docker not installed, the Compose file not found,
  or compose failing (with its exit code).
- If you ran Open WebUI by hand before (for example a standalone
  `open-webui` container on port 3001), stop it yourself first
  (`docker stop open-webui`). `crisol ui` does not touch containers it
  did not create, and both want port 3001.

### Smoke test

`tests/integration/test_live_open_webui.py` runs the real `crisol ui start`
and `crisol ui stop` against Docker and checks that the UI answers on
`http://127.0.0.1:3001`, listens on loopback only, and that `stop` keeps
llama-swap and the `open-webui-data` volume. Run it from the checkout:

```bash
uv run pytest -m slow tests/integration/test_live_open_webui.py
```

It skips (and touches nothing) when Docker, `deploy/runtime/.env` or
llama-swap is missing, or when port 3001 is busy. Run `crisol ui stop`
first if your Open WebUI runs there; the test never stops a container it
did not start. The first start can take several minutes (embedding model
download). It creates no account and opens no browser.

## Known gap: Open WebUI background requests

Open WebUI sends background requests (title and tag generation) after a
chat. They reset the model's ttl and can load a model by themselves, so the
GPU may not go idle when you expect it to. The Compose file turns these
off with `ENABLE_TITLE_GENERATION`, `ENABLE_TAGS_GENERATION`,
`ENABLE_FOLLOW_UP_GENERATION`, `ENABLE_SEARCH_QUERY_GENERATION`,
`ENABLE_RETRIEVAL_QUERY_GENERATION` and `ENABLE_AUTOCOMPLETE_GENERATION`.
If you turn any of them back on in the settings, point the task model at
`qwen3-8b-q4_k_m`.

The variable names were checked in the Open WebUI source, but the effect
on the ttl has not been measured (and `crisol ui stop` was run once, but
its result was not reported in detail): confirm with `nvidia-smi` after a chat that no
`llama-server` process remains once the ttl has passed.
