# Backlog

Ideas that were deferred, each with one line saying why. Nothing here is
scheduled. Move an item into a phase in `docs/plan.md` when it is picked up.

- **Shell completion for the CLI.** Wanted, but not in Phase 0. It was turned
  off (`add_completion=False`) to keep the CLI minimal. To pick it up: enable
  it in `src/crisol/entrypoints/cli/main.py` and test `--install-completion`.
- **Windows/macOS deploy artifacts.** The single target machine is Linux.
- **llama-server router mode instead of llama-swap.** Revisit when idle
  processes fully release the GPU.
- **Automatic flag sweeps / auto-tune.** Needs `bench` data first (capability 8).
- **LocalDeploy as a reference.** Hardware-aware model recommendation UX, for
  Phase 4.
- **AMD/Intel GPU detection.** No such hardware yet.
- **Pixel-level desktop automation.** DOM automation covers the job-form use
  case first.
- **`doctor` check for `#` in compose `cmd` blocks.** A comment inside a YAML
  block scalar leaks into the `llama-server` launch arguments.
- **Choose a license.** Deferred by the owner; there is no LICENSE file yet.
