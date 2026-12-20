# Walkthrough: `crisol tune` (Phase 7, v0.7.0)

Plan commits 112-175 on branch `phase-7`. `crisol tune` finds better
llama-server settings for a model by designed experiments (ADR-0035): you
write an experiment file, Crisol runs a two-level factorial design on the
GPU, fits a straight-line model per response, picks the best corner by a
rule, confirms it, and only then writes a preset.

Everything below is read from the committed code. Anything that needs a real
server or GPU is marked "unverified" and traced to the spikes page.

## The big picture

```mermaid
flowchart LR
    file["experiment file (YAML)<br/>config/experiment_file.py"] --> plan
    subgraph cli ["entrypoints/cli"]
        plan["tune plan / noise / run /<br/>report / choose / confirm / apply"]
    end
    plan --> app
    subgraph app ["application/tuning"]
        design["design.py<br/>blocks, randomized runs"]
        runner["run_one.py + block_runner.py<br/>one run, resumable"]
        analysis["effects, fit, residuals,<br/>predict, choose, verdict"]
        confirm["confirm_service.py<br/>confirm_store.py"]
        gate["apply_gate.py<br/>apply_service.py"]
        scratch["scratch_preset.py<br/>reload_check.py"]
    end
    runner --> scratch
    runner -->|GpuSensor| sensor["sensors/nvidia_smi_sensor.py"]
    scratch -->|edit models.yaml| presets["model edit code"]
    runner -->|"/props, /running (httpx)"| state["llamaswap/server_state.py"]
    analysis --> store["store.py<br/>runs.csv, samples.csv"]
    confirm --> json["confirm.json"]
    gate --> applied["applied.csv + new preset"]
```

Layers touched: `domain` (new `tuning.py`, `tuning_catalog.py`,
`tuning_runs.py`, and the `GpuSensor` port in `ports.py`), `application/tuning/`
(about 45 modules), `config` (`experiment_file.py`, a setting for the tune
folder), `infrastructure` (`sensors/`, `llamaswap/server_state.py`,
`fakes/gpu_sensor.py`), `entrypoints/cli/tune*.py`, and `bootstrap.py`
(`build_tune_tools`, `build_tune_parts`).

## Reading order

1. [ADR-0035](../adr/0035-tuning-by-designed-experiments.md): the decision
   and the alternatives that were rejected.
2. [domain/tuning.py](../../src/crisol/domain/tuning.py),
   [tuning_runs.py](../../src/crisol/domain/tuning_runs.py): the vocabulary
   (experiment, factor, design, run record). Pure data.
3. [domain/ports.py](../../src/crisol/domain/ports.py): `GpuSensor`, the only
   new port.
4. [config/experiment_file.py](../../src/crisol/config/experiment_file.py):
   YAML to `Experiment`. Example: `config/tune/ctx-kv-batch.yaml`.
5. [design.py](../../src/crisol/application/tuning/design.py): `build_design`,
   then `randomize` and `number_runs`.
6. [run_one.py](../../src/crisol/application/tuning/run_one.py): `run_one`,
   `attempt`, `wait_for_reload`. Then
   [scratch_preset.py](../../src/crisol/application/tuning/scratch_preset.py)
   and [reload_check.py](../../src/crisol/application/tuning/reload_check.py).
7. [nvidia_smi_sensor.py](../../src/crisol/infrastructure/sensors/nvidia_smi_sensor.py)
   and [server_state.py](../../src/crisol/infrastructure/llamaswap/server_state.py).
8. [store.py](../../src/crisol/application/tuning/store.py): the CSV schema and
   resume.
9. Analysis: [effects.py](../../src/crisol/application/tuning/effects.py),
   [fit.py](../../src/crisol/application/tuning/fit.py) (`fit_linear`),
   [predict.py](../../src/crisol/application/tuning/predict.py),
   [choose.py](../../src/crisol/application/tuning/choose.py)
   (`choose_best`), [verdict.py](../../src/crisol/application/tuning/verdict.py)
   (`confirm_verdict`).
10. [confirm_service.py](../../src/crisol/application/tuning/confirm_service.py),
    [confirm_store.py](../../src/crisol/application/tuning/confirm_store.py),
    [apply_gate.py](../../src/crisol/application/tuning/apply_gate.py)
    (`check_gate`, `apply_preset`, `append_applied`).
11. [entrypoints/cli/tune.py](../../src/crisol/entrypoints/cli/tune.py) and the
    `tune_*.py` files beside it, then `bootstrap.py`.

Tests: unit tests mirror these paths; `tests/integration/test_tune_flow.py`
runs the whole flow on fakes, and `tests/integration/test_live_tune_block.py`
is the `slow` live test.

## Decisions worth understanding

- **Designed experiments, not search.** Full or half-fraction factorial with
  center points and replicates, in blocks of about one sitting, resumable.
  You get effects, a noise estimate and a reason a person can check. Rejected:
  one factor at a time, grid/Bayesian search, weighted score (ADR-0035).
- **A rule, not a score.** Maximize or minimize one response under limits on
  the others (`choose_best`); keep the current setting if the gain is under the
  noise bar.
- **Settings reach the server through one scratch preset**, `<model>:tune`
  (`scratch_preset.py`), edited with the existing model-edit code and removed
  at the end. A crash can leave it; `tune plan` reports and cleans leftovers
  (`find_leftovers`, `clean_leftovers`).
- **Evidence stays outside `models.yaml`.** The tune folder holds `runs.csv`,
  `samples.csv`, `confirm.json` and `applied.csv`. `models.yaml` gets only the
  preset.
- **Confirm, guard, then write.** `confirm.json` stores the confirmation
  (`save_confirmation` / `load_confirmation`). `check_gate` refuses to apply
  unless it passed, `apply_preset` never overwrites an existing preset, and
  `append_applied` records the file hash and the confirmation in `applied.csv`.
- **`GpuSensor` is the only new port.** `read()` returns a reading or `None`,
  never raises, under 1 s. It has a fake (`fakes/gpu_sensor.py`) and a
  contract test (`tests/contracts/test_gpu_sensor.py`). It is separate from
  `HardwareDetector`, which describes the machine once.
- **The reload check is an httpx function, not a port.** `ask` in
  `server_state.py` reads `/props` and `/running`; `reload_check.setting_in_force`
  compares the answer with the setting. Reason: spike S1, a request sent right
  after the rename can be served by the old process.
- **Standard library only.** Least squares, t table and designs are small pure
  functions (`statistics` is used in `effects.py`, `measure.py`,
  `repeatability.py`, `error.py`). If a dependency ever becomes necessary, work
  stops for a new ADR.
- **Unwired tools fail loudly.** `tools.py` / `tune_tools.py` carry messages
  for tools not wired; `bootstrap.py` is the only place adapters are built.

## Spikes (docs/research/phase-7-spikes.md)

Run once on the owner's GPU with a throwaway llama-swap and the 1.7B model.
S5, S6 and S7 were recorded afterwards and the two problems they showed were
fixed in 0.7.1.

- **S1, cost of a setting change:** about 2 to 3 s per change; the reload wait
  is a 2 s poll. The runner must wait for the reload before the first request.
- **S2, cost of a sensor read:** about 19 ms; no visible change in tokens/s at
  one read per 0.25 s. Long requests (many reads) not tested.
- **S2b, GPU power:** `power.draw` is `[N/A]` on this machine. The sensor falls
  back to the `Avg` of the "Power Samples" block of `nvidia-smi -q -d POWER`
  (`parse_power_samples`). It lags about 1.2 s, so short requests read low.
- **S3, repeated flags:** the last one wins, silently. The invalid-pair check
  should still avoid duplicates.
- **S4, flag names of b13119:** there is no `--mlock` or `--no-mmap`; use
  `--load-mode`. Which pairs fail to load is not known.
- **S5, KV formula:** the estimate matches the server's load log exactly
  (f16, q8_0, q4_0 and a mixed pair, at 2048, 4096 and 16384). The context
  is rounded up to 256 first (fixed in 0.7.1).
- **S6, noise:** tokens/s sd 1.0 %, a setting change costs about 2.9 s; see
  `docs/runtime.md`. It also showed that the foreign-memory check counted the
  scratch model's own memory; fixed in 0.7.1 (foreign is the memory in use
  before our model loads).
- **S7, `/props` context size:** recorded: the server pads the context to a
  multiple of 256 with flash attention on and off, and `context_matches`
  accepts it.

Also unverified: the 8B model, the failure path of a flag the model cannot
load with, and other GPUs or drivers.

## Known limits of the analysis

From `docs/runtime.md`, "Known limits of the analysis":

- The pure-error noise estimate ignores the block term; it can hide a real
  effect.
- Effects are kept at |t| >= 2, while the report's effect bar uses the exact t;
  they can disagree near the edge.
- The quality guard at 20 items vetoes only large losses (5-0 gives p = 0.0625).
- The verdict compares the mean of 3 confirmation runs with an interval from a
  single observation.
- Energy for short requests reads low (power smoothed over about 2.4 s).
- The block is a numeric column in the model, not a category.
- `Experiment.baseline` cannot be loaded from the experiment file yet.

## Mutation backlog (docs/research/phase-7-mutation-backlog.md)

`make mutate` over 58 modules left 293 survivors; the fix batch cleared
`domain.tuning`, `tools`, `domain.tuning_runs` and `config.settings`, leaving
about 167 named survivors (8 known equivalent, in `experiment_file`). Not
worked on: `fit` (30), `fractions` (19), `store` (18), `bootstrap` (14),
`samples`, `residuals`, `effects`, and others. The final `mutation-checker` was
stopped before it reported, so `design`, `effects`, `decode`, `checks`,
`fractions`, `choose`, `predict`, the choose-verdict-confirm-apply chain,
resume, and the sensor's power fallback are reviewed by hand only. Resume
commands are in the backlog page.

## Things to find in the code

- Where does a run wait for the server to really use the new setting, and what
  happens if it never does? (`wait_for_reload` in `run_one.py`)
- What makes `tune apply` refuse, and where is the evidence written?
  (`check_gate`, `append_applied` in `apply_gate.py`)
- What does the sensor do when `power.draw` is `[N/A]`?
  (`nvidia_smi_sensor.py`)
- How does a half-run experiment resume without repeating a run?
  (`store.read_runs`, `resume.py`)
- Which test would fail if `context_matches` stopped accepting the padded size?
  (`tests/unit/application/tuning/`)
- Where is a leftover `<model>:tune` preset detected and removed?
  (`scratch_preset.py`, `tune_plan.py`)
