# Walkthrough: model registry and Open WebUI (Phase 3, checkpoint A)

Plan commits 41, 47 and 48, plus fix and test commits that followed review
(ADR-0015, `31ad9a5`, `614ee36`, `93de7a2`, `646ce72`, `0229727`, and the
test commits `7b4405c`, `34d5636`, `1d716db`, `b5ada1e`, `1014916`). After
this, models can come from `config/models.yaml`, and `crisol ui start|stop|open`
runs Open WebUI next to llama-swap. Open WebUI v0.14.0 is pinned. When this was
written it had never been run; afterwards the user ran it live once (login,
`chat-dense` in the picker, a reply, via `crisol ui start`). Other behavior is
still unverified, see "Not verified".

## The big picture

`crisol ui`: `bootstrap` hands plain functions to the controller, which
drives Docker Compose.

```mermaid
flowchart LR
    cli["cli/ui.py<br/>start, stop, open"]
    ctl["application/ui.py<br/>UiController"]
    cmd["infrastructure/compose/commands.py<br/>run_command, port_in_use"]
    compose["deploy/runtime/compose.yaml"]
    ws["open-webui :3001"]
    ls["llama-swap :8080"]

    cli --> ctl
    ctl -->|argv| cmd
    cmd -->|docker compose| compose
    compose --> ws -->|/v1| ls
```

The registry: `bootstrap.build_registry` reads `config/models.yaml`.

```mermaid
flowchart LR
    boot["bootstrap.py<br/>build_registry"]
    reg["registry/yaml_registry.py<br/>YamlModelRegistry"]
    yaml["config/models.yaml"]

    boot --> reg --> yaml
```

Two independent features. The registry implements the existing
`ModelRegistry` port (no new port). The UI controller is plain functions in
`application`, so there is no port either.

## Reading order

1. [config/models.yaml](../../config/models.yaml): the data, with the field
   comments.
2. [yaml_registry.py](../../src/crisol/infrastructure/registry/yaml_registry.py):
   `YamlModelRegistry`, then `load_specs`, `read_entries`, `build_spec`,
   `parse_roles`, `parse_context_length`.
3. [settings.py](../../src/crisol/config/settings.py): the `registry` and
   `models_file` settings; `build_registry` in
   [bootstrap/ports.py](../../src/crisol/bootstrap/ports.py) (a package since 0.9.0, ADR-0037) picks the class.
4. [compose.yaml](../../deploy/runtime/compose.yaml): the `open-webui`
   service and its environment, and [.env.example](../../deploy/runtime/.env.example)
   for the tag. Then [ADR-0015](../adr/0015-runtime-stack-in-pinned-docker-compose.md).
5. [application/ui.py](../../src/crisol/application/ui.py): `UiController`
   (`up`, `down`, `open`, `_compose`) and the two message helpers.
6. [compose/commands.py](../../src/crisol/infrastructure/compose/commands.py):
   the real `run_command` and `port_in_use`.
7. [cli/ui.py](../../src/crisol/entrypoints/cli/ui.py): the three commands
   and `guarded`; `build_ui_controller` in bootstrap.
8. [fakes/ui.py](../../src/crisol/infrastructure/fakes/ui.py):
   `RecordingRunner` and `RecordingOpener`.

Then the tests: `tests/contracts/test_model_registry.py` (with
`model_registry_harness.py`),
`tests/unit/infrastructure/registry/test_yaml_registry.py`,
`tests/unit/application/test_ui.py`,
`tests/unit/entrypoints/cli/test_ui.py` and
`tests/unit/deploy/test_runtime_files.py`.

## Decisions worth understanding

- **Roles are a list; the first match is the default.** Each entry has
  `roles: [...]`, and `default_for(role)` returns the first spec in file
  order that has the role. File order is therefore priority; there is no
  `default: true` flag. A role nobody has raises `NoModelForRole`.
- **Registry errors name the file and the entry position.** Bad YAML, a
  non-UTF-8 file, an empty `models` list or a bad entry all become
  `ConfigError`, never a raw yaml or OS exception.
- **`UiController` takes plain functions, not a port.** It receives `run`,
  `open_url`, `port_busy` and `file_exists`. The plan says a port is defined
  only when needed by several implementations; here fakes are just
  functions, so no new port or ADR. `bootstrap.build_ui_controller` is the
  only place the real `subprocess`, `webbrowser` and socket are chosen.
- **`down` is `rm -s -f open-webui`.** `down` on the whole file would stop
  llama-swap; `rm -s` stops then removes one service and never touches
  volumes, so chats in `open-webui-data` survive. `up` names both services so
  one command gives a working chat.
- **Host networking on loopback.** llama-swap listens on 127.0.0.1 only, so
  the container must share the host network to reach it. `HOST=127.0.0.1`
  and `PORT=3001` keep the UI on loopback too. A test ties these to the
  `UI_HOST` and `UI_PORT` constants so the CLI and Compose cannot drift.
- **Port pre-check.** With host networking a port clash is a confusing
  container failure, so `start` probes 127.0.0.1:3001 first and fails with
  advice (`crisol ui open`, or an old standalone container). `start` does not
  call docker in that case.
- **Auth stays on.** `WEBUI_AUTH=true`; the first account created becomes
  admin. It is a single local user, but there is no reason to expose an open
  UI.
- **Task switches off.** Title, tags, follow-up, search-query, retrieval-query
  and autocomplete generation are disabled. Each would send a background
  request to the model, resetting llama-swap's idle ttl and possibly loading
  a model nobody asked for. Telemetry and the version check are off too; the
  README only softly claims "no outbound", since Open WebUI may still fetch
  embedding models from Hugging Face on first use.
- **Pinned (first live run came later).** `OPEN_WEBUI_TAG=v0.14.0`, tested to be non-floating.
  Env var names and defaults come from reading docs; the first live run
  worked, but no env var effect was measured.
- **`DOCKER_MISSING` and exit codes.** `FileNotFoundError` from the runner
  becomes a short `UiError`; any non-zero compose code is reported with the
  code. The CLI turns `UiError` into exit 1 with no traceback.

## Things to find in the code

- Where is first-match-wins implemented, and which test in the contract
  suite would break if it returned the last match?
- What stops `crisol ui stop` from deleting chat history? Find the argv and
  the test that pins it exactly.
- Why does `open` not raise when no browser opens? What does it return?
- Which test fails if someone changes `PORT` in `compose.yaml` but not
  `UI_PORT`?
- Why is `llama-swap` in `UP_SERVICES` but not in `down`?
- Where is the user's `~` in `models_file` expanded, and which validator
  shares that logic with `bench_csv`?
- What happens when `registry: yaml` and the models file is missing: which
  exception, and which message parts?
- Which setting value keeps the old behavior (one fake model for every
  role)?
- Which tests use a fake runner that raises if called, and what does that
  prove about the busy-port path?

## Not verified

- Open WebUI v0.14.0 starting and reaching llama-swap: later confirmed
  live once. Still open: each env var's effect, and `crisol ui stop` (run
  by the user, result not reported in detail).
- Whether Open WebUI makes any other background request than the six
  switched off.
- `webbrowser.open` and `docker compose rm -s -f` behavior on a real
  machine; the tests check the argv and the messages only.
