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
generate the llama-swap config. The pull shows the licence of the model
card and asks to continue; `--yes` skips the question.

```bash
uv run crisol model add qwen3-1.7b-q4_k_m --repo unsloth/Qwen3-1.7B-GGUF --file Qwen3-1.7B-Q4_K_M.gguf --ctx-size 16384
uv run crisol model pull qwen3-1.7b-q4_k_m
uv run crisol model apply
sha256sum ~/models/Qwen3-1.7B-Q4_K_M.gguf   # compare with the hash above
```

### Light models on the CPU (not shipped as defaults)

The CPU backend runs llama-swap with no GPU. It is opt-in: the default stays
`backend: cuda` and the fake provider, and nothing switches to the CPU on its
own. To use it:

1. Set `backend: cpu` in the Crisol settings (or `CRISOL_BACKEND=cpu`).
2. In `deploy/runtime/.env` keep `LLAMA_SWAP_CPU_TAG` at a pinned tag (the
   example is `v280-cpu-b13119`; the floating `cpu` tag is flagged (WARN) by
   `crisol doctor`).
3. Register a light model (below), then `crisol model apply`, which writes
   `--n-gpu-layers 0` and an explicit `--threads` into the llama-swap config.
4. Start the server with
   `docker compose -f deploy/runtime/compose.cpu.yaml up -d`, instead of
   `compose.yaml` (both bind 127.0.0.1:8080).

Integrated graphics (Vulkan) is a later option and is not supported now.

Measured on the i7-8700 with `backend: cpu`, 6 threads, context 8192,
thinking off (2026-12-21; details in `docs/research/light-models.md`,
section 6). The CPU backend is an opt-in (ADR-0039); the default provider
stays the fake one.

| Model | Decode tok/s | Prompt tok/s | BFCL /20 | IFEval /30 | GSM8K /30 |
|---|---|---|---|---|---|
| Qwen3.5-0.8B Q4_K_M (the light model, 0.53 GB) | 41.3 | 287.4 | 9 | 15 | 17 |
| Qwen3.5-2B Q4_K_M (better quality, 1.28 GB) | 19.7 | 136.8 | 14 | 21 | 21 |
| Qwen3-1.7B Q8_0 (zero-download fallback) | 14.2 | 82.5 | 18 | 22 | 23 |

The 0.8B is for short, simple answers: it can invent details and often
answers in plain text instead of a tool call. Neither Qwen3.5 file is in
`config/models.yaml`; register one with `crisol model add` (the repository is
`unsloth/Qwen3.5-0.8B-GGUF`, file `Qwen3.5-0.8B-Q4_K_M.gguf`), for example:

```bash
uv run crisol model add qwen3.5-0.8b-q4_k_m --repo unsloth/Qwen3.5-0.8B-GGUF --file Qwen3.5-0.8B-Q4_K_M.gguf --ctx-size 8192
uv run crisol model pull qwen3.5-0.8b-q4_k_m --yes   # --yes: no licence question
uv run crisol model apply
```

The quality columns are quick samples (`crisol bench eval --quick
--no-think`: 20 BFCL, 30 IFEval and 30 GSM8K items, greedy), so their ranges
are wide (about 15 points either way for GSM8K) and they cannot rank close
models. On the CPU a GSM8K quick run took 598 s for the 2B (19.9 s per item)
and 463 s for the 1.7B (15.4 s per item). Anything you
download is under its own licence and your responsibility
(`docs/licenses.md`).

### Measured on the RTX 4060 (8 GB), 2026-12-14

`crisol bench` with thinking off (`think: false`), context 16384, one model
resident: `qwen3-1.7b-q8_0` 116.6 tok/s (short) and 111.0 tok/s (long
prompt), 3432 to 3436 MiB VRAM used; `qwen3-8b-q4_k_m` 49.6 and 47.4 tok/s,
6444 to 6452 MiB. The VRAM figure is the whole GPU, so it includes about
500 to 650 MiB used by the desktop; after the ttl or `crisol runtime unload --all` it
returned to 506 MiB. On that day `doctor` was 7 PASS with the 1.7B as the default (it had 7
checks then; it has 17 without `--deep`, see "How `doctor` relates").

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
  `ttl: 0`, never unloads (checked on 2026-12-22 against llama-swap v280:
the model stayed in `/running` after 45 s idle; `ttl: 20` unloaded after
about 25 s). A model id with a `/` works in `/v1/models`, in chat and in
`/upstream/<id>/health`. Not checked: a `ttl: 0` model unloaded by a swap.
- Batch jobs release the GPU themselves: `crisol bench` calls
  `ModelRuntime.unload_all()` when it finishes.

How to verify: run `crisol doctor --provider openai_compat` with the
settings `runtime: llamaswap` and `hardware: nvidia-smi` (the defaults are
fake, and the fake runtime and detector check nothing real), wait longer
than the ttl, then check `nvidia-smi`. No `llama-server` compute process
should be listed.

### A quick live check of the ttl

`make live-ttl MODEL=<path to a .gguf> [BACKEND=cpu]` checks the idle
unload in about a minute instead of the default 900 s. It is opt-in and
`make check` and CI never run it. `BACKEND` is `cuda` (the default, needs
the NVIDIA runtime) or `cpu`; the pinned image tag comes from
`deploy/runtime/.env` (or `.env.example`) and the image must already be
pulled.

The test writes a `models.yaml` with one model and `ttl: 5`, runs `crisol
model apply --yes`, starts its own llama-swap container on a free loopback
port, runs `crisol chat "hi" --no-think` and reads `crisol runtime status`.
It passes when the status shows the model with `unloads after 5 s idle`
and then, within 40 s, shows `no model is loaded`. Everything (HOME, the
settings and every `CRISOL_*` path) is under a temp folder and the
container is removed afterwards, so your stack on port 8080 is not touched.

What it proves: llama-swap unloads a model after its configured idle ttl
and `crisol runtime status` reports it. What it does not prove: the
shipped 900 s value (only that the mechanism works with 5 s), or that
background requests from a browser UI, such as Open WebUI tasks, leave the
model idle.

## The models file

`config/models.yaml` is the source of truth for the models Crisol knows. It
has an optional `shared` block and a `models` list. The order of the list is
the priority order: the first model with a role is that role's default.
`crisol model list` shows `default_model` (the model `crisol chat` uses)
first and marks it `(default)`; the other models keep the file order, and
`crisol model apply` writes `llama-swap.yaml` in the file order too.
Open WebUI does not follow that order: llama-swap v280 returns `/v1/models`
sorted alphabetically, so the picker is alphabetical. Crisol sets neither the
picker order nor a default model in Open WebUI; both are Open WebUI settings
(`MODEL_ORDER_LIST` and `DEFAULT_MODELS`, in the admin settings or at
`/api/v1/configs/models`). Checked on 2026-12-22 through the API of Open WebUI
v0.14.0; whether the new-chat page preselects the default model needs a
browser and is not verified.

Each entry of `models`:

| Key | Meaning |
|---|---|
| `alias` | What you type (`crisol chat --model qwen3-8b-q4_k_m`). |
| `id` | The name llama-swap serves the model under. |
| `roles` | What the model is for: `chat`, `code` or `critic`. |
| `context_length` | Optional, tokens; becomes `--ctx-size`. |
| `file` | Optional, the GGUF name under `models_dir`. |
| `source` | Optional `{repo, file, revision}` for `crisol model pull`, and optionally `sha256` (the digest a download must have) and `mirrors: {modelscope: {repo, revision}}`. See "A second provider" below. |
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

## Do not use `unlisted` in `llama-swap.yaml`

llama-swap v280 has a per-model setting `unlisted: true` (default false). An
unlisted model is left out of `GET /v1/models` but still answers requests, and
`GET /running` still lists it while it is loaded (checked in the v280 source,
`internal/server/api.go`, and its `docs/config.example.yaml`, 2026-12-21).
Crisol reads `available()` from `/v1/models` and `running()` from `/running`,
so a loaded unlisted model would be running but not available, which breaks
the rule that every running model is an available one. Nothing in this
repository sets it. Do not add it to `deploy/runtime/llama-swap.yaml`. `crisol doctor` warns
("No unlisted models") when a model sets it.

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
uv run crisol model pull qwen3-8b-q4_k_m      # checks the fit, shows the licence and asks (--yes skips), then downloads
uv run crisol model apply                      # writes llama-swap.yaml
uv run crisol chat "hello" --model qwen3-8b-q4_k_m
```

#### The licence notice in `pull`

After the fit check and before any byte is saved, `pull` prints the licence
tag of the model's card on Hugging Face (for example `licence: apache-2.0`)
and asks `Continue with the download? [y/N]`. Answer `y` to download; any
other answer, or the end of input, stops with exit code 1 and downloads
nothing. Pass `--yes` to skip the question (needed in a script or without a
terminal). `--dry-run` shows the licence and asks nothing. A model that does
not fit is refused before the licence is shown.

Apache-2.0 and MIT are the licences that were checked
([licenses.md](licenses.md)); they are printed alone. Any other licence, a
card without a licence tag, or a card that cannot be reached (`licence
unknown`) is printed with a warning that reading and following that licence is
your own responsibility. The tag is what the card claims; Crisol does not read
the licence text and this is not legal advice.

`add`, `set` and `remove` only edit `models.yaml`; they never touch
llama-swap, so editing the registry does not unload the running model. Only
`apply` writes the generated file.

| Command | What it does |
|---|---|
| `crisol model list` | Every model and preset (the `default_model` first, marked `(default)`), whether its file is on disk, and a line when `llama-swap.yaml` is out of date or missing. |
| `crisol model show <id>` | One model's parameters and its numbers from `bench.csv`. |
| `crisol model add <id> [options]` | Registers a base (`--repo`, `--file`, `--source-file`, `--revision`, `--alias`, `--role`) or a preset on a registered base. `--sha256` pins the source digest. `--ctx-size`, `--flag` and `--ttl` apply to both. |
| `crisol model pin <id> [--provider P] [--force]` | Asks the provider for the digest of the model's file, without downloading it, and writes it as `source.sha256`. Compare it with the model card once. If the source already has a different pin it refuses and shows both digests; `--force` replaces it. |
| `crisol model set <id> [options]` | Changes an existing base or preset; an unknown id is an error, so a typo creates nothing. |
| `crisol model pull <id> [--force] [--dry-run] [--vram 8GiB] [--yes] [--provider P]` | Checks that weights plus KV cache fit, shows the licence of the model card and asks to continue, then downloads. `--force` downloads anyway; `--dry-run` only checks and shows the licence; `--yes` skips the question. |
| `crisol model remove <base> --file\|--presets\|--all` | Deletes the GGUF, the presets, or both and the entry. `<base>:<preset>` removes that preset and takes no flag. `--file` and `--all` refuse while the model is loaded. |
| `crisol model apply [--yes\|-y]` | Generates the config, validates it with `llama-swap -validate` when the container runs, and writes it. |
| `crisol runtime status` | Loaded models, state, configured idle ttl and GPU memory when `nvidia-smi` can be read. |
| `crisol runtime unload <id>` / `--all` | Unloads one model or every model. With neither it prints a hint, unloads nothing and exits 1. There is no `restart` (ADR-0028). |
| `crisol runtime recover [--yes]` | Unloads every model, then recreates the `llama-swap` container. See Troubleshooting. |

Any change to the generated file unloads the running model and cuts
in-flight requests: llama-swap watches the file and reloads it within about
2 seconds. So `apply` asks before writing when a model is running (or when
it cannot ask llama-swap which one is); `--yes` skips the question.

The folder mount also makes `deploy/runtime/.env` and `compose.yaml` visible
inside the llama-swap container (read-only, host network), so keep secrets
out of that folder.

### Chat with `--model auto`

`crisol chat --model auto` picks the model for each turn from the
`routing:` block of `models.yaml` (see `crisol model route`). Before each
reply it asks the runtime which model is loaded, applies the rules and
prints one line, for example `route: qwen3-8b-q4_k_m (default)`, then sends
the turn to that model. The conversation history is shared by all the
models. `auto` works only when given with `--model`; `default_model: auto`
is an error. Without a `routing:` block the command exits with an error.
If the runtime cannot be asked, no model counts as loaded.

### Routing dry run

`crisol model route "<text>"` applies the `routing:` block of
`config/models.yaml` (ADR-0038) to one text and prints the model and the
reason. It sends no request and needs no GPU or server. It assumes no model
is loaded; `--loaded <alias>` pretends one is, to show the sticky choice.

```bash
uv run crisol model route "Explain this loop"
uv run crisol model route "Explain this loop" --loaded qwen3-8b-q4_k_m
uv run crisol model route --eval            # the 187 bundled questions
uv run crisol model route --eval --show     # and each question's model
```

`--eval` reads the three suites under `config/bench/` (IFEval, GSM8K, BFCL)
and prints, per suite and in total, how many questions go to each model.
Each question is routed alone, with the same loaded model (none unless
`--loaded` is given). Without a `routing:` block the command says so on
one line and exits 1.

#### The example rules and their split

`config/models.yaml` ends with a commented-out `routing:` block (ADR-0038),
so the shipped config has no routing and `crisol model route` exits 1 until
someone enables it. Its rules, in order (first match wins):

1. `code_fence: true` -> `qwen3-8b-q4_k_m`, `hard: true`. It is first so a
   request with code never falls to a sticky length rule and stays on the
   1.7B; hard makes it override the loaded model.
2. `prompt_chars_over: 300` -> `qwen3-8b-q4_k_m` (not hard).

The default is `qwen3-1.7b-q8_0` and `sticky` is true. `--eval` routes each
question alone, so sticky has no effect in it. The split of the 187 bundled
questions (measured 2026-12-21 with a temporary copy of the file and
`CRISOL_REGISTRY=yaml`, no GPU), shown as 1.7B/8B:

| Length threshold | IFEval (97) | GSM8K (50) | BFCL (40) | Total (187) |
|---|---|---|---|---|
| over 150 | 31/66 | 0/50 | 40/0 | 71/116 |
| over 300 (the example) | 80/17 | 10/40 | 40/0 | 130/57 |
| over 600 | 95/2 | 47/3 | 40/0 | 182/5 |

Reading it: with 300, 57 of 187 questions (30%) go to the 8B, mostly GSM8K,
which is the suite where the 8B is expected to help. A length rule cannot
single out IFEval: the table shows IFEval's questions spread across the
same lengths as GSM8K's, so a threshold low enough to catch most of IFEval
(150) also sends all of GSM8K, and one that spares GSM8K (600) sends almost
no IFEval. The word and tools signals below are for that case.

#### More signals: `prompt_contains` and `has_tools`

Two more conditions can go in a rule's `when` (ADR-0038, amendment of
2026-12-22). All conditions of one rule must hold; the first rule that
matches wins; `hard` and `sticky` work as before.

- `prompt_contains: [phrase, ...]` matches when the latest user message
  contains any listed phrase, ignoring case, as a plain substring (no word
  boundary, no pattern). The list must have at least one phrase and none
  blank; an empty list or a bare text instead of a list is an error when the
  file is read. The reason names the phrase found.
- `has_tools: true` matches a request that carries tools; `false` matches one
  that carries none. Chat sends no tools, so in `crisol chat` only `false`
  can match; `bench eval -m auto` and `model route --eval` use the tools of
  each question (the 40 BFCL ones).

```yaml
rules:
  - when: {prompt_contains: ["at least", "exactly"]}
    use: qwen3-8b-q4_k_m
  - when: {has_tools: true}
    use: qwen3-8b-q4_k_m
```

Try a rule without a GPU:

```bash
uv run crisol model route "Write exactly three lines"
uv run crisol model route "What is the weather?" --tools
uv run crisol model route --eval --show     # BFCL questions carry tools
```

Choose the phrases from your own prompts, not from the bundled eval items,
and check the rule on items that were not used to choose them. On BFCL the
1.7B and the 8B scored the same, so measure before assuming a tools rule
gains anything. An explicit hint such as `@big` is not supported; pass
`--model` to pick a model.

#### Pass mark

A rule set is default-worthy only if both hold on the quick sample
(the quick sample, a flag Phase 14 adds):

- its pass rate is not below the pass rate of always-1.7B, taking the
  printed margin into account; and
- it sends no more than half of the items to the 8B.

Otherwise the rules stay an example. The 300 rule above sends 30% in the
dry run, so it meets the second condition; the first needs the GPU.

Router eval (plan commit 269, 2026-12-21, quick sample, no-think, sticky
off, the 300-character rule and the hard code-fence rule above, one PC):
`auto` passed 68 of 80 items (85 percent), always-1.7B passed 65 of 80
(81 percent), always-8B passed 73 of 80 (91 percent). `auto` sent 28 of the
80 items to the 8B (35 percent: IFEval 4 of 30, GSM8K 24 of 30, BFCL 0 of
20). The run took 265 s (1.7B alone 128 s, 8B alone 340 s). Per suite
against always-1.7B, paired: IFEval 22 against 23 of 30 (range of the
difference -9.8 to +3.1), GSM8K 28 against 24 of 30 (+13.3 points, range
+1.2 to +25.5, sign test p 0.125), BFCL 18 against 18 of 20; none is
significant by the sign test, and the printed margins are +-15, +-10 and +-14
points.

Both conditions of the pass mark hold: 68 is not below 65, and 35 percent
is not above 50. The result is small: three more passes on 80 items, all of
them on GSM8K, where 24 of 30 items are over 300 characters and go to
the 8B. The length rule sends no BFCL item to the 8B and only 4 IFEval
items. The rules were not tuned: no change beats the sample's noise. `config/models.yaml` keeps the
example commented out; turning it on is the owner's choice.

One-time migration: Compose now mounts the `deploy/runtime` directory
(`./:/app/cfg:ro`) instead of the single file. If llama-swap was started
before this change, run `crisol ui start` once to recreate the container. It
works while Crisol's own Open WebUI is running (see `ui start` below).

Downloads and folders:

- `model_download: http` (default) uses plain HTTP. `model_download: hub`
  uses `huggingface_hub` and needs `pip install 'crisol-ai[hf]'`. There is
  no fallback from one to the other. Gated repositories need `HF_TOKEN` in
  the environment.
- `model_provider` (`huggingface`, the default, or `modelscope`) and
  `crisol model pull --provider` choose where the file comes from. See "A
  second provider" below.
- `CRISOL_CONFIG` names the settings file to read instead of
  `~/.config/crisol/config.yaml`. The file must exist. Other `CRISOL_<KEY>`
  variables override single keys.
- `models_dir` (or `CRISOL_MODELS_DIR`) is where Crisol writes and looks for
  GGUF files. Compose mounts `MODELS_DIR` from `deploy/runtime/.env`. Keep
  them equal; `crisol doctor` warns when they differ.
- Real use needs `registry: yaml` (the default `fake` ignores
  `models.yaml` for `list` and `show`; `add` and `set` still edit it) and
  `hardware: nvidia-smi` (with the default `fake`, `pull` needs `--vram`).

A second provider (ModelScope, ADR-0043):

- From a network where Hugging Face is slow or blocked, pull from ModelScope
  (modelscope.cn) with `crisol model pull <id> --provider modelscope`, or set
  `model_provider: modelscope` in `~/.config/crisol/config.yaml`. It uses
  plain HTTPS, needs no account and adds no dependency. The choice is always
  explicit: Crisol never switches provider by itself when one fails.
- ModelScope names its default branch `master`. A source whose revision is
  `main` is looked up at `master`; give another revision or a commit with
  `mirrors:` in `source`, because commit hashes differ between hosts:

  ```yaml
  source:
    repo: Qwen/Qwen3-8B-GGUF
    file: Qwen3-8B-Q4_K_M.gguf
    revision: main
    sha256: d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785
    mirrors:
      modelscope: {repo: Qwen/Qwen3-8B-GGUF, revision: master}
  ```

- `sha256` is optional. When it is set, every download is refused, before any
  byte is fetched and with the part file deleted, if the server declares a
  different digest, and the finished file is hashed against it. The digest
  that a mirror declares is not a proof by itself, so pin it once from a
  source you trust: `crisol model pin <id>`, then compare the digest with the
  model card.
- The licence of both cards is shown before the question: the mirror's and
  the original's from Hugging Face (shown as `unknown` when Hugging Face
  cannot be reached), with a warning when they differ. Gated and
  custom-licence models are not supported.
- Resume asks the CDN for a `Range`. If the CDN ignores it, the download
  restarts from zero and still finishes; the signed CDN URL is resolved
  again on every request.
- `hf_base_url: https://hf-mirror.com` points the `http` downloader at a
  Hugging Face compatible mirror (for example hf-mirror) without a new
  provider. It is not used by `model_download: hub`. The URL must be https
  (http is accepted only for `localhost`, `127.0.0.1` and `::1`, for a
  server on your own machine); anything else is a configuration error. The
  `HF_TOKEN` is sent only to `huggingface.co` and its subdomains, never to
  another `hf_base_url` host. A port that is not a number is a configuration
  error too. With `model_download: hub` the library reads the `HF_ENDPOINT`
  environment variable itself, once when it is imported, which `hf_base_url`
  does not cover. Crisol checks the endpoint the library actually uses: when
  it is not https on `huggingface.co` or a subdomain, no token is used.
- The `http`, `hub` (ranged read) and ModelScope downloads follow redirects by
  hand, only https, at most 10 hops: a hop to plain http is refused with an
  error, except when the first URL was itself on this machine (a remote URL
  that redirects to this machine is refused). The token is not sent to
  another origin than the first. `quickstart.sh` asks curl for https only too.
- A 416 for the part file's offset makes the `http` and ModelScope downloads
  delete the part file and start again from zero, once. The done progress line
  appears only after the digest is checked.
- A `sha256` in `config/models.yaml` must be quoted text (`sha256: "ab..."`);
  an unquoted digest of digits only is a YAML number and is refused with a
  message that says so.
- A pull from a provider other than Hugging Face prints a warning when the
  source has no `mirrors:` entry for it and no `sha256`: the mirror repo is
  then guessed from the repo name, so run `crisol model pin <id>` after you
  compare the digest with the model card.
- `./quickstart.sh --mirror` downloads the default model from ModelScope
  instead of Hugging Face (off by default); the pinned sha256 of the script
  still decides whether the file is kept.

Known limits:

- The ModelScope API is undocumented: the adapter uses the calls its website
  makes. If one changes, a pull fails with an error; it never takes an
  unverified file. Download speed depends on your network; one measurement of
  a 532,517,120-byte file (three runs each, min/median/max) gave 19.3/23.3/23.7
  MB/s from Hugging Face and 18.5/19.8/21.4 MB/s from ModelScope, and ModelScope
  resumed a cut part file correctly.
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

## Connect VS Code (Continue and Copilot Chat)

Both `connect` commands read `config/models.yaml`, so they need the yaml
registry: set `CRISOL_REGISTRY=yaml` (or `registry: yaml` in the settings
file). With the default fake registry they exit 1 and say so.

```bash
export CRISOL_REGISTRY=yaml
uv run crisol connect continue --presets        # print Continue settings
uv run crisol connect copilot -m qwen3-8b-q4_k_m
uv run crisol connect copilot --write           # merge into VS Code's file
```

The guide is [docs/editor.md](editor.md): printing the settings and the
options `--model` and `--presets` (section 2), `--write` with `--path`,
`--editor` and `--yes`, the default files per platform and the safety rules
(backup, check before the atomic swap, JSONC refused, races, symlinks,
profiles; section 3), the `doctor` editor checks and the UNVERIFIED items.
The `doctor` editor checks are in the table of "How `doctor` relates", below.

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

### The GPU stays held after unloading

If `doctor` warns "GPU held while no model runs" and `crisol runtime
unload --all` does not free it, run `crisol runtime recover`. It asks
first (`--yes` skips the question; with no terminal and no `--yes` it
refuses), unloads every model and recreates the `llama-swap` container with
`docker compose -f <compose.yaml> up -d --force-recreate llama-swap`. The
Compose file is the `compose.yaml` next to `llama_swap_config`. Anything the
container was doing is lost; Open WebUI is not touched. It exits 1 with a
short message if docker or the file is missing, or compose fails.

## How `doctor` relates

`crisol doctor` checks the policy above. This is the one table of its checks (what each looks at, what a bad result is, and the fix); the README, the editor guide and the plan link here. The seventeen checks that run without `--deep`, in the order they run (an orphaned-GPU check that finds no GPU says "skipped: no GPU detected"):

| Check | Looks at | Result | Fix |
|---|---|---|---|
| Server reachable | the server's model list | FAIL if it does not answer | `docker compose -f deploy/runtime/compose.yaml up -d` |
| Default model configured | the registry and the server | FAIL if the alias is unknown or not served | Set `default_model` to a registered alias; add it to `llama-swap.yaml` or start the server |
| Model files present | the registered models and `models_dir` | WARN for each model whose GGUF is not in the folder (a `file` in a subfolder is "not checked") | optional until the model is used: `crisol model pull <id>` to fetch it, or `crisol model remove <id> --all` if abandoned |
| Models folder matches the .env | `CRISOL_MODELS_DIR` and `MODELS_DIR` in the `.env` | WARN if they differ; "not checked" when it cannot tell | Set both to the same folder, then `crisol ui start` |
| TTL policy | the llama-swap YAML | WARN if a model has no ttl or `ttl: 0` | Set a `ttl` on the model ([ADR-0005](adr/0005-finite-ttl-one-resident-model.md)); set `llama_swap_config` if the file cannot be read |
| Multiple models running | running models | WARN if more than one | Remove llama-swap groups or matrix entries |
| Orphaned GPU process | `nvidia-smi` and running models | WARN if the GPU is held while no model runs, or "could not tell whether a process holds the GPU" when the compute query failed and nothing runs | `crisol runtime recover` (or `crisol runtime unload --all`, then recreate the container if it stays held) |
| Open WebUI reachable | `GET http://127.0.0.1:3001` (2 s) | WARN if it does not answer 2xx (the UI is optional) | `crisol ui start`; on the first start wait a minute or two |
| Image pinned | `LLAMA_SWAP_TAG` and `OPEN_WEBUI_TAG` in `deploy/runtime/.env` | WARN if a tag is missing, empty or floating (`latest`, `main`, `cuda`, ...) | Pin a versioned tag in `deploy/runtime/.env` ([ADR-0015](adr/0015-runtime-stack-in-pinned-docker-compose.md)); run from the checkout root |
| No # in cmd blocks | the `models.*.cmd` and `macros.*` text in the llama-swap config | WARN naming each model or macro with a line that starts with `#` (the config cannot be read is also a WARN) | Remove the `#` line in `config/models.yaml`, then `crisol model apply` |
| No unlisted models | the `models.*.unlisted` keys in the llama-swap config | WARN naming each model with `unlisted: true` (the config cannot be read is also a WARN) | Remove `unlisted: true` in `config/models.yaml`, then `crisol model apply` (see "Do not use `unlisted` in `llama-swap.yaml`") |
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
uv run crisol bench eval -m qwen3-1.7b-q8_0 --quick         # fixed sample, no-think
uv run crisol bench eval report                             # pass counts, ranges
uv run crisol bench eval compare <a> <b> --suite ifeval     # paired
uv run crisol bench eval runs                               # run ids, rows, models
uv run crisol bench eval remove-run <run_id>                # drop one run, asks first (--yes skips)
```

The settings of a real run are the ones of `bench` (provider, runtime,
registry, hardware). The results go to `~/.local/share/crisol/eval.csv`
(setting `eval_csv`, environment `CRISOL_EVAL_CSV`, or `--csv`); the file is
apart from `bench.csv`. `--limit N` runs the first N items of each suite.
`--quick` runs a fixed sample of each suite instead (30 IFEval, 30 GSM8K,
20 BFCL items, stratified, the same on every run; ADR-0040) with thinking off
unless `--think` is given, and never asks the long-run question. Its range is
wider and its scores are not comparable with thinking-on ones. Its answer
budget is 512 tokens (a longer reply is cut and marked `truncated`); full
runs keep 1024 (no-think) and 4096. It cannot be combined with `--limit`.
The IFEval strata are the first instruction id; the BFCL strata are the id
category (`simple_python`, `multiple`), because the function names are almost
all different; GSM8K has none.
Reuse of stored results (any run; a quick one never reuses a full one,
because the budget is in the hash): an item whose model, preset,
thinking switch, server build, id and item hash (prompt, tools, answer
budget and scoring inputs: instructions, expected answer, expected calls)
match a row already in the CSV is copied into the new run, not
requested, and `reused N of M` is printed for each entry. The build is read
by one one-token request first, so a result with an unknown build is never
reused, and a quick (512-token) result is not reused by a full run. Two
presets of one model never share results. Replacing the weights under the same
model id is not seen: add `--fresh` to ask for every item again. `auto`
entries are never reused. Rows written before the hash covered the scoring
inputs keep their old hashes and never match, so those items are asked again
once. `reused N of M` counts the items the run was meant to do.
`--against MODEL` names a reference model (alias, id, or `<base>:<preset>`)
whose stored rows are the score to beat. Only rows with the same item hash
(same prompts, tools, answer budget and scoring inputs), the same mode
(`quick` or `full`) and the same thinking switch count; a `quick-stopped` row
never does. The reference must also have run on the same server build as this
run: after the one-token build probe and before any item, a reference of
another build, a reference row with no build, or a server that reports no build
is refused with one line naming both builds, and the advice is to run the
reference again on this server (an unknown build is never matched, as in
reuse). A suite stops as soon as the run cannot reach that score ("worse
than the reference; stopped early at n=12 of 97") or already has it ("at
least as good on this sample; stopped early at n=12 of 97"); the items left
are not run, and the rows of that suite are saved with the mode
`quick-stopped`, a row of its own in `eval report` and `eval compare`, never
the quick score of that model. This is a count on the items run, not a test of
the whole suite. If no row of the reference matches, the command stops before
any request with one line: a reference run with the same items and budget is
needed; run the reference with `--quick`. Not with `-m auto`.
`--think/--no-think` is recorded in each row. The server's prompt cache is
off for every request.

While an entry runs, one line per finished item is printed, for example
`  ifeval 12/97 ifeval-136 passed` (`failed`, and `(truncated)` when the reply
was cut at the token limit); the counter is per suite. After each suite's
count a margin line says how much certainty the run gives, for example
`ifeval sample: n=30 of 97, 95 percent range +-17 points,
2 truncated` ("sample" only when the run has fewer items than the suite;
`ifeval stopped early at n=12 of 97, ...` for a suite `--against` ended;
the half-width is that of the Wilson range; `truncated` counts replies cut
at the token budget, which score as failures). A run with more than
60 items per model (no `--limit`, or a limit that leaves more) first prints
how many entries and items it will score, says it can take hours with
thinking on and what `--limit N` and `--no-think` do, and asks `Run it?`
(default No). Answering no ends the command with exit 0 and "nothing was
run"; no request is sent. `--yes` skips the question. When standard input is
not a terminal and `--yes` is absent, the command stops with exit 1 instead
of waiting.

**`-m auto`** (the model router, ADR-0038): the models file must have a
`routing:` block, else the command stops with one line. The rules choose the
model of each item from its prompt; the loaded model handed to the rules is
the one that answered the previous item (none for the first), so sticky mode
behaves as in a real chat. Each item line ends with `-> <model id>`. The
rows are recorded under the model `auto`, with the same columns as any other
run, and the id that answered is written at the start of `detail`, for
example `[qwen3-8b-q4_k_m] all 3 instructions followed` (after `truncated:`
when the reply was cut). So `bench eval compare auto qwen3-8b-q4_k_m --suite
gsm8k` works as for two models. `--presets` does not expand `auto`; `--suite`,
`--limit`, `--think/--no-think` and `--yes` apply as usual. The build is read
the first time each model is used and the GPU is released at the end. A real
`auto` run loads both models in turn, so it needs the GPU and the owner's
go-ahead.

**Measured: quick against full (plan commit 287, 2026-12-21).** One PC
(8 GB card, `--parallel 1`), one request at a time, no-think for both modes,
`llama-swap` config as shipped. Seconds are wall clock of one `bench eval`
entry, all three suites.

| Run | Model | Items | Seconds |
|---|---|---|---|
| quick | `qwen3-1.7b-q8_0` | 80 | 128 |
| quick | `qwen3-8b-q4_k_m` | 80 | 340 |
| quick, rerun, `reused 80 of 80` | `qwen3-1.7b-q8_0` | 80 | 1.9 |
| full | `qwen3-1.7b-q8_0` | 187 | 380 |
| full | `qwen3-8b-q4_k_m` | 187 | 967 |

A quick run takes about a third of the full time (1.7B: 128 of 380 s; 8B:
340 of 967 s), so 8B goes from 16 to under 6 minutes. A rerun that reuses
every item takes seconds, because it only reads the build and copies rows.
The 8B per-item cost is the reason: about 2.5 times the 1.7B.

| Suite | Model | Quick (n, range) | Full (n, range) |
|---|---|---|---|
| ifeval | 1.7B | 23/30, 77%, 59-88% | 61/97, 63%, 53-72% |
| ifeval | 8B | 24/30, 80%, 63-90% | 77/97, 79%, 70-86% |
| gsm8k | 1.7B | 24/30, 80%, 63-90% | 41/50, 82%, 69-90% |
| gsm8k | 8B | 29/30, 97%, 83-99% | 45/50, 90%, 79-96% |
| bfcl | 1.7B | 18/20, 90%, 70-97% | 37/40, 92%, 80-97% |
| bfcl | 8B | 20/20, 100%, 84-100% | 40/40, 100%, 91-100% |

Agreement: the full score of every one of the six model and suite cells lies
inside the quick 95 percent range, and the order of the two models (8B at
least as good as 1.7B) is the same in all three suites. What quick cannot do
is separate close models: on IFEval it shows 80 against 77 percent (a gap of
3 points, inside the noise), where the full run shows 79 against 63 percent
(paired, +16.5 points, 95 percent range +7.2 to +25.8, sign test p 0.002,
distinguishable). The quick IFEval sample is kinder to the 1.7B than the
whole suite (77 against 63 percent). GSM8K and BFCL are not distinguishable
in either mode (full: p 0.289 and 0.250). So a quick run is a screen that
rules out clearly worse models and spots large gaps; read a close result
with the printed range, or run the full suite. The sizes 30, 30 and 20
(ADR-0040) hold for that use.

The cost of `--quick`, in short: a wider range than the full suite, no
thinking unless `--think` is given (so do not read a quick score against a
thinking-on table), a 512-token answer budget, and no power to rank two
close models.

Columns of `eval.csv`: `at`, `model`, `preset`, `think`, `suite`, `item_id`,
`passed`, `detail`, `completion_tokens`, `server_build`, `run_id`,
`item_hash` and `mode`. The `run_id` is the same for every row of one
`bench eval` entry (one model or preset), so two runs of the same id can be
told apart. `item_hash` is a short hash of the item's prompt, its tools,
the answer budget and the scoring inputs. `mode` is `quick` (the fixed sample),
`full`, or `quick-stopped` (a quick run stopped early by `--against`);
a quick row is still a valid row of the full run. An older file without the
two columns is migrated when it is next appended to, and its rows read with
both empty. `eval report` shows the mode and keeps a quick and a full run of
the same model as two rows; `eval compare` names the mode of each side and
notes when one is quick and the other full. A reply cut at the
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

Full run, thinking on (all 187 items, 2026-12-21, one run each, 4096-token
limit per answer):

| Model | Think | IFEval | GSM8K | BFCL |
|---|---|---|---|---|
| `qwen3-1.7b-q8_0` | on | 66/97 (68%, 58-76%) | 44/50 (88%, 76-94%) | 38/40 (95%, 83-99%) |
| `qwen3-1.7b-q8_0:agent` | on | 66/97 (68%, 58-76%) | 44/50 (88%, 76-94%) | 38/40 (95%, 83-99%) |

Both runs gave the same pass count and the same completion tokens (120,891,
58,464 and 10,037 per suite). The `agent` preset only changes the context size
(40960 against 16384) and these items fit in both, so the larger context costs
no quality here. This says nothing about long-context tool use. Each run took
about 28 minutes.

The 8B (`qwen3-8b-q4_k_m`, thinking on, 2026-12-21, one run each) was run
suite by suite on the owner's PC, each suite under a time cap:

| Model | Think | IFEval | GSM8K | BFCL |
|---|---|---|---|---|
| `qwen3-8b-q4_k_m` | on | 84/97 (87%, 78-92%) | 47/50 (94%, 84-98%) | 38/40 (95%, 83-99%) |

BFCL took about 5 minutes, GSM8K about 25 and IFEval about 38. On IFEval the
8B is 18 items ahead of the 1.7B (87% against 68%), and the two 95% ranges
(78-92% and 58-76%) do not overlap, so this difference is real and not noise.
On GSM8K the 8B has 3 more items (inside the noise of 50 items) and on BFCL
the score is the same. The 8B is the better choice when following detailed
instructions matters; for the other two suites the 1.7B is as good here.

Without `--limit` and without `--no-think` the scores can go in the full table.
A `--limit 20` or `--no-think` run is a first look only.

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

The experiment file has an optional `baseline` section,
`baseline: {flags: ["-b 512"], context_length: 4096}`. Both keys are
optional; the flag lines are appended after the base flags of the model.
Without the section the baseline is the model's current setting. Unknown
keys and bad values are refused with the place named.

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

Against the real stack, point `tune run` at the `llama-swap.yaml` that the
stack mounts: `CRISOL_LLAMA_SWAP_CONFIG=<that path> crisol tune run FILE`. From
another checkout it edits a copy the server never reads, and the run stops with
"server did not pick up the settings".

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

Known limits: `tune run` and `tune noise` do not call the fit check first.
`tune run` prints the measured responses and then estimate lines (main
effects and an effect bar); `tune noise` prints only the measured responses
and its own mean, sd, cv and smallest visible effect. A run that fails because the
server was unreachable or answered 502, 503 or 504 is tried once more after
5 s; only the last attempt is recorded, and a success after a retry says
"retried once after: <reason>" in the `error` column of `runs.csv`. Other
failures (a refused request, a setting the server never picks up, a dirty
start) are not retried. A run that fails twice is recorded as failed and the
block goes on; run the block again to resume.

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
   To watch a plain `make mutate` run, open a second terminal in the same
   folder: `make mutate-status FILES=<same files>` prints the state once and
   `make mutate-watch FILES=<same files>` (FILES is required) prints it again
   every 10 seconds until the run ends (Ctrl-C stops it). They only read the `mutants/` folder
   (`scripts/mutate_status.py`, standard library only), so the run is not
   changed and `make mutate` itself still prints nothing while it runs. Give
   the same `FILES` for an exact total; `mutate-status` without it counts
   only modules with at least one result, so the total can be too low early
   in the run. The time left needs five mutants done and is
   counted from the modification time of `mutants/mutmut-stats.json`, which
   mutmut writes when it has collected test statistics. mutmut reuses that
   file, so on a resumed or repeated run (results older than the file) the
   script prints "elapsed unknown, left unknown, resumed run" instead of an
   estimate:
   ```text
   mutants 1234/5000 (25%), running
   killed 1100, survived 120, timed out 2, suspicious 0, other 12
   module src/crisol/application/runtime_control.py
   elapsed 12m05s, left about 36m15s
   ```
   A test run whose pytest exit code is not 0 marks the suite row and every
   test row `partial` (note `exit code N`); that is why the first baseline's
   `tooling.*` rows are `partial`.
   To see where the time of a run went, `make mutate-times [FILES=a.py,b.py]`
   (`scripts/mutate_times.py`, standard library only) reads the same
   `mutants/` folder after or during a run. It prints per module the mutants,
   total seconds, mean seconds per mutant and the slowest mutant; for the run
   the mutant seconds, the stats phase (`stats_time` in
   `mutants/mutmut-stats.json`, "unknown" when the file lacks it), the tests
   that cover each mutated function (min, median, max), the share of time in
   killed, survived and timed-out mutants, and the five slowest mutants.
   The seconds are summed over mutants that mutmut runs in parallel, so they
   are larger than the wall time of the run. It writes nothing unless you pass
   `ARGS="--csv <path>"`, which appends one row per module (date, module,
   mutants, seconds) to that file so runs can be compared. Example:
   ```text
   src/crisol/application/model_remove.py: 263 mutants, 72.4s, 0.275s per mutant, slowest crisol.application.model_remove.x_plan_preset__mutmut_12 2.07s
   src/crisol/infrastructure/fakes/ui.py: 25 mutants, 8.9s, 0.358s per mutant, slowest crisol.infrastructure.fakes.ui.xǁRecordingRunnerǁ__call____mutmut_4 0.65s

   mutant seconds 81.3s, stats phase 32.2s
   tests per mutated function: min 2, median 42, max 90
   time by result: killed 73.1s (90%), survived 8.0s (10%), timed out 0.0s (0%)

   slowest mutants (top 5)
   1. 2.07s crisol.application.model_remove.x_plan_preset__mutmut_12
   2. 2.06s crisol.application.model_remove.x_plan_preset__mutmut_13
   3. 0.67s crisol.application.model_remove.x_unknown_model__mutmut_1
   4. 0.65s crisol.infrastructure.fakes.ui.xǁRecordingRunnerǁ__call____mutmut_4
   5. 0.65s crisol.infrastructure.fakes.ui.xǁRecordingRunnerǁ__call____mutmut_3
   ```

`make mutate` is faster since 1.0.3 (the numbers are in
`docs/research/mutation-timing.md`): the stats run, which runs the whole
suite once, uses 6 pytest-xdist workers (`pytest_add_cli_args_stats_run`
in `pyproject.toml`; pytest-xdist is installed only in the throwaway
mutmut environment), and `scripts/mutate_run.py` limits mutant generation
to the `FILES` you give, so the other files of `src/` are not mutated. The
benchmark of two modules went from about 60 s to about 28 s with the same
survivors. Two consequences. `stats_time` in `mutants/mutmut-stats.json`
is the CPU time of mutmut's main process, so with xdist the "stats phase"
that `make mutate-times` prints is much smaller than the wall time of the
phase. And a second run with other `FILES` in the same `mutants/` folder
keeps the old results listed but replaces the mutated code of the old
files by the original: delete `mutants/` between sets of files. A repeated
run with the same `FILES` and nothing changed reuses mutmut's results and
takes about 16 s.

`make mutate-progress` runs `make mutate` once per module, so since
1.0.3 `mutants/` holds the mutated code of the last module only. The
script ends with a note saying so (with more than one module); to show a
survivor of an earlier module run `make mutate FILES=<module>` again.

#### Other programs using the GPU during a sitting

A GPU probe refuses to run when other programs hold more than 1000 MiB of GPU
memory (after unloading every model and waiting up to 10 s for it to drop).
The first reading within that limit in a sitting (one `crisol perf` run) is
also kept as the sitting baseline. Every later GPU probe of the sitting
refuses when other programs hold more than the lower of 1000 MiB and the
baseline plus 300 MiB (the tuning default `abort_if_foreign_gpu_mb_over`), so
a program that starts after the sitting does stops it, and the rule can only
get stricter than the plain limit. The refusal says how much memory other
programs hold now, the reading at the start of the sitting and the limit.
`tune` keeps its own check and is unchanged.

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
- `report`, `compare` and `profile` stop and list the candidates when a short
  sha fits more than one commit; give a longer sha.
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
