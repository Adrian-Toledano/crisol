# ADR-0006: OS-native autostart

- Status: Accepted
- Date: 2026-12-13

## Context

Crisol's runtime and, later, its HTTP wrapper should come back after a
reboot without the user starting them. Writing a custom daemon to supervise
them would be one more thing to maintain.

## Decision

The inference runtime runs in Docker (enabled in systemd) with
`restart: unless-stopped`. The `server` (deferred, ADR-0022) runs as a systemd
user unit, `deploy/linux/crisol-server.service`, enabled with
`systemctl --user enable --now crisol-server` and
`loginctl enable-linger $USER`. There is no custom daemon.

## Consequences

- Only the Docker part exists today (`deploy/runtime/compose.yaml` has
  `restart: unless-stopped`). The systemd unit arrives with
  `server` (deferred, ADR-0022).
- The deploy artifacts are Linux-only. Windows and macOS are in the backlog.
- The `server` unit uses no GPU: it only calls llama-swap.
