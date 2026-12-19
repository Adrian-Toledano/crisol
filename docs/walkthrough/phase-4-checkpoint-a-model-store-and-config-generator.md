# Walkthrough: model store and config generator (Phase 4, checkpoint A)

Plan commits 51-61, plus the extra `ttl` commit (`257a5ea`) and the review
fix commits (`0cca310`, `c277527`, `c54d265`, `b4b1fb7`, `af09a2f`,
`4504356`). The ADRs are 0024 to 0028. See them with
`git log --oneline main..phase-4`.

After this, the code can turn `config/models.yaml` into a llama-swap config,
write it safely, validate it, read a GGUF header and say whether a model fits
in VRAM. **Nothing is wired yet**: no bootstrap function, no CLI command and
no real `ModelStore` (only the fake). That is checkpoint B1. Everything here
is called only from tests.

## The big picture

From `models.yaml` to the generated `llama-swap.yaml`: validate the text in
the container, then replace the file atomically.

```mermaid
flowchart LR
    yaml["config/models.yaml"]
    reg["registry/yaml_registry.py<br/>fields.py"]
    mdl["domain/models.py<br/>ModelSpec, Preset,<br/>SharedSettings"]
    gen["application/llama_swap_config.py<br/>generate_llama_swap_config"]
    val["llamaswap/validate.py<br/>write_validated"]
    aw["files/atomic_write.py"]
    ls["llama-swap -validate<br/>(docker exec, stdin)"]

    yaml --> reg --> mdl --> gen -->|text| val
    val --> aw
    val --> ls
```

The fit check: a GGUF header becomes the numbers `check_fit` needs.

```mermaid
flowchart LR
    rd["gguf/reader.py<br/>read_gguf_header"]
    gg["domain/gguf.py<br/>GgufHeader"]
    fit["application/fit_check.py<br/>check_fit"]

    rd --> gg --> fit
```

The store port and its first fake (`FakeModelStore` implements `ModelStore`).

```mermaid
flowchart LR
    fake["fakes/model_store.py<br/>FakeModelStore"]
    ports["domain/ports.py<br/>ModelStore"]

    fake -.->|implements| ports
```

The generator is pure (specs in, text out). Writing and validating are
infrastructure. The fit check is pure too: numbers in, a frozen result out.
The GGUF reader is the only part that touches a model file.

## Reading order

1. [config/models.yaml](../../config/models.yaml): the header comments describe
   `file`, `flags`, `ttl`, `presets` and the `shared` block.
2. [domain/models.py](../../src/crisol/domain/models.py): `Preset`,
   `SharedSettings`, `ModelSpec` (`effective_ttl`, `with_preset`).
3. [domain/model_ids.py](../../src/crisol/domain/model_ids.py): `ModelId`
   (`parse`, `is_canonical`).
4. [registry/fields.py](../../src/crisol/infrastructure/registry/fields.py):
   `parse_presets`, `parse_shared`, `parse_flags`, `check_owned_flag`; then
   how [yaml_registry.py](../../src/crisol/infrastructure/registry/yaml_registry.py)
   uses them.
5. [application/llama_swap_config.py](../../src/crisol/application/llama_swap_config.py):
   `generate_llama_swap_config`, `build_models`, `expand`, `build_entry`,
   `build_cmd`.
6. [files/atomic_write.py](../../src/crisol/infrastructure/files/atomic_write.py):
   `write_if_changed`, `write_temp`, `replace_with`. Then
   [llamaswap/validate.py](../../src/crisol/infrastructure/llamaswap/validate.py):
   `write_validated`, `validate_candidate`, `run_validate`,
   `container_running`; and [exec_result.py](../../src/crisol/infrastructure/exec_result.py).
7. [domain/ports.py](../../src/crisol/domain/ports.py) `ModelStore`,
   [domain/model_files.py](../../src/crisol/domain/model_files.py), the errors in
   [domain/errors.py](../../src/crisol/domain/errors.py), and
   [fakes/model_store.py](../../src/crisol/infrastructure/fakes/model_store.py).
8. [domain/gguf.py](../../src/crisol/domain/gguf.py) and
   [gguf/reader.py](../../src/crisol/infrastructure/gguf/reader.py):
   `read_gguf_header`, `read_metadata`, `skip_value`, `build_header`.
9. [application/fit_check.py](../../src/crisol/application/fit_check.py): the
   constant comment on `OVERHEAD_BYTES`, then `check_fit`.

Tests: `tests/contracts/test_model_store.py`,
`tests/unit/application/test_llama_swap_config.py`,
`tests/unit/application/test_fit_check.py`,
`tests/unit/infrastructure/files/test_atomic_write.py`,
`tests/unit/infrastructure/llamaswap/test_validate.py`,
`tests/unit/infrastructure/gguf/test_reader.py` (with `writer.py`, which builds
GGUF files byte by byte), and `tests/unit/domain/test_model_ids.py`.

## Decisions worth understanding

- **The llama-swap config is generated, not edited (ADR-0024).**
  `config/models.yaml` is the only source; the generated file carries a
  "do not edit" header (`HEADER`). One entry per model and per preset. The
  `cmd` has no comments, always an explicit `--ctx-size`, and no `groups`
  (two presets of one model never load together). The text is deterministic,
  so the same input gives the same bytes, which is what makes "write only if
  changed" work.
- **`ModelStore` is a port with a fake (ADR-0025).** It handles files and
  sources (`files`, `inspect`, `download`, `remove`) and knows nothing about the
  inference engine. The docstring invariants matter: a partial download is
  never visible under its final name; `download` is resumable; a done
  `Progress` is bytes received, and `ChecksumMismatch` can still follow it.
  File names are plain names (no `../`), and a missing name raises
  `ModelFileNotFound`. The contract test runs against `FakeModelStore`; the
  real Hugging Face store comes later and must pass the same tests.
- **`ModelId` is lenient to parse and strict only for new ids (ADR-0027).**
  `ModelId.parse` accepts any base made of letters, digits, `.`, `_`, `-` and
  one `:preset`, so existing ids like `code-moe` still load.
  `is_canonical()` (`<family>-<size>-<quant>`, lowercase) is meant for
  `model add` in B1. The preset is never checked for shape.
- **`:` as the preset separator.** It was untested end to end, so plan commit
  54 is a slow test that sends a chat request through real llama-swap to a
  `:` id. It passed (it needs the user's hardware; `make check` skips it).
- **models.yaml schema and presets.** A model has optional `file`, `flags`,
  `ttl`, `context_length` and `presets`. A preset holds only what differs
  (`flags`, `context_length`, `ttl`); `ModelSpec.with_preset` merges it.
  ttl precedence is preset, then model, then `shared.ttl`
  (`ModelSpec.effective_ttl`). `flags` may not set the context size or the
  model file (`check_owned_flag`): the generator owns `--ctx-size` and
  `--model`, and every word of every item is checked, including `-c5` and
  `--ctx-size=5`.
- **Atomic write plus validate over stdin.** `write_validated` writes the
  candidate to a temp file next to the live one, sends the same text to
  `llama-swap -config /dev/stdin -validate` through `docker exec`, and only
  then `replace_with` the live file. If validation fails, the live file is
  untouched and the temp file is removed. If no container runs, the result is
  `NOT_VALIDATED` (not an error unless `allow_unvalidated=False`). A probe
  timeout also gives not validated (a validate timeout raises
  `ConfigInvalid`); the probe reads stdout only. The candidate travels on
  stdin, so nothing is copied into the container.
- **The GGUF reader reads only the header.** `read_gguf_header` reads the
  magic, version and metadata with `struct`, steps over keys it does not need
  (tokenizer arrays are huge) and never reads tensors. Per-layer arrays are
  kept per layer (`kv_heads_per_layer`), so hybrid models with 0 KV heads in
  some layers are summed exactly. Split files (`-00001-of-00003.gguf`) are
  rejected. Every malformed input raises `InvalidGguf`, never a raw `struct`
  or OS error.
- **The fit check and its two-point calibration.**
  `required = weights + KV + OVERHEAD_BYTES`, with KV =
  `kv_elements_per_token * ctx * bytes per element` (exact fractions in
  `BYTES_PER_ELEMENT`). `OVERHEAD_BYTES` (656 MiB) was fitted to two measured
  models on the RTX 4060 (1.7B-Q8: real overhead ~780 MiB; 8B-Q4: ~535 MiB).
  One midpoint constant is off by about -125 and +121 MiB. The tests on
  those two models are calibration checks, not independent validation; a
  third model is needed before trusting other architectures. With
  `--n-cpu-moe` the result is `NOT_ESTIMATED` and `fits` is true.
  `check_fit` never raises for "does not fit"; it returns `fits=False`.

## Things to find in the code

- Where does `FakeModelStore` keep a partial download out of `files()`, and
  which contract test pins it?
- Which function decides that `NOT_VALIDATED` is acceptable, and what makes it
  an error instead?
- What cleans up the temp file when validation raises, and what test shows
  the live file is unchanged?
- Why does `write_if_changed` return a bool, and who will use it?
- Why does `ModelId.parse("code-moe")` work but `is_canonical()` fail for it?
- Where is `ttl` precedence implemented, and which test covers a preset ttl
  beating a model ttl?
- Which check rejects `flags: ["-c 4096"]`, `["-c4096"]` and
  `["--ctx-size=4096"]`?
- How does `skip_value` avoid reading a 150k-entry tokenizer array?
- What does `check_fit` return when `cpu_moe=True` and the sizes are far over
  the VRAM?
- Which numbers in `OVERHEAD_BYTES`' comment can you reproduce by hand from
  the `check_fit` docstring example?

## Not wired yet

- No `bootstrap.py` function builds any of this, and there is no CLI command.
  The CLI commands and the `--force` override for the fit check come in
  checkpoint B1 (see `docs/plan.md`).
- No real `ModelStore` (Hugging Face is an optional extra, ADR-0026).

## Not verified against a real server

- `write_validated` through a real `docker exec` into llama-swap: there is a
  slow test, `tests/integration/test_live_validate_exec.py`; the unit tests
  use a fake runner. Not run by `make check`.
- `:` preset routing through real llama-swap: slow test
  `tests/integration/test_live_preset_routing.py`.
- GGUF reading on real files: slow test
  `tests/integration/test_real_gguf_headers.py`. Unit tests use files built by
  the test writer, not downloaded models.
- The fit estimate beyond the two calibrated models (see above).

## Quiz questions

1. Why is the generated file validated over stdin instead of by path?
2. What would break if `ModelId.parse` were strict like `is_canonical`?
3. A preset sets `ttl: 60`, the model sets `ttl: 300`, `shared.ttl` is 900.
   Which value is written, and for which entries?
4. Why is a done `Progress` not proof that a file is present?
5. Why does the overhead constant fit two models but not prove a third?
6. Why does the GGUF reader keep KV heads per layer instead of one number?
7. Which step in `write_validated` makes a crash mid-write safe?
