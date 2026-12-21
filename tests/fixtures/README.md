# Fixtures

`nvidia_smi_*.csv` are NOT recorded from a real GPU. They were written by
hand from the documented `nvidia-smi --format=csv,noheader,nounits` output.
Re-record them on a machine with an NVIDIA GPU when one is available.

`llamaswap_models.json`, `llamaswap_running.json`,
`llamaswap_running_empty.json` and `llamaswap_stream.sse` were RECORDED from
a real llama-swap v280 (llama.cpp b13119) serving `qwen3-8b-q4_k_m` (Qwen3-8B
Q4_K_M), on 2026-12-13. Changes after recording: the `created` timestamps
of `llamaswap_models.json` are set to a constant, and `llamaswap_stream.sse`
is a request for 8 tokens (`max_tokens: 8`, `include_usage: true`). The
model list carries extra `meta`, `status`, `architecture` and `capabilities`
fields, and the stream has a first event with null content, `reasoning_content`
deltas, and a last event with empty `choices` that holds `usage` and
`timings`. To re-record, `curl` `/v1/models`, `/running` and a streaming
`/v1/chat/completions` request on a running server. `uv run pytest -m slow`
checks the assumptions against it.

`llamaswap_config.yaml` is NOT a real deployment's file (the real one is
`deploy/runtime/llama-swap.yaml`, checked by a slow test). It was written by
hand from the llama-swap v280 docs (`docs/config.example.yaml`) and the
loader (`internal/config/load.go`): `globalTTL` is the default, a model
`ttl` of -1 or none uses it, and `ttl: 0` never unloads.

`vscode_chat_language_models_1.150.0.json` has the shape VS Code 1.150.0
wrote for `chatLanguageModels.json` after "Add Models, Custom Endpoint" and
before any model was filled in: an array with one `customendpoint` group named
Crisol, tab-indented, an `apiKey` that is a `${input:chat.lm.secret.<id>}`
reference (VS Code keeps the key itself) and one placeholder model with an
empty `id`. It was rebuilt from that recorded shape, not copied byte for byte
from a user's file. `continue_config_existing.yaml` is a hand-written, realistic
`~/.continue/config.yaml` of a user who already has models, context providers,
rules and prompts. Both feed `tests/integration/test_connect_end_to_end.py`.

`llamaswap_models.json` is also the recorded input of
`tests/unit/infrastructure/llamaswap/test_served_models.py`: its first entry
advertises `capabilities.function_calling` and `context_length`, its second
(`code-moe`, an unloaded model) shows neither.

`llamaserver_context_error.json` is the error body llama-server answered
with HTTP 400 to a VS Code Copilot Chat agent-mode request ("Hello" sent
36441 prompt tokens) against a model served with `--ctx-size 16384`. It was
copied from the error the editor showed on 2026-12-19, one line as sent. It
feeds `tests/unit/infrastructure/openai_compat/test_context_error.py`.

`bench_old_format.csv` is a bench CSV in the 8-column format written before
schema version 2 (commit 92). The values are made up; only the header and
shape are real. It has a row with unknown cells. Tests copy it to `tmp_path`.

`perf/` holds the inputs `crisol perf profile` reads, so a profile never
touches the user's own results. NONE of it is recorded from a real model:
`perf/tune/flow-test-*/runs.csv` and `perf/tune_experiment.yaml` come from
the fake flow of `tests/integration/test_tune_flow.py` (two blocks of
`tune run`; the folder name carries the hash of the experiment file, so
the two must change together), and `perf/bench.csv` and `perf/eval.csv`
were written with the real CSV writers from made-up numbers. Regenerate
them with the same writers if a CSV header changes; the perf flow test
reads all of them through the real commands, so a stale one fails it.
