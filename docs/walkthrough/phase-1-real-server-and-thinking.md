# Walkthrough: the real server and the thinking switch (Phase 1, last part)

Branch `phase-1`, HEAD `f2b142c`. Three groups of commits, in order:

1. First real-server run (plan commit 18): `868c634` (v280 404 fix),
   `b7d092b` (relaxed contract), `b4fadaf` (slow integration tests),
   `5a31997` (recorded fixtures), `a0bf6eb` (docs now confirmed),
   `ffe3803` (contracts close their clients).
2. Reasoning and thinking: `31ae0d6` (reasoning carried apart), `202277c`
   (chat shows it dimmed), `7f2d0c1` (`--no-think`), `c6cc324` (ADR-0021),
   then fixes `a206824`, `473e996`, `b7d035b`, `e2dd5ee`, `f2b142c`.
3. Install tooling: `f185924` and `0f418d5` (`install-prereqs.sh`), the
   Makefile targets `setup` and `docker-setup`, ADR-0020 (`ConfiguredModel.cmd`,
   from the bench checkpoint, listed here because it is read with this batch).

Everything below marked "live" was measured on 2026-12-13 against llama-swap
v280 (llama.cpp b13119) serving `chat-dense` (Qwen3-8B Q4_K_M). The numbers
come from ADR-0021 and the commit messages; I did not re-run them.

## The big picture

Request path: the `think` setting becomes `chat_template_kwargs.enable_thinking`
in the request body. `chat` and `bench` share `think_option`.

```mermaid
flowchart LR
    cli["cli/chat.py<br/>chat_command"]
    bench["cli/bench.py<br/>make_runner"]
    opt["think_option<br/>cli/common.py"]
    go["GenerationOptions.think<br/>domain/chat.py"]
    wire["_wire.py<br/>chat_template_kwargs.enable_thinking"]
    srv[("llama-swap v280")]

    cli --> opt
    bench --> opt
    opt --> go --> wire --> srv
```

Reply path: the server sends `reasoning_content`, which becomes
`reasoning` on the chunk and the result, and `ReplyWriter` prints it dimmed.

```mermaid
flowchart LR
    srv[("llama-swap v280")]
    st["_stream.py / _wire.py<br/>read_reasoning"]
    chunk["ChatChunk.reasoning<br/>ChatResult.reasoning"]
    rw["ReplyWriter<br/>cli/chat.py"]

    srv -->|reasoning_content| st --> chunk --> rw
```

Thinking text travels in its own field from the wire to the screen. It never
mixes with the reply text and never goes back into the history.

## Reading order

1. [tests/contracts/live_server.py](../../tests/contracts/live_server.py)
   (`require_live_server`, `unload_everything_quietly`,
   `load_model_with_a_tiny_request`) and
   [tests/integration/test_live_llama_swap.py](../../tests/integration/test_live_llama_swap.py).
   How `pytest -m slow` finds a server, skips without one, and leaves it
   unloaded.
2. [tests/fixtures/README.md](../../tests/fixtures/README.md): which fixtures
   are recorded and which are still hand-written.
3. [openai_compat/_errors.py](../../src/crisol/infrastructure/openai_compat/_errors.py):
   the `llama_swap_v280_wording` pattern.
4. [domain/chat.py](../../src/crisol/domain/chat.py): `GenerationOptions.think`,
   `ChatChunk.reasoning`, `ChatResult.reasoning`.
5. [openai_compat/_stream.py](../../src/crisol/infrastructure/openai_compat/_stream.py)
   (`read_reasoning`, `read_delta_text`) and
   [_wire.py](../../src/crisol/infrastructure/openai_compat/_wire.py)
   (`read_message_reasoning`, the `chat_template_kwargs` part of the request).
6. [openai_compat/provider.py](../../src/crisol/infrastructure/openai_compat/provider.py):
   `error_for_request`, `THINKING_HINT`.
7. [config/settings.py](../../src/crisol/config/settings.py) (`think`),
   [cli/common.py](../../src/crisol/entrypoints/cli/common.py) (`think_option`).
8. [cli/chat.py](../../src/crisol/entrypoints/cli/chat.py): `chat_command`,
   `open_session`, `show_reply`, then `ReplyWriter` (`write`,
   `_write_thought`, `_write_reply`, `_end_thought`).
9. [cli/bench.py](../../src/crisol/entrypoints/cli/bench.py) `make_runner` and
   [application/bench/runner.py](../../src/crisol/application/bench/runner.py)
   (`think` argument).
10. [fakes/llm_provider.py](../../src/crisol/infrastructure/fakes/llm_provider.py):
    the `reasoning` constructor argument.
11. [docs/adr/0021-reasoning-text-and-thinking-switch.md](../adr/0021-reasoning-text-and-thinking-switch.md),
    [0020](../adr/0020-configured-model-cmd.md).
12. [deploy/runtime/install-prereqs.sh](../../deploy/runtime/install-prereqs.sh)
    (`main`, `upgrade_packages`) and the `setup` / `docker-setup` targets in
    the [Makefile](../../Makefile). Its test is
    `tests/unit/deploy/test_install_prereqs.py`.

## Live measurements: turning thinking off

Prompt "What is 17 times 3? Answer briefly.", temperature 0, `max_tokens` 600
(ADR-0021).

| Mechanism tried | completion tokens | reasoning chars | Result |
|---|---|---|---|
| default | 268 | 644 | thinks |
| `chat_template_kwargs: {enable_thinking: false}` | 4 | 0 | works, chosen |
| `/no_think` appended to the prompt | 8 | 0 | works, but edits the user's text and is Qwen-specific |
| `reasoning_budget: 0` | 268 | 644 | ignored by this server |
| `reasoning_format: none` | 217 | 0 | `<think>` text lands in `content` |

## Confirmed vs corrected by the real server

Confirmed:
- `crisol doctor`: 5 passed. Chat ran at 44 tok/s. `bench` wrote its CSV.
  After unloading, the GPU went back to 1145 MiB.
- Unloading a known idle model answers 200 (live contract case
  `test_unload_of_an_idle_model_is_a_no_op`, docs updated in `a0bf6eb`).
- The deploy config's ttl equals the ttl the server reports
  (`test_the_config_ttl_is_the_ttl_the_server_reports`).
- A loaded model is `ready`; the last stream chunk holds usage and timings.

Corrected:
- `868c634`: an unknown model is a 404 "no router for requested model" (not a
  400). It was a plain `ProviderError`; now `ModelNotFound`.
- `b7d092b`: a small `max_tokens` leaves `content` empty because the tokens
  went to reasoning. The `LLMProvider.chat` contract now checks role and
  finish reason, not text.
- `5a31997`: four fixtures replaced by recordings. The real stream has a first
  event with null content, `reasoning_content` deltas, and a last event with
  empty `choices` holding `usage` and `timings`.
- The provider used to drop `reasoning_content`; that is what `31ae0d6` fixes.

## ReplyWriter design

`ReplyWriter` (in `cli/chat.py`) prints one reply chunk by chunk. State:
`thought`, `held`, `replied`.

- Thinking is printed dim italic (`THOUGHT_STYLE`), exactly as given.
- Newlines at the end of each thinking chunk are held in `held`, not printed.
  They are printed only if more thinking text follows (`_write_thought`
  prepends `held` to the next body). So trailing newlines never pile up
  in front of the reply. Inner newlines and trailing spaces are kept.
- The rule: exactly one blank line between thinking and reply.
  `_end_thought` does it with one `print` of `"\n"`: one newline ends the
  thinking line, the print's own newline is the blank line. The held
  newlines are thrown away at that point.
- Leading newlines of the reply are stripped, but only for the first reply
  text after thinking (`a206824`). If a chunk is only newlines, nothing is
  printed and `_end_thought` waits for the next chunk. Without thinking,
  leading newlines are kept.
- A reply that only thinks still gets its footer: `show_reply` always calls
  `writer.finish()` and `show_footer`.

## Decisions worth understanding

- **`--think` is a no-op by design.** `think_option(True)` returns `None`, so
  the request carries nothing and the server default (think) applies. `--think`
  only cancels `think: false` from the settings. The CLI never sends
  `enable_thinking: true`. The wire layer would send it if a caller set
  `think=True`.
- **`bench` honors `think`, the CSV has no column for it.** `make_runner`
  passes the setting to every request, so numbers are measured as you chat.
  Runs with different settings are not comparable from the CSV alone. Known
  gap, recorded in ADR-0021; a column would change the plan.
- **Reasoning is separate and never stored.** `ChatSession` has no reference to
  reasoning, so history keeps replies only. The "chat text equals streamed
  text" contract is unchanged.
- **The switch stays in the wire layer.** `GenerationOptions.think` is
  provider-neutral; `chat_template_kwargs` appears only in `_wire.py`.
- **Hint on refusal.** `error_for_request` adds `THINKING_HINT` to an
  `InvalidRequest` only when `request.options.think` is set.
- **Slow tests are opt-in.** `make check` and CI skip them; they skip by
  themselves when no server answers, and unload after each test.
- **Install script.** Dry run by default (`make docker-setup`); `ARGS=--yes`
  installs, `ARGS="--upgrade --yes"` updates. Refuses root, does not install
  the NVIDIA driver, steps are skipped when already satisfied.

## Not verified

- `ttl: 0` meaning "never unloads" (read from source only).
- Model ids containing "/" in unload URLs.
- The `code-moe` model: never loaded in these runs; only `chat-dense` was.
- Strict servers rejecting `chat_template_kwargs` (400/422): the hint is
  unit-tested with a fake response, never seen from a real server.
- Still hand-written: `llamaswap_config.yaml` and the `nvidia_smi_*.csv`
  fixtures.
- Whether `install-prereqs.sh` works outside its unit tests (the tests cover
  its behavior, not a real apt install on a clean machine). I did not run it.
- Terminal look of dim italic text.

## Things to find in the code

- Which function turns the `think` setting into the option sent to the
  provider, and what does it return for `True`?
- Where does `enable_thinking` get written into the request, and under which
  key?
- A thinking chunk ends in `"\n\n"`, then the reply starts with `"\n42"`. What
  is printed between them, and which methods decide it?
- Which test shows leading newlines are kept when the model did not think?
- Why does `ChatSession` never need to filter reasoning out of the history?
- Which condition makes `error_for_request` add the hint?
- Which regex alternative recognizes the v280 unknown-model error?
- Which fake argument makes `FakeLLMProvider` think, and which tests use it?
- Where does `bench` read `think`, and why can two CSVs not be compared?
- How do the slow tests decide to skip, and what do they do at the end?
- Which fixture files are recorded and which are still hand-written?
- What does `make docker-setup` do with no `ARGS`?
