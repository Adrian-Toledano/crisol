# ADR-0024: Generate the llama-swap config from `config/models.yaml`

- Status: Accepted
- Date: 2026-12-17

## Context

Today two files describe the same models: `config/models.yaml` (aliases,
roles, context length) and `deploy/runtime/llama-swap.yaml` (launch flags).
Their ids must match by hand, and every model change edits both. Phase 4
adds `crisol model add|set|remove`, which would have to edit YAML that a
person also edits.

Facts from the research (`docs/research/phase-4-model-management.md`):

- llama-swap polls the config path every 2 s and reloads when mtime or size
  changes (A1, A2). Every reload unloads the running model and does not drain
  in-flight requests (A4). An invalid new file only logs a warning and the old
  config stays (A5).
- The compose file mounts the single file `llama-swap.yaml`. A write by
  rename gives the host path a new inode, and the container keeps the old
  one, so the reload never fires (A3). Inferred from Docker behavior, not
  yet tested here.
- `llama-swap -config X -validate` checks syntax and some semantics, but not
  unknown keys, GGUF paths or flags (B4, A5).
- The schema has many keys Crisol does not model (B).

Alternatives considered:

- Keep two hand-edited files. Rejected: ids drift, and the CLI cannot edit a
  file a person owns.
- Edit the existing file in place with `ruamel.yaml` (keeps comments).
  Rejected: a new dependency, and a round-trip editor is fragile with block
  scalars.
- A generated file in a `-config-dir` merged next to a hand-written one.
  Rejected: two sources again, and a model id defined twice is a hard error.
- Write in place (same inode) instead of changing the mount. Rejected as the
  main fix: it works, but it is not atomic, so a reader can see a half file.

## Decision

`config/models.yaml` is the single source of truth. Crisol generates
`deploy/runtime/llama-swap.yaml` from it; the generated file is not edited by
hand. `models.yaml` keeps what the generator cannot derive: the GGUF file, the
raw extra llama-server flags of each model, and the shared settings (the
`base` macro, `healthCheckTimeout`, default `ttl`). The generator is a pure
function from the registry to YAML text; it uses PyYAML (already a
dependency), emits no comments inside `cmd`, always writes an explicit
`--ctx-size`, and never writes `groups`. No `ruamel.yaml`.

The write is atomic (temporary file, then `os.replace`) and happens only when
the content changed, so an unchanged config never reloads and unloads a
running model. Before replacing the live file, Crisol validates the
candidate with `llama-swap -config <candidate> -validate`, run through
`docker exec` into the running container when it is available. The
candidate is sent on stdin (`-config /dev/stdin`), because the container
mounts the single file `llama-swap.yaml`, so a temp file beside it on the
host is not visible inside. When it is not available (no docker, no running
container, or the probe times out), Crisol says so and writes without that
check by default (`allow_unvalidated`, pending the user's decision). A
timeout of the validate command itself is an error, not a pass. Crisol also
checks unknown keys itself, because `-validate` ignores them.

Because rename-style writes break the single-file mount, compose mounts the
config's parent directory (for example `./config:/app/cfg:ro`) and passes
`--config /app/cfg/llama-swap.yaml` (a repeated flag takes the last value, so
this overrides the image ENTRYPOINT). Done in commit 71 as a
one-time container recreate (`crisol ui start`). The mounted directory is
`deploy/runtime` (`./:/app/cfg:ro`), not a dedicated one: moving the file
would change the `llama_swap_config` default. The container also sees
`compose.yaml` and `.env` read-only (the whole folder is visible to
llama-swap, which uses host networking); they hold only image tags and a
path. Keep secrets out of `deploy/runtime`.
A slow test with a throwaway container confirmed the trap (single-file
mount: no reload) and the fix (directory mount: reload within 2 s).

## Consequences

- One file to edit; ids cannot drift. `crisol model add|set|remove` only
  edit `models.yaml`; `crisol model apply` generates the config from it (see
  "Update 2026-12-18").
- Hand edits to `llama-swap.yaml` are overwritten. The header of the
  generated file says so.
- A change to the config unloads the running model and cuts in-flight
  requests. The image ENTRYPOINT enables `-watch-config` (compose `command:`
  only replaces CMD), so a rewritten config reloads within about 2 s and
  unloads the running model. A single-file bind mount would hide our atomic
  rename (the "rename trap": the host path gets a new inode the container
  never sees), so commit 71 mounts the config's parent directory and the
  config reloads by itself; `model apply` says so and prints a one-time
  migration note instead of a recreate hint.
- The mount change needs one container recreate (`crisol ui start`, once). A
  slow test with a throwaway container confirmed that the reload fires after
  a rename.
- Without a running container, validation is skipped with a visible notice;
  the old config stays active if the new one is invalid, but only a log line
  shows it.
- The `code-moe` placeholder entry was later removed from the registry and
  kept as `docs/examples/models-moe.yaml`, so `doctor` no longer warns about
  a file that cannot exist.

## Update 2026-12-18: editing is split from applying

Status of this part: Accepted. It supersedes the earlier decision that
`model add` and `model set` regenerate the config and that there is no
separate regenerate command (also stated in ADR-0027 and plan commit 67).

Why: any write to `llama-swap.yaml` makes llama-swap reload and unload the
running model (watcher, about 2 s). Registering a model or changing a flag
in the registry should not cut a running chat or disturb the GPU, and the
user may want to edit `models.yaml` several times and load the result once.

New rule:

- `crisol model add|set|remove` edit `models.yaml` only (the new text is
  still parsed through the registry, so an invalid file is never written).
  They never generate, validate or write `llama-swap.yaml`.
- `crisol model apply` generates the config from `models.yaml`, validates
  it as before (`write_validated`, `-validate` through `docker exec`,
  `allow_unvalidated`) and writes it atomically only when it changed. When
  it would change the file and a model is running, it asks first
  ("this unloads <model>; continue? [y/N]"); `--yes` skips the question and
  declining exits 1 and writes nothing. When llama-swap cannot be asked
  which model is loaded it says so and asks the same way. Since commit 71 it
  says the config reloads within about 2 seconds, plus a one-time note to
  run `crisol ui start` if the container predates the directory mount.
- `crisol model list` says when the generated config is out of date, by
  comparing the text the generator would write now with the file on disk.
- `remove --file` and `--all` keep the loaded check (they delete a GGUF a
  running server may be reading, and need llama-swap reachable); presets
  and preset removal no longer need it, because nothing is reloaded.

Consequence: `models.yaml` and `llama-swap.yaml` can differ until the user
runs `apply`; `model list` makes that visible. A failure of `apply` leaves
`models.yaml` untouched, since `apply` never writes it.
