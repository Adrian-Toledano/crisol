# The endpoint contract

What another tool can rely on at `http://127.0.0.1:8080/v1`, the
OpenAI-compatible API of llama-swap that Crisol runs and talks to.

Sources: the code in `src/crisol/infrastructure/openai_compat/`,
`src/crisol/infrastructure/llamaswap/` and `src/crisol/domain/`, and
[runtime.md](runtime.md). Nothing here was checked against a running server
for this document, so each sentence is "from the code" unless it says
otherwise. Where the code only shows what Crisol sends or reads, that is not
a promise about what the server does. Statements that depend on the server
are marked **not verified live**; the live test
(`tests/integration/test_live_endpoint_contract.py`, marked `slow`) passed
9 of 9 against a real llama-swap on 2026-12-21 (11 s), so what it checks is
verified live. The capability fields of `/v1/models` are not covered by it.

## Address and key

- The base URL is `http://127.0.0.1:8080/v1`. llama-swap listens on
  loopback only (`deploy/runtime/compose.yaml`).
- No key is needed today. The editor config uses the placeholder `unused`
  (`continue_editor.py`), and `crisol doctor` fails when the server answers
  401, telling you to remove `apiKeys` from the llama-swap config. Any text
  works as a key because the server does not check it.
- Phase 8 (remote access, deferred) plans `apiKeys` in the generated config.
  If it is built, a key will be required and this section changes.

## Paths Crisol uses

| Path | Used for | Timeout Crisol uses |
|---|---|---|
| `POST /v1/chat/completions` | Chat, streamed or not (`openai_compat/provider.py`). | 5 s connect, 300 s read |
| `GET /v1/models` | The list of served ids (`served_models.py`, `runtime.py`). | 2 s connect, 5 s read |
| `GET /health` | Is the server up (`runtime.py`). | 2 s |
| `GET /running` | Loaded models, state, ttl, launch command. | 2 s connect, 5 s read |
| `POST /api/models/unload` and `/api/models/unload/{id}` | Unload all, or one model. | 60 s |
| `GET /upstream/{id}/props` | llama-server's own `/props`, proxied. | 2 s connect, 120 s read (it can load the model) |
| `POST /v1/completions` | Only by `doctor --deep` (a WARN, never a FAIL, if unsupported). | 300 s |

Only the first two are the model API. The rest are llama-swap's own
management paths; they are not OpenAI paths. `/infill` is also probed by
`doctor --deep`, with the same WARN rule. Crisol never calls an embeddings,
images or audio path.

The 300 s read timeout is on purpose: when the model is not loaded,
llama-swap starts it before answering, which can take minutes. A client
should use a long read timeout for the first request to an idle model.

## Model ids and presets

- An id is `<base>` or `<base>:<preset>` (ADR-0027, `domain/model_ids.py`).
- Characters in both parts: `A-Z a-z 0-9 . _ -`. The only separator is one
  `:`. No part is empty. `@` and `/` are rejected.
- Crisol's own new base ids are lowercase `<family>-<size>-<quant>`, such as
  `qwen3-1.7b-q8_0` or `qwen3-30b-a3b-q4_k_m`. Older shapes such as
  `code-moe` still parse. The preset name has no required shape.
- Each entry of `config/models.yaml` becomes one llama-swap model with that
  id, and each preset becomes another one, `<base>:<preset>`, in
  `deploy/runtime/llama-swap.yaml` (runtime.md, "Model management").
- A preset shares the base's GGUF file and has its own flags, context length
  and ttl. To llama-swap it is a separate model.
- Use the id in the `model` field of the request, exactly as `GET
  /v1/models` lists it. Crisol also has short aliases, but those are resolved
  inside Crisol and are never sent: the server only knows runtime ids.
- Only one model is resident at a time (ADR-0005). A request for a different
  id, including another preset of the same base, makes llama-swap stop one
  `llama-server` and start another, so expect a reload delay.
- Every model has a finite idle ttl, after which llama-swap unloads it.
  The model also loads on demand when a request names it.
- An unknown id gives an error that Crisol reads as "model not found": a
  404 (llama-swap v280, "no router for requested model"), or a 400 or 422,
  whose message says the model does not exist. Crisol matches on wording
  (`_errors.py`), so the wording is not a contract.
- `GET /v1/models` entries have `id`, and may have `capabilities` (for
  example `{"function_calling": true}`) and `context_length`. Other fields
  are ignored. An entry without the capability fields is valid. Whether
  llama-swap advertises `function_calling` is **not verified live** (the
  doctor check says "key name unverified").

## The request Crisol sends

`build_request_body` (`_wire.py`) writes:

- `model`, `messages` (a list of `{role, content}`, roles `system`, `user`
  or `assistant`, content as plain text) and `stream`.
- Only the options that are set: `temperature`, `top_p`, `max_tokens`,
  `seed`, `stop` (a list). A value of 0 is sent. An unset option is left
  out, so the server default applies.
- `cache_prompt: false` only when the caller turns the cache off (the bench
  does). Otherwise the key is absent and the server keeps its cache.
- `tools`, only when there are any (see below).
- `chat_template_kwargs: {"enable_thinking": false}` only when thinking is
  switched off (see below).
- `stream_options: {"include_usage": true}` on streamed requests.

Crisol sends no `tool_choice`, no `n`, no `response_format` and no message
with role `tool`. Whether the server accepts them is not covered here.

## Streaming

- A streamed request sets `stream: true`; the reply is server-sent events,
  each `data: <json>`, ending with the literal `data: [DONE]`.
- Crisol reads, per event: `choices[0].delta.content` (reply text),
  `choices[0].delta.reasoning_content` (thinking text),
  `choices[0].delta.tool_calls`, `usage`, `timings` and
  `system_fingerprint`. Missing or `null` fields count as empty.
- After the text events the server may send an event without text, one with
  only `usage`, and then `[DONE]`. Crisol treats the last `usage`, `timings`
  and fingerprint it saw as the result.
- A stream that ends without `[DONE]`, an event that is not valid JSON, or an
  event with an `error` key is an error for Crisol.
- `timings` is a llama-server addition, not an OpenAI field. Crisol reads
  `prompt_per_second`, `predicted_per_second` and `prompt_ms` from it. The
  server may leave any of them out.
- Non-streamed replies: Crisol reads `choices[0].message.content` (null
  counts as empty), `reasoning_content`, `tool_calls`, `finish_reason`,
  `model`, `usage` (`prompt_tokens`, `completion_tokens`) and `timings`.

## Thinking (reasoning)

- llama-server (v280) puts the thinking text in `reasoning_content`, apart
  from `content`, in both the streamed and the whole reply (runtime.md,
  "Thinking models"). The field is not part of the OpenAI chat API.
- Thinking tokens count as completion tokens.
- Thinking is on by default for Qwen3. To switch it off Crisol sends
  `chat_template_kwargs: {"enable_thinking": false}`. To ask for thinking it
  sends nothing, so the server default applies (ADR-0021).
- Other switches were tried and are not used: `reasoning_budget: 0` was
  ignored, and `reasoning_format: none` leaves `<think>` text in `content`
  (runtime.md, measured on 2026-12-18 with Qwen3).
- If the server refuses the thinking switch, Crisol reports a 4xx as a
  refused request with a hint. Which models honour the switch is **not
  verified live** beyond Qwen3.

## Tool calls

- The request carries `tools` as a list of OpenAI tool schemas
  (`{"type": "function", "function": {...}}`). Crisol keeps each as JSON text
  and sends the decoded object (`ChatRequest.tools`).
- The model must be launched with `--jinja` for the server to return tool
  calls. Without it no tool call comes back (runtime.md, BFCL). Crisol
  derives the `tool_use` capability from that flag.
- The reply carries `choices[0].message.tool_calls`, a list. Crisol reads
  `function.name` and `function.arguments` of each; both must be text.
  `arguments` is JSON text that the model wrote, so it may be invalid or miss
  fields: check it before use.
- Streamed, a call arrives in pieces in `delta.tool_calls`, each with an
  `index`. Crisol joins the pieces of one index: the name is the first
  non-empty one, the arguments are all the pieces in order.
- Crisol does not read `id` or `type` of a call, and never sends the result
  of a call back (no `tool` role). A client that does so is outside what
  Crisol has exercised.
- The context window limits what fits: VS Code agent mode needs about 40000
  tokens (runtime.md, editor checks).

## Errors

Crisol reads the status and the `error` object (`message`, `code`, `type`):

| Case | Status and sign | Crisol reads it as |
|---|---|---|
| Prompt larger than the context | 400, `error.type` `exceed_context_size_error` with `n_prompt_tokens` and `n_ctx` (llama-server) | Invalid request, with both numbers |
| Unknown model | 404 (v280), or 400 or 422 with a "does not exist" style message | Model not found |
| Other 4xx | | Invalid request |
| 502, 503, 504, or no connection | | Server unavailable |
| 401 | | Not authorized (only when a key is set) |
| Other 5xx | | Provider error |

Error bodies may be `{"error": {...}}`, `{"error": "text"}` or not JSON.

## What is NOT guaranteed

- Anything about a server other than llama-swap v280 in front of
  llama-server. The build is pinned in `deploy/runtime/.env`; the contract
  is for that build.
- The exact wording of error messages.
- That a model answers within any time: the first request to an unloaded
  model includes its load, and a swap includes the unload of the other.
- That the model returns valid tool arguments, follows a schema or ends its
  thinking, and that the reply text is correct. Model quality is measured by
  `crisol bench eval`, not by this contract.
- `timings` and `system_fingerprint` being present.
- Other model endpoints (embeddings, images, audio): not used, not checked.
- Remote access: the server is loopback only, and a key may be required
  after Phase 8.
- Which models are present: it is whatever `GET /v1/models` lists on your
  machine.

## Guarantees a test could check

The live test (`tests/integration/test_live_endpoint_contract.py`, `slow`)
checks these; it passed live on 2026-12-21. Each one needs only status,
JSON shape or framing, never the generated text, as `doctor --deep` already
does for some of them.

1. `GET /v1/models` answers 200 without a key, and lists every id generated
   from `config/models.yaml`, presets included as `<base>:<preset>`.
2. `GET /health` answers 200.
3. `POST /v1/chat/completions` with a listed id answers 200 and a body with
   `choices[0].message`.
4. The same with `stream: true` answers events ending with `[DONE]`, and
   with `stream_options.include_usage` an event with `usage` counts.
5. A request for `<base>:<preset>` answers 200 (swapping the resident
   model).
6. A request for an unknown id answers 404 or 400 and Crisol maps it to
   model not found.
7. With `enable_thinking: false`, `reasoning_content` is empty or absent;
   without it, a Qwen3 model fills it (shape only, not its content).
8. With `tools` and a model launched with `--jinja`, the reply has
   `tool_calls` whose `function.arguments` is text.
9. A prompt larger than the context answers 400 with
   `exceed_context_size_error`, `n_prompt_tokens` and `n_ctx` as numbers.
10. After the ttl, `GET /running` no longer lists the model.
11. A request with a wrong key still answers 200 (the key is not checked).
