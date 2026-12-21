# Walkthrough: the OpenAI-compatible provider (Phase 1, checkpoint 1)

Plan commits 14-17, plus the bootstrap wiring. After this, `crisol` can talk to
any server that speaks the OpenAI chat API (llama-swap in particular), but
nothing calls it yet: the `chat` command comes at the next checkpoints.

## The big picture

```mermaid
flowchart LR
    caller["caller (later: ChatSession)"] -->|ChatRequest| provider
    subgraph oc ["infrastructure/openai_compat"]
        provider["provider.py<br/>OpenAICompatProvider"]
        wire["_wire.py<br/>request body, reply mapping"]
        sse["_sse.py<br/>bytes to SSE payloads"]
        stream["_stream.py<br/>payloads to ChatChunks"]
        errors["_errors.py<br/>HTTP error to domain error"]
    end
    provider --> wire
    provider --> sse --> stream
    provider --> errors
    provider -->|HTTP| server["llama-swap"]
```

Everything under `openai_compat/` may import `domain` and `httpx`, never
`application`, `entrypoints` or `bootstrap` (checked by `lint-imports`).

## Reading order

1. [domain/ports.py](../../src/crisol/domain/ports.py): the `LLMProvider` port.
   This is the promise; the rest is one way of keeping it.
2. [_wire.py](../../src/crisol/infrastructure/openai_compat/_wire.py): pure
   functions. Start at `build_request_body`, then `parse_chat_response`.
3. [_sse.py](../../src/crisol/infrastructure/openai_compat/_sse.py): how a
   byte stream becomes events, and why a read can end anywhere.
4. [_stream.py](../../src/crisol/infrastructure/openai_compat/_stream.py):
   how events become `ChatChunk`s with exactly one final chunk.
5. [_errors.py](../../src/crisol/infrastructure/openai_compat/_errors.py):
   how an HTTP error reply becomes a domain error.
6. [provider.py](../../src/crisol/infrastructure/openai_compat/provider.py):
   how the pieces are joined; note `chat` and `stream_chat` side by side.
7. [bootstrap/ports.py](../../src/crisol/bootstrap/ports.py) (a package since 0.9.0, ADR-0037): the only place the provider
   is built.
8. [deploy/runtime/](../../deploy/runtime/): the server it will talk to.

Then read the tests in the same order; they are the specification:
`tests/unit/infrastructure/openai_compat/` and `tests/contracts/`.

## Decisions worth understanding

- **Pure wire functions.** JSON in, domain objects out, no network. That is
  why `test_wire.py` needs no mocks at all.
- **SSE parsing is a state machine over bytes**, not lines. A network read can
  end inside a line, inside a UTF-8 character, or between the `\r` and `\n`
  of a line ending. The tests cut a stream at every byte position.
- **The final chunk is assembled.** OpenAI-style servers send the finish
  event, then a usage-only event, then `[DONE]`. llama-server also sends
  `timings`. The domain wants one final chunk, so `_stream.py` collects them.
- **Errors are translated at the edge.** Callers see `ModelNotFound`,
  `ProviderUnavailable`, `InvalidRequest` or `ProviderError`; never an httpx
  exception, an `HTTPStatusError` or a server's own wording.
- **Zero is not "unset".** `temperature=0.0` and `seed=0` must be sent.
- **Contract tests run the provider against a stub server** with the same
  suite as the fake provider, which is how we know they are interchangeable.
- **Two things only a real server can confirm:** the exact `timings` field
  names, and the wording llama-swap uses for an unknown model. Both are
  guesses until the `slow` integration test (plan commit 18) runs.

## Things to find in the code

- Where does a streamed error body get read, and what goes wrong without it?
- Why does the default HTTP client ignore proxy environment variables?
- What happens if the connection drops after the first chunk was delivered?
- Which test would fail if `_take_complete_lines` forgot to drop the `\n`
  after a `\r`?
