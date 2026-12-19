# ADR-0028: `crisol runtime` commands, no `restart`

- Status: Accepted
- Date: 2026-12-17

## Context

The doctor hint for an orphaned GPU process names `crisol runtime
unload-all`, a command that does not exist. `ModelRuntime` (v0.2.0) already
has `running()`, `unload(id)` and `unload_all()` (ADR-0019). Phase 4 adds the
CLI over them.

Research A4: llama-swap reloads its config on any mtime or size change
(`-watch-config` is on through the image entrypoint), and every reload stops the
running model without draining in-flight requests. So a "restart" is not
needed to apply a config change, and one more way to drop a model is a way to
cut a user's reply.

Alternatives considered:

- `crisol runtime restart`. Rejected: llama-swap reloads by itself (once
  the mount of commit 71 lets it see the write), and restarting the container would unload the model and cut requests for no
  gain.
- `unload` with no argument unloading everything. Rejected: an easy
  accident; an explicit `--all` is clearer.
- Calling the llama-swap pause or SIGHUP endpoints from the CLI. Rejected:
  out of scope, and engine-specific.

## Decision

Add `crisol runtime status` and `crisol runtime unload`:

- `status` shows the loaded model, its configured idle ttl and the GPU memory when
  `nvidia-smi` can be read.
- `unload <model>` unloads that model.
- `unload` with no argument is an error that prints a hint and does nothing.
- `unload --all` unloads everything.
- There is no `runtime restart`.

The doctor hint is changed to `crisol runtime unload --all`. The compose
mount change that makes config reloads reliable is recorded in ADR-0024.

## Consequences

- The doctor hint becomes true.
- An unknown model id raises as ADR-0019 says; the CLI shows the error.
- To apply a config change the user edits `models.yaml` (`model add|set|
  remove`) and then runs `crisol model apply` (ADR-0024, update 2026-12-18).
  The watcher is on through the image ENTRYPOINT, but while the single file
  is bind-mounted the rename-based write is not seen (ADR-0024), so until
  commit 71 `apply` printed a recreate hint. Since commit 71 the config
  reloads by itself, `apply` says so (with a one-time migration note), and `apply` still asks before a
  write that unloads a running model.
- The doctor hint `RESTART_HINT` (`docker compose ... restart`) predated
  this and was replaced in commit 70.
- A user who wants a clean slate uses `unload --all`; a stuck container is
  restarted with `docker compose`, outside Crisol.
