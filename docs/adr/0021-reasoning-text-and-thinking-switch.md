# ADR-0021: Reasoning text and the thinking switch

- Status: Accepted
- Date: 2026-12-13

## Context

Qwen3 thinks before it answers. llama-server (llama-swap v280) streams that
text as `reasoning_content` deltas, apart from `content`, and it counts as
completion tokens. The provider dropped it, so a reply cut by a small
`max_tokens` looked empty, and a short question cost hundreds of tokens.

Measured live on `chat-dense` (Qwen3-8B Q4_K_M), "What is 17 times 3? Answer
briefly.", temperature 0, `max_tokens` 600:

| Request | completion_tokens | reasoning chars |
|---|---|---|
| default | 268 | 644 |
| `chat_template_kwargs: {enable_thinking: false}` | 4 | 0 |
| `/no_think` appended to the prompt | 8 | 0 |
| `reasoning_budget: 0` | 268 | 644 (ignored) |
| `reasoning_format: none` | 217 | 0, but `<think>` text sits in `content` |

Alternatives considered: the `/no_think` soft switch works but edits the
user's text and is Qwen-specific. `reasoning_budget` is ignored by this
server. `reasoning_format: none` only moves the thinking into the reply.

## Decision

- Reasoning is a separate field: `ChatChunk.reasoning` and
  `ChatResult.reasoning` (empty when the model does not think). It is never
  part of `delta` or `message.content`, so the contract
  "chat text equals streamed text" is unchanged.
- It is never stored in the history or sent back to the model. `ChatSession`
  keeps replies only.
- `crisol chat` prints it dim italic above the reply, with one blank line
  between. Newlines that end the thinking are held back so they do not pile up.
- The switch is `GenerationOptions.think: bool | None` (None = server
  default), sent as `chat_template_kwargs.enable_thinking`. It is set by
  `crisol chat --think/--no-think` or the `think` setting (`CRISOL_THINK`,
  default true). `crisol bench` honors the setting, so the numbers are
  measured the way the user chats. `think: true` and `--think` send
  nothing: the server default is already to think, so `--think` only
  cancels `think: false` from the settings. Only turning thinking off was
  asked for, so the CLI never sends `enable_thinking: true`.

## Consequences

- A reply that only thinks is visible, and a user can pick fast short replies.
- `chat_template_kwargs` is a llama-server feature. It was tested on
  llama-server only; a server that validates the body strictly may refuse
  it with 400/422. The provider then adds a hint to the `InvalidRequest`
  message ("if the server rejects the thinking switch, set think: true or
  drop --no-think"), only when the request carried the switch. The switch
  stays in the wire layer.
- The bench CSV does not record the switch, so runs made with different
  `think` settings are not comparable from the CSV alone. This remains a
  known gap (a new column would change the plan); compare runs made with
  the same setting.
- Other consumers (the reflection loop, Open WebUI) have to decide what to
  do with `reasoning` when they use it.
