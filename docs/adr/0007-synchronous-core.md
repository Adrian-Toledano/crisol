# ADR-0007: Synchronous core

- Status: Accepted
- Date: 2026-12-13

## Context

Crisol is a single-user local tool, so concurrency gains nothing, while
async code makes tests harder to write and read.

## Decision

Sync everywhere: sync `httpx`, `Iterator` for streaming, and FastAPI (later)
serves sync generators through its threadpool. Async is allowed only inside
adapters that need it. The MCP Python SDK is async, so it would be wrapped
inside an adapter only (Phase 5b was moved out of Crisol, ADR-0031).

## Consequences

- Tests stay simple and ports are plain synchronous protocols.
- An async-only dependency must be confined to one adapter and must not leak
  into `domain` or `application`.
