# ADR-0004: Integrate Open WebUI

- Status: Accepted
- Date: 2026-12-13

## Context

Crisol needs a chat UI. Building one is the "custom UI creep" risk of the
plan (section 9): it starts as "Open WebUI does not show loop iterations
nicely" and ends as a React app. Open WebUI connected to llama-swap already
lists and switches the configured models. LocalDeploy (a young project whose
scope overlaps Crisol's own model-management and hardware-tuning phases) was
considered as the UI and not adopted.

## Decision

No custom UI. All UX goes through OpenAI-compatible endpoints, and Open WebUI
is the chat UI. Loop internals will render as markdown `<details>` in the
streamed response. CI fails if `*.html`, `*.js`, `*.ts(x)` or `*.css` appear
under `src/`.

## Consequences

- Any UI wish is first checked against Open WebUI Functions/Pipelines or a
  markdown rendering trick; the answer is recorded in the backlog.
- Open WebUI sends background requests (title and tag generation) that can
  load a model or reset its ttl. See `docs/runtime.md`.
- Open WebUI is not a Python dependency; it runs in the pinned Docker
  Compose stack.
