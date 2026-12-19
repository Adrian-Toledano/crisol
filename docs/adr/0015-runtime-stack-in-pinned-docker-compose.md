# ADR-0015: Runtime stack in pinned Docker Compose

- Status: Accepted
- Date: 2026-12-13

## Context

Crisol needs an inference server and a chat UI. Both are large projects
with their own release cycles, and neither is something Crisol should
import. Installing them as Python dependencies would pull in heavy
packages (see the rule against torch and transformers) and tie Crisol's
lockfile to their release pace. Floating image tags (`latest`, `main`,
`cuda`) would change what runs without any commit.

Alternatives considered: running llama-server and Open WebUI by hand or
with systemd units (more setup per machine, harder to pin), and adding
Open WebUI as a Python package (a large dependency tree, rejected).

## Decision

The runtime stack is one Docker Compose file, `deploy/runtime/compose.yaml`:
llama-swap (which bundles llama-server) and Open WebUI. Both images use
versioned tags read from `deploy/runtime/.env` (`LLAMA_SWAP_TAG`,
`OPEN_WEBUI_TAG`), with the values in `.env.example`. Neither is a Python
dependency. Both services use host networking and listen on loopback only
(llama-swap on 127.0.0.1:8080, Open WebUI on 127.0.0.1:3000). Open WebUI
was added in Phase 3 and is connected to llama-swap only.

## Consequences

Upgrades are a deliberate edit of a tag in `.env`, and a test checks that
the tags are pinned and not floating. The user needs Docker, the Compose
plugin and, for llama-swap, the nvidia-container-toolkit. Host networking
is required because llama-swap listens on loopback, so the two services
share the host's ports and port 3000 must be free. Open WebUI may still
download its embedding models from Hugging Face on first use. The pinned
Open WebUI tag was run live once on 2026-12-13 (login, `chat-dense` in the
picker, a reply from the model, started with `crisol ui start`). Not verified:
`crisol ui stop` in detail, and the effect of the background-task switches
on the ttl.

Note (2026-12-14): Open WebUI now uses port 3001 instead of 3000, so the
port named above is historical.
