# ADR-0035: Tuning by designed experiments

- Status: Accepted
- Date: 2026-12-19 (accepted 2026-12-20)

## Context

Crisol runs models on one 8 GB card, and the server flags (context size, KV
cache type, batch sizes, flash attention, GPU layers) decide speed, memory,
power and heat. Today they are set by hand and checked with `crisol bench`.
The user wants to find the best settings for a job, optimizing one or several
outputs, for any future model, on a personal PC where only short runs are
acceptable (decisions of 2026-12-19). Research:
`docs/research/phase-7-parameters.md` (what can be changed and measured) and
`docs/research/phase-7-experiment-design.md` (design and analysis).

Alternatives considered:

- **One factor at a time.** It misses interactions (a bigger batch may help
  only with one cache type) and uses runs poorly: in a 2^3 design every run
  helps estimate all three main effects.
- **Automatic search** (grid, random, Bayesian). A grid over five factors is
  too many runs for a 20-minute sitting. Random and Bayesian search give a
  winner but no effects, no noise estimate and no reason a person can check.
- **A weighted score of all outputs** (desirability). One number, but the
  weights and shapes hide the trade-offs.
- **A library** (`pyDOE3`, `statsmodels`, `numpy`, `scipy`). They add
  dependencies for about 400 lines of arithmetic that the standard library
  covers.

## Decision

1. **Designed experiments.** Phase 7 adds `crisol tune`. The user writes an
   experiment file (model, task, factors, responses, one objective with
   limits, a quality guard). Crisol generates a two-level full or half-fraction
   factorial design with center points and replicates, runs it in blocks that
   are one sitting each (about 20 minutes, resumable), in randomized order
   inside a block, after a repeatability run, with a discarded warmup, a GPU
   cooldown wait, and the start temperature and throttle state recorded per
   run.
2. **V1 covers server settings only.** A factor is a name, levels and the
   llama-server flags (or the context length) each level sets, so a new flag
   or model needs no code. Sampling settings are a later version: quality is
   too noisy at 20 items to be a response.
3. **Outputs.** The user picks from a catalog: generation and prompt speed,
   time to first token, load time, VRAM used and free, estimated KV cache and
   the context tokens that still fit, GPU power, temperature, clocks and
   throttle share, and energy per token. GPU readings come from `nvidia-smi`
   (no root), read between stream chunks in the same thread. A new
   `GpuSensor` port, with a fake and a contract test, serves them.
4. **Choose the best by a rule, not a score.** Maximize or minimize ONE
   response subject to limits on the others. Fit a straight-line model per
   response, evaluate the corners of the factor box that are valid and fit the
   card, keep those whose prediction meets every limit, take the best, and
   keep the current setting when the gain is under the noise bar. A Pareto
   listing of measured means is a second view. A weighted desirability score
   is out of V1.
5. **Confirm, then guard, then write.** The best point is run three times
   beside the baseline in one block; the measured values must fall inside the
   prediction interval and meet the limits. Quality is checked with the paired
   sign test of `bench eval compare` on the same items; a loss vetoes the
   candidate, and the report says that 20 items catch only big drops. Only
   then does `tune apply` write a preset, and it never overwrites one.
6. **Standard library only, CLI only, fast runs only.** Designs, effects,
   least squares, residuals and a t table are small pure functions. If a
   dependency ever becomes necessary, work stops and a new ADR is written.
   There is no web UI. Changing the power limit or clocks needs root and is
   out of scope; power and temperature are outputs.
7. **Settings reach the server through one scratch preset**
   (`<model>:tune`, edited with the existing model edit code and reloaded by
   llama-swap), removed at the end. The user accepted this on 2026-12-19
   (plan, Phase 7, open question 1). Spike S1 showed a reload costs 2 to 3 s.

## Consequences

- Few runs give effects, interactions, a noise estimate and a curvature
  warning; the user can read why a point was chosen.
- Only large effects are visible with short runs and few replicates. The
  repeatability run states the smallest visible effect before the experiment.
- A two-level model can mislead when a response bends. Center points warn;
  response surface designs are a later phase.
- Half-fractions alias effects. The tool prints the aliases and the
  resolution.
- A corner that does not fit in VRAM gives no response, so the range is
  shrunk beforehand; nothing is imputed.
- The 20-item guard is a veto, not proof that quality is unchanged.
- The tune folder under `~/.local/share/crisol/tune/` holds the evidence for a
  preset; `models.yaml` gets the preset only.
- A run edits the user's `models.yaml` while it works (one scratch preset);
  a crash can leave it, and `tune plan` reports and cleans it.
- New port `GpuSensor` (since 0.7); the existing `HardwareDetector` is
  unchanged.

## Addendum (0.7.1): the meaning of "foreign"

"Foreign GPU memory" is the memory in use before our scratch model loads.
The run unloads every model, waits until the reading stops falling (at most
5 s, so a model that is still being freed is not counted), and keeps that
value as the foreign use; the limit `abort_if_foreign_gpu_mb_over` applies
to it. The scratch model's own memory is never counted. A program that
starts using the GPU after that baseline is not detected. The first
version compared the memory in use after the load, which made the shipped
limit of 300 MiB unusable.
