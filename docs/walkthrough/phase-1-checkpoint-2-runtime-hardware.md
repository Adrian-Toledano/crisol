# Walkthrough: runtime and hardware (Phase 1, checkpoint 2)

Plan commits 19 and 20, plus two review-fix commits (`a6c75a9`, `5e0d6ec`).
After this, `crisol` has a port to ask llama-swap what it has and keeps
loaded (`ModelRuntime`), and a port to ask the machine what GPUs and RAM it
has (`HardwareDetector`). Nothing calls either yet; `doctor` and `models`
come at later checkpoints.

Nothing here was run against a real llama-swap or a real GPU. See
"Not verified" below.

## The big picture

The two ports and their adapters (`bootstrap` picks the real or the fake one
from the settings; it is left out so no arrows cross).

```mermaid
flowchart LR
    caller["caller (later: doctor, models)"]
    runtime_port["ModelRuntime<br/>(domain/ports.py)"]
    hw_port["HardwareDetector<br/>(domain/ports.py)"]
    swap["LlamaSwapRuntime<br/>llamaswap/runtime.py"]
    fakert["FakeRuntime<br/>fakes/runtime.py"]
    smi["NvidiaSmiDetector<br/>hardware/nvidia_smi.py"]
    fakehw["FakeHardware<br/>fakes/hardware.py"]
    server["llama-swap"]
    nvsmi["nvidia-smi"]
    ram["system RAM"]

    caller --> runtime_port
    caller --> hw_port
    runtime_port -.-> swap
    runtime_port -.-> fakert
    hw_port -.-> smi
    hw_port -.-> fakehw
    swap -->|HTTP| server
    smi -->|subprocess| nvsmi
    smi -->|psutil| ram
```

Dotted lines mean "implements". `bootstrap.build_runtime` builds
`LlamaSwapRuntime` when `settings.runtime == "llamaswap"`, else `FakeRuntime`.
`NvidiaSmiDetector` is **not wired into bootstrap yet**; only its tests
build it.

## Reading order

1. [domain/ports.py](../../src/crisol/domain/ports.py): `ModelRuntime`
   (read its invariants) and `HardwareDetector`.
2. [domain/models.py](../../src/crisol/domain/models.py): `RunningModel`
   (id, state, ttl). [domain/hardware.py](../../src/crisol/domain/hardware.py):
   `GpuInfo`, `HardwareProfile`.
3. [infrastructure/fakes/runtime.py](../../src/crisol/infrastructure/fakes/runtime.py)
   and [fakes/hardware.py](../../src/crisol/infrastructure/fakes/hardware.py):
   the simple versions of the ports.
4. [llamaswap/runtime.py](../../src/crisol/infrastructure/llamaswap/runtime.py):
   start at `LlamaSwapRuntime.unload`, then `_send`, `unload_path`,
   `error_from_response`, `to_running_model`.
5. [hardware/nvidia_smi.py](../../src/crisol/infrastructure/hardware/nvidia_smi.py):
   start at `NvidiaSmiDetector.detect`, then `_detect_gpus`, `_left`,
   `build_gpus`, `gpu_from_row`.
6. [bootstrap/ports.py](../../src/crisol/bootstrap/ports.py) (a package since 0.9.0, ADR-0037): `build_runtime`.
7. [tests/fixtures/README.md](../../tests/fixtures/README.md): where the
   fixtures came from (important).

Then the tests, which are the specification:
`tests/contracts/test_model_runtime.py` and `test_hardware_detector.py`
(run over the fake and the real adapter), then
`tests/unit/infrastructure/llamaswap/test_runtime.py` and
`tests/unit/infrastructure/test_nvidia_smi.py`.

## Decisions worth understanding

- **`unload(unknown id)` raises `ModelNotFound`.** The plan says unload is
  plainly idempotent. The port narrows that: idempotence covers *known*
  models (unloading one that is not running succeeds), but a typo is
  reported. This deviates from the plan and **is not in an ADR yet**.
- **Ids are one URL segment.** `unload_path` encodes with `quote(id,
  safe='')`, so `/` becomes `%2F` and an id cannot reach another route. Blank,
  `.` and `..` are rejected up front with `ModelNotFound`, before any request.
- **Errors are translated at the edge**, like the provider: `_send` turns
  transport errors into `ProviderUnavailable`, and `error_from_response` maps
  404 (with a model id) to `ModelNotFound`, 502/503/504 to
  `ProviderUnavailable`, and anything else to `ProviderError`.
  `is_reachable` never raises and uses a 2 s timeout.
- **`ttl` is the configured idle time in seconds; 0 or absent becomes
  `None`** ("never unloads"). `to_running_model` does this. The meaning of 0
  is a reading of the source, unverified.
- **State is passed through.** `RunningModel.state` is the engine's own
  word; the domain never interprets it.
- **The detector never raises.** `detect()` returns `HardwareProfile`
  always. A missing or failing nvidia-smi gives `gpus=()`; an unreadable RAM
  gives `0` (`_read_ram`).
- **One shared 2 s deadline.** `_detect_gpus` computes a deadline once and
  each of the two nvidia-smi calls gets only the time left (`_left`), so the
  pair never waits more than 2 s. The clock is injectable for tests.
- **Two queries, joined by GPU uuid.** `--query-gpu` gives the GPUs,
  `--query-compute-apps` gives processes; `group_processes` and
  `gpu_from_row` join them into `"<pid>:<name>"` strings.
- **Current behaviour, open decision:** if the compute-apps query fails, the
  whole result is `gpus=()`, even though the GPU query worked. Dropping only
  the process list might be better.
- **Fixtures were first built by hand.** They came from the v280 source
  (`internal/server/api.go`, `apigroup.go`, `server.go`). Since the first
  real-server run, four are recorded: `llamaswap_models.json`,
  `llamaswap_running.json`, `llamaswap_running_empty.json` and
  `llamaswap_stream.sse`. The config yaml and the nvidia-smi CSVs are still
  hand-written from the documented formats.

## Not verified against a real server or GPU

- Meaning of `ttl: 0` (still not verified live).
- Whether llama-swap routes ids containing `/` in the unload path (still not
  verified live).
- Confirmed on 2026-12-13 against v280: the `/running`, `/health` and unload
  wire formats, and that unloading a known idle model answers 200.
- Real nvidia-smi output (units, `[N/A]` values, driver string).

The `slow` tests ran against a real server on 2026-12-13 (plan commit 18).

## Open questions

- `GpuInfo` has no validation (the docstring says `vram_used_mb` is at most
  the total, and that indexes are unique, but nothing checks it).
- "Unlisted" models: the port says `running()` is a subset of `available()`.
  A model llama-swap runs but does not list would break that.
- The 60 s read timeout in `LlamaSwapRuntime.__init__` is a guess (connect is
  2 s); unloading waits for the process to stop.

## Things to find in the code

- Which function makes `unload("a/b")` stay inside one path segment, and
  what does it do for `".."`?
- Where does a 404 on `GET /running` become a plain `ProviderError` rather
  than `ModelNotFound`, and why?
- If the first nvidia-smi call takes 1.9 s, how long can the second one
  take, and where is that computed?
- What does `detect()` return if psutil raises, and if nvidia-smi is not
  installed?
- Why does `server_root` strip `/v1`, and which call re-adds it?
- Which contract test would fail if `FakeRuntime.unload` stopped checking
  that the id is known?
