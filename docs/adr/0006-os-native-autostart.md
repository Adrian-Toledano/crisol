# ADR-0006: OS-native autostart

- Status: Accepted
- Date: 2026-12-13

## Context

Crisol's runtime and, later, its HTTP wrapper should come back after a
reboot without the user starting them. Writing a custom daemon to supervise
them would be one more thing to maintain.

## Decision

The inference runtime runs in Docker (enabled in systemd) with
`restart: unless-stopped`. The `serve` wrapper (Phase 3) runs as a systemd
user unit, `deploy/linux/crisol-serve.service`, enabled with
`systemctl --user enable --now crisol-serve` and
`loginctl enable-linger $USER`. There is no custom daemon.

## Consequences

- Only the Docker part exists today (`deploy/runtime/compose.yaml` has
  `restart: unless-stopped`). The systemd unit arrives in Phase 3 with
  `serve`.
- The deploy artifacts are Linux-only. Windows and macOS are in the backlog.
- The `serve` unit uses no GPU: it only calls llama-swap.
