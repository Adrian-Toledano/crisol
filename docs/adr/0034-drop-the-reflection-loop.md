# ADR-0034: Drop the reflection loop (Phase 2)

- Status: Accepted
- Date: 2026-12-19

## Context

ADR-0022 deferred the reflection loop (plan Phase 2, commits 28-40) and the
wrapper server (commits 42-46) until a measurement showed value. The loop
generates, critiques, refines and verifies an answer.

- Self-critique without feedback from a verifier may not help a small local
  model, and Qwen3 already reasons before it answers (ADR-0021).
- Open WebUI and the editors work with llama-swap directly, so nothing in
  use needs the loop.
- The user decided on 2026-12-19 that the loop offers no benefit for this
  project.

## Decision

Drop Phase 2. It is not planned and nothing reopens it by default. Its text
stays in `docs/plan.md` as history, marked "DROPPED (2026-12-19), not
planned; kept as history". Commit numbers 28-40 and 42-46 stay as they are.

This supersedes only the reflection-loop part of ADR-0022. The client-server
part stays deferred: `crisol server` and remote access are Phase 8, which is
relevant but low priority.

## Consequences

- Plan, architecture, backlog, README and CLAUDE.md no longer say Phase 2 is
  deferred; they say it is dropped.
- Nothing is deleted. Candidates for the Phase 9 review (a list, not a
  decision): the `fastapi` and `uvicorn` dependencies, which the deferred
  server would use, and the plan items marked "[P2, deferred]" (prompt
  templates, `LoopStage`, `CodeSandbox`, `RunStore`).
- Ports for the loop (`LoopStage`, `CodeSandbox`, `RunStore`) are still not
  defined, so there is no code to remove.
