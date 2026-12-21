> Archived text; see CHANGELOG.md for the real status.

### Phase 7: Constrained tuning with designed experiments → `v0.7.0`

Status: **approved 2026-12-19, built on branch `phase-7` (2026-12-20); the pull request is open, not merged, and `v0.7.0` is not tagged.** The user's decisions below were answered on
2026-12-19; the open questions at the end were all accepted as recommended (see "Open
questions", accepted). Research:
[`docs/research/phase-7-parameters.md`](phase-7-parameters.md) (inputs and
outputs) and
[`docs/research/phase-7-experiment-design.md`](phase-7-experiment-design.md)
(experiment design). Decision record: [ADR-0035](../adr/0035-tuning-by-designed-experiments.md).

#### Goal

Find the best server settings of a model for a stated job, by measurement, with few runs.
The user writes an experiment file that names the model, the task, the settings to vary,
the responses to measure, ONE response to maximize (or minimize) and limits on the others
(for example: maximize generation tokens/s with VRAM under 7000 MiB and GPU temperature
under 80 C). Crisol plans a small designed experiment (two-level factorial design with
center points and replicates, from Six Sigma DoE), runs it in short resumable sittings,
analyses it, proposes the best point, confirms it by measurement, checks that quality did
not drop, and only then writes a preset. Everything is a CLI (`crisol tune`); there is no
web UI.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** a local AI platform whose settings are chosen by measurement, not by
  guess (Phase 6 chose the default model from data; Phase 7 chooses the settings).
- **Use case or feature:** a platform feature. It tunes Crisol's own models through its own
  config and endpoint and needs nothing from another project.
- **Smallest capability:** one experiment file, one design, one results CSV, one analysis,
  one chosen point, one preset. No search algorithm, no model of curvature (response
  surfaces), no weighted score.
- **Existing tools considered:** `llama-bench` (different harness, not through the real
  endpoint, kept as a manual cross-check), `pyDOE3`, `statsmodels`, `numpy`, `scipy`
  (rejected: new dependencies for about 400 lines of arithmetic; see ADR-0035).
- **Spikes needed (not done yet, they need the user's GPU and are listed under
  "Spikes"):** S1 cost of changing settings per run, S2 sampling nvidia-smi between stream
  chunks, S3 which of two repeated flags wins, S4 the flags of the pinned build, S5 the KV
  formula against the load log, S6 run-to-run noise with the real settings applier.
- **Definition of done:** below ("Phase 7 DoD").
- **What would make us cut it:** if S6 shows noise so large that no effect under about 5
  percent is visible in a 20-minute block, report that and stop after the measure and
  repeatability pieces; if a setting cannot be applied without root or a container restart,
  that factor is dropped, not worked around; if any piece needs a dependency, stop and ask.

#### How we measure (decided by the user, 2026-12-19)

- The PC is the user's personal machine, so tuning uses FAST runs only. Nothing long runs
  unless the user schedules it; every `tune run` says how long it will take and asks first.
- A block is one sitting of about 20 minutes. A stopped job resumes where it stopped.
- The quality guard uses the fast mode: `crisol bench eval --no-think --limit 20` (about 20
  minutes for three entries), compared with `crisol bench eval compare` on the same items
  against the unchanged setting. It counts as a loss only when the sign test says so;
  otherwise the report says "no loss seen" and that 20 items only catch big drops.
- A short-run result is a hint, never proof, and every table shows its range.

#### Decisions (user, 2026-12-19)

1. **V1 tunes SERVER settings only.** Context size, KV cache type (k and v), batch and
   ubatch size, `--n-gpu-layers`, flash attention, and any raw `llama-server` flag that a
   preset can carry through its `flags` or `context_length`. The factor list is general (a
   factor is a name, a way to turn each level into flags, and its levels), so a future flag
   or model needs no code. Only the lightest model (`qwen3-1.7b-q8_0`) is used for now; the
   design works for any model. Sampling settings (temperature, top_p, ...) are a LATER
   version with their own design, because quality is too noisy at 20 items.
2. **Outputs.** The user picks one or several per experiment from the catalog: generation
   tokens/s, prompt tokens/s, time to first token, load time, VRAM used, VRAM free, the
   estimated KV cache and the extra context tokens that still fit (computed from the GGUF
   header and the context, not measured), GPU power (W), GPU temperature, GPU clocks and
   throttle share, and energy per token (J/token). GPU readings come from polling
   `nvidia-smi` (no sudo) while the model generates.
3. **Choosing the best.** "Maximize (or minimize) ONE response subject to limits on the
   others." A Pareto listing of the measured runs is the secondary view. A weighted
   desirability score is OUT of V1 (it hides weights).
4. **Quality guard.** A candidate is accepted only if the paired sign test shows no loss
   against the unchanged setting on the same items.
5. **Experiment design** (Six Sigma DoE): two-level full or half-fraction factorial with
   center points and replicates, randomized run order inside blocks, a block is one sitting
   so a run can stop and resume, a repeatability check first, a warmup run discarded, a GPU
   cooldown wait, and the start temperature and throttle state recorded per run.
6. **CLI only, fast runs only, no web UI.** The experiment file names the task and its
   guard, so the user can optimize "for one or several parameters" and "for a task".
7. **Standard library only** for design generation, effects, regression and residuals. No
   numpy, scipy or pyDOE3. If something truly needs a dependency, the work stops and asks.
8. **Power limit and clock locks need root: out of scope.** Power and temperature are
   outputs only. If the user sets a power limit by hand, the run record keeps the value it
   found as a condition.

#### What the design rules out (from the research)

- Factors with no effect on this machine are allowed but wasted: `--threads` with all
  layers on the GPU. `tune plan` warns when a factor is a known no-op for the setup.
- Settings that cannot all be true at once are caught before any run (`ubatch` above
  `batch`, a quantized V cache with flash attention off, a corner whose estimated VRAM does
  not fit the card). The user shrinks the range; Crisol never imputes a missing response.
- A categorical factor has no center. Center points take the numeric midpoints; the
  categorical levels cycle through the center points in design order, and the report says
  the curvature test is approximate when a categorical factor exists.
- Aliasing is printed: every effect of a half-fraction carries the label of what it is mixed
  with, and the design's resolution is shown in `tune plan`.

#### How a setting reaches the server (V1 decision)

`tune run` writes ONE scratch preset, `<model>:tune`, through the existing model edit code
(`model_edit`, flags and `context_length`), lets llama-swap reload its config (it does by
itself, ADR-0028), and runs the model under that id. The scratch preset is removed when the
experiment ends and checked for at the next start, so a crash leaves at most one named
preset that `tune plan` reports. `config/models.yaml` is otherwise untouched; the real
preset is written only by `tune apply`. Alternative not chosen: a throwaway llama-swap on
another port (isolated but needs a second config, a container and an adapter; decision in
the open questions). Whether a repeated flag in a preset overrides the base flag is
UNVERIFIED (spike S3); until it is known, a factor on a flag that `shared.base` already
sets edits the base value in the scratch entry instead of repeating it.

#### The experiment file (`config/tune/<name>.yaml`, or any path)

```yaml
name: ctx-kv-batch-1p7b
model: qwen3-1.7b-q8_0
task: chat
seed: 20261219
factors:
  - {name: ctx, kind: numeric, key: context_length, low: 2048, high: 8192, scale: log}
  - {name: batch, kind: numeric, flag: --batch-size, low: 256, high: 2048, scale: log}
  - name: kv_type
    kind: categorical
    levels:
      f16: ["--cache-type-k f16", "--cache-type-v f16"]
      q8_0: ["--cache-type-k q8_0", "--cache-type-v q8_0"]
responses: [gen_tps, vram_used_mb, power_w, gpu_temp_c, energy_j_per_token]
objective:
  maximize: gen_tps
  limits: {vram_used_mb: "<= 7000", gpu_temp_c: "<= 80"}
design: {type: full, center_points: 2, replicates: 2, block: replicate}
measurement:
  case: long          # a case of config/bench/prompts.yaml
  max_tokens: 512     # long enough for several samples
  requests: 3
  warmup_requests: 1
  sample_every_s: 0.25
  cooldown: {gpu_temp_c: 55, timeout_s: 120}
  abort_if_foreign_gpu_mb_over: 300
  block_minutes: 20
guard:
  eval: ifeval        # set for `bench eval`; items fixed at 20, --no-think
  test: sign
```

A level may set several flags (linked flags). `key: context_length` sets the preset's
context. `baseline` defaults to the model's current settings. `design.type` is `full` or
`fraction` (a generator table picks the standard fraction, or the file lists generators).
Unknown keys are refused with the field named.

#### Choose-the-best rule (what `tune choose` does)

1. Fit a straight-line model per response from the coded factor levels plus a block term:
   the main effects and the two-factor interactions that the design can separate. Terms
   below the noise bar (|t| under 2, from the pure error of the replicates and center
   points) are dropped, except main effects of kept interactions.
2. Candidate points are all corners of the factor box that pass the validity checks and fit
   the card.
3. Keep candidates whose PREDICTED response meets every limit. A candidate whose interval
   crosses a limit is marked "tight".
4. The best candidate has the best predicted objective. If its gain over the baseline is
   below the noise bar, the answer is "no distinguishable gain, keep the current setting".
   Ties go to the candidate that changes the fewest factors from the baseline.
5. Warn when curvature is detected, when the best point sits on the edge of the range, or
   when residuals trend with run order (thermal drift).
6. `tune confirm` then runs the best point three times beside the baseline in one block.
   It passes only if the measured values are inside the prediction interval, meet the
   limits, beat the baseline by more than the noise bar, and the quality guard shows no
   loss. Only then may `tune apply` write the preset.
7. The Pareto listing is built from measured means only, flagged "measured, not modeled".

#### Commands

| Command | What it does |
|---|---|
| `crisol tune plan FILE` | Validates the file and prints the design: runs, blocks, resolution, aliasing, invalid corners, time estimate. Runs nothing. |
| `crisol tune noise FILE` | Repeatability run: the baseline several times with a restart each, prints the spread and the smallest effect the design can see. |
| `crisol tune run FILE [--block N] [--max-minutes M] [--yes]` | Runs one block, in order, resuming where it stopped. Asks first and says the GPU must be free. |
| `crisol tune report FILE` | Effects with aliases, interactions, curvature, residuals against run order, per response. |
| `crisol tune choose FILE` | Applies the rule above; prints the best point, the limits, the Pareto listing. Writes nothing. |
| `crisol tune confirm FILE` | Runs the best point three times and the baseline in one block, then the quality guard. |
| `crisol tune apply FILE --name NAME` | After a passing confirmation, writes the preset `<model>:NAME`; never overwrites. |

Results live under `~/.local/share/crisol/tune/<name>-<hash8>/` (`runs.csv`,
`samples.csv`, `applied.csv`); the hash is of the file contents, so changing the design
starts a new folder instead of mixing rows.

#### Files (new unless marked)

- `src/crisol/domain/tuning.py` (entities), `domain/tuning_runs.py` (records), the
  `GpuSensor` port in `domain/ports.py` (modified).
- `src/crisol/application/tuning/`: `design.py`, `fractions.py`, `decode.py`, `checks.py`
  (design); `effects.py`, `fit.py`, `error.py`, `residuals.py`, `repeatability.py`
  (analysis); `predict.py`, `choose.py`, `measured.py`, `verdict.py` (choose);
  `energy.py`, `kv_estimate.py` (derived outputs; `free_vram.py` was dropped as unused in Phase 9); `store.py`,
  `resume.py`, `samples.py` (run store); `scratch_preset.py`, `named_preset.py`; `measure.py`,
  `start_state.py`, `run_one.py`, `block_runner.py`, `noise_run.py` (runner);
  `plan_service.py`, `report_service.py`, `choose_service.py`; `confirm.py`,
  `apply_gate.py`; `tools.py` (the callables the CLI uses).
- `src/crisol/config/experiment_file.py`, `config/tune/ctx-kv-batch.yaml`.
- `src/crisol/infrastructure/sensors/nvidia_smi_sensor.py`,
  `infrastructure/fakes/gpu_sensor.py`.
- `src/crisol/entrypoints/cli/tune.py` and `tune_plan.py`, `tune_run.py`,
  `tune_noise.py`, `tune_report.py`, `tune_choose.py`, `tune_confirm.py`,
  `tune_apply.py`.
- Tests under `tests/unit/...` mirroring those, plus `tests/contracts/sensor_harness.py`
  and `tests/contracts/test_gpu_sensor.py`.
- Modified only by foundation or integration: `domain/ports.py`, `bootstrap.py`,
  `infrastructure/fakes/__init__.py`, `entrypoints/cli/main.py` and `tests/contracts/harness.py`. Modified only by release: `CHANGELOG.md`,
  `README.md`, `docs/architecture.md`, `docs/runtime.md`, `docs/backlog.md`, version.

#### The new port: `GpuSensor` (first used here)

One read of the GPU's live state: power, temperature, SM and memory clocks, utilization,
throttle reasons, memory used and total. Invariants: never raises for a missing tool or
driver (returns `None`), a read takes under 1 second, values are non-negative, and a read
is read-only. It is separate from `HardwareDetector` (which describes the machine once);
`HardwareDetector` is untouched. Fake: `FakeGpuSensor` (scripted samples). Real adapter:
`NvidiaSmiSensor`, one `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` call
per read. Since: 0.7. Contract test over both, in `tests/contracts/test_gpu_sensor.py`.

Sampling is done in the same thread: the measurement reads the sensor between stream
chunks whenever `sample_every_s` has passed, and tags each sample "prefill" (before the
first text) or "decode". No thread is added (the sync rule). Spike S2 checks that this does
not change the server's reported speed.

#### Pieces for parallel build

One foundation commit set, then eight pieces with non-overlapping files in wave 1 (A B C S
D L R P), then three pieces in wave 2 (M V Y), then the four CLI pieces (K1-K4), then
integration, then release. The commit numbers below do not change; only the build order
does (user decision, 2026-12-19). Each piece is
built by one coder in its own git worktree off the branch `phase-7` after the foundation
is merged; pieces are merged into `phase-7` with `git merge --no-ff` (as in Phase 6 Step 2).
A piece touches ONLY the files listed for it. `bootstrap.py`, `CHANGELOG.md`,
`tests/contracts/harness.py`, `infrastructure/fakes/__init__.py`, `entrypoints/cli/main.py`
and every `__init__.py` belong to the foundation (empty packages, created once) or to
integration. A piece imports fakes by module path, never from the registry.

| Piece | Commits | Files (owned) | Depends on | Can run with |
|---|---|---|---|---|
| F Foundation | 112-117 | `domain/tuning.py`, `domain/tuning_runs.py`, `domain/ports.py` (GpuSensor), `application/tuning/tools.py`, all new `__init__.py`, `tests/unit/domain/test_tuning*.py` | none | nothing (first) |
| A Design | 118-122 | `application/tuning/{design,fractions,decode,checks}.py`, `tests/unit/application/tuning/test_design*.py`, `test_fractions.py`, `test_decode.py`, `test_checks.py` | F | B, C, S, D, L, R, P |
| B Analysis | 123-127 | `application/tuning/{effects,fit,error,residuals,repeatability}.py` and their tests | F | A, C, S, D, L, R, P |
| C Choose | 128-131 | `application/tuning/{predict,choose,measured,verdict}.py` and their tests | F | A, B, S, D, L, R, P |
| S Sensors | 132-133 | `infrastructure/sensors/nvidia_smi_sensor.py`, `infrastructure/fakes/gpu_sensor.py`, `tests/contracts/{sensor_harness,test_gpu_sensor}.py`, `tests/unit/infrastructure/test_nvidia_smi_sensor.py` | F | A, B, C, D, L, R, P |
| D Derived outputs | 134-136 | `application/tuning/{energy,kv_estimate}.py` and their tests (`free_vram.py` dropped as unused in Phase 9) | F | A, B, C, S, L, R, P |
| L Loader | 137-140 | `config/experiment_file.py`, `config/tune/ctx-kv-batch.yaml`, `tests/unit/config/test_experiment_file.py` | F | A, B, C, S, D, R, P |
| R Run store | 141-145 | `application/tuning/{store,resume,samples}.py` and their tests | F | A, B, C, S, D, L, P |
| P Presets | 146-148 | `application/tuning/{scratch_preset,named_preset}.py` and their tests (uses `model_edit`, read only) | F | A, B, C, S, D, L, R |
| K1 CLI plan | 149-150 | `entrypoints/cli/tune_plan.py`, `tests/unit/entrypoints/cli/test_tune_plan.py` | F (tools types, fake tools by hand); built after wave 2 | other K pieces |
| K2 CLI run and noise | 151-153 | `entrypoints/cli/{tune_run,tune_noise}.py` and their tests | F; built after wave 2 | other K pieces |
| K3 CLI report and choose | 154-156 | `entrypoints/cli/{tune_report,tune_choose}.py` and their tests | F; built after wave 2 | other K pieces |
| K4 CLI confirm and apply | 157-158 | `entrypoints/cli/{tune_confirm,tune_apply}.py` and their tests | F; built after wave 2 | other K pieces |
| M Runner | 159-163 | `application/tuning/{measure,start_state,run_one,block_runner,noise_run}.py` and their tests | A, D, R, P, S (fake), spikes S1, S2 | V, Y |
| V Services | 164-166 | `application/tuning/{plan_service,report_service,choose_service}.py` and their tests | A, B, C, L, R | M, Y |
| Y Confirm and apply | 167-169 | `application/tuning/{confirm,apply_gate}.py` and their tests | A, C, P, R | M, V |
| I Integration | 170-173 | `bootstrap.py`, `infrastructure/fakes/__init__.py`, `entrypoints/cli/{main,tune}.py`, `tests/unit/test_bootstrap.py`, `tests/integration/test_tune_flow.py` | every piece | nothing |
| Z Release | 174-175 | `README.md`, `docs/*`, `CHANGELOG.md`, `pyproject.toml`, `src/crisol/__init__.py` | I | nothing |

Dependency graph: `F` then wave 1 (`A B C S D L R P`, all parallel) then wave 2 (`M V Y`,
parallel; `M` also waits for spikes S1 and S2) then the CLI pieces (`K1 K2 K3 K4`, parallel,
built after wave 2 and just before `I`) then `I` then `Z`. The practical number of coders is
four to six, with the small pieces (S, D, L, P) given to whoever finishes first.

Reviews (user decision, 2026-12-19): `crisol-reviewer`, `docs-auditor`, the walkthrough and
the checkpoint reports run ONCE, at the end of the branch. Between waves the coordinator
runs `make check`, `make mutate` on the changed modules and the `mutation-checker` agent on
the merged branch.

#### Spikes (on the user's GPU, free, one sitting; docs-only commits, unnumbered)

Recorded in `docs/research/phase-7-spikes.md` before `M` merges. None of them is a
precondition for wave 1.

- **S1** Cost of one setting change with the scratch preset: seconds from `model set` to the
  first token, and whether the config reloads without a restart. Cut: if over 60 s for
  the 1.7B, the block holds fewer runs and the plan says so.
- **S2** One nvidia-smi read between stream chunks every 0.25 s: its own duration, and
  whether the server-reported tokens/s changes with and without it (20 reads each).
- **S3** Which of two repeated flags wins in this llama-server (b13119).
- **S4** The flag names and defaults of b13119 (`--help` inside the container), for the
  factor examples and the invalid-pair table.
- **S5** The KV formula against the "KV buffer size" load log line for three contexts.
- **S6** Noise: the baseline five times with a restart each, with the real applier;
  gives the CV and the smallest visible effect.

#### Commits (numbering continues after 111; 112 and up are free)

Each commit is one behavior, test first. The only port is `GpuSensor` (contract test in
commits 132-133). Titles are proposals.

*F Foundation:*

112. `chore(tuning): empty packages so parallel pieces never share an __init__`
113. `feat(domain): tuning entities (factor, level, response, design, objective, limit, guard)`
114. `feat(domain): response catalog with unit, default goal, source and noise class`
115. `feat(domain): planned run, run record, sensor sample and fitted model records`
116. `feat(domain): GpuSensor port`
117. `feat(application): tune tool bundle (the callables the CLI calls)`

*A Design:*

118. `feat(tuning): coded full factorial with replicates and center points`
119. `feat(tuning): half-fraction designs with their resolution and alias labels`
120. `feat(tuning): blocks by replicate and seeded randomization inside a block`
121. `feat(tuning): decode coded runs into flags and context (log scale, linked flags)`
122. `feat(tuning): design checks (invalid pairs, run count, time estimate)`

*B Analysis:*

123. `feat(tuning): main and two-factor effects with alias labels`
124. `feat(tuning): least squares fit with a block term, stdlib only`
125. `feat(tuning): pure error, t ratios from a table and a curvature test`
126. `feat(tuning): residuals against run order with a drift flag`
127. `feat(tuning): repeatability statistics and the smallest visible effect`

*C Choose:*

128. `feat(tuning): predict a response with its interval at a coded point`
129. `feat(tuning): choose the best corner within limits, fewest changes on ties`
130. `feat(tuning): best measured setting within limits and the Pareto listing`
131. `feat(tuning): confirmation verdict against the prediction interval`

*S Sensors:*

132. `feat(infra): FakeGpuSensor and the GpuSensor contract test`
133. `feat(infra): NvidiaSmiSensor reads power, temperature, clocks, throttle and memory`

*D Derived outputs:*

134. `feat(tuning): energy per token and phase means from timed samples`
135. `feat(tuning): KV cache size from the GGUF header, cache types and context`
136. `feat(tuning): free VRAM and the extra context tokens that still fit` (dropped as unused in Phase 9)

*L Loader:*

137. `feat(config): experiment file schema and loader`
138. `feat(config): limits and goals parsed from text ("<= 7000")`
139. `feat(config): validation names the field; unknown keys refused`
140. `feat(config): experiment hash and the shipped example file`

*R Run store:*

141. `feat(tuning): runs.csv header derived from the experiment, header is the schema`
142. `feat(tuning): append one run per write and read it back by name`
143. `feat(tuning): resume, the planned runs not done yet, failed runs kept`
144. `feat(tuning): samples.csv beside the runs`
145. `feat(tuning): a header from another experiment is refused, hash named`

*P Presets:*

146. `feat(tuning): scratch preset id reserved, a leftover reported and cleaned`
147. `feat(tuning): apply a run's flags and context to the scratch preset`
148. `feat(tuning): write the chosen settings as a named preset, never overwrite`

*K1 to K4 CLI (against fake tools; wiring is integration):*

149. `feat(cli): tune plan prints the design, blocks and time estimate`
150. `feat(cli): tune plan refuses an invalid file and names the field`
151. `feat(cli): tune run asks first and says the GPU must be free`
152. `feat(cli): tune run --block, --max-minutes and resume messages`
153. `feat(cli): tune noise prints the spread and the smallest visible effect`
154. `feat(cli): tune report effects, interactions and curvature tables`
155. `feat(cli): tune report residual and drift notes`
156. `feat(cli): tune choose prints the best point, limits and the Pareto listing`
157. `feat(cli): tune confirm`
158. `feat(cli): tune apply asks, refuses without a passing confirmation`

*M Runner (wave 2):*

159. `feat(tuning): measure one run with the sensor read between stream chunks`
160. `feat(tuning): cooldown wait and start state (temperature, throttle, foreign GPU use)`
161. `feat(tuning): run one planned run (apply, warm up, measure, record)`
162. `feat(tuning): run a block in order, stop on Ctrl-C or the time budget`
163. `feat(tuning): repeatability run and worst-corner feasibility run`

*V Services (wave 2):*

164. `feat(tuning): plan service (file to design report)`
165. `feat(tuning): report service (runs to effects, curvature, residuals)`
166. `feat(tuning): choose service (runs to best point and Pareto)`

*Y Confirm and apply (wave 2):*

167. `feat(tuning): confirmation plan, the best point three times and the baseline in one block`
168. `feat(tuning): quality guard from the paired sign test of bench eval`
169. `feat(tuning): apply gate, applied.csv records evidence and file hash`

*I Integration:*

170. `feat(bootstrap): build the tune tools from the pieces`
171. `feat(cli): register the tune group; export the new fakes`
172. `test: whole tune flow on fakes (plan, run, report, choose, confirm, apply)`
173. `test(slow): one block against a throwaway llama-swap on another port` (never the
     user's stack on 8080; needs the GPU free)

*Z Release:*

174. `docs: runtime.md tuning procedure, architecture.md, README, backlog; ADR-0035 accepted`
175. `chore: CHANGELOG and version 0.7.0`

#### One branch, one PR

ONE branch and ONE PR, `phase-7`, with the worktree pieces merged into it (`--no-ff`).
Reason: `bootstrap.py`, `CHANGELOG.md`, the fakes registry and `main.py` are shared; with
stacked PRs each piece's PR would change them and conflict. Phase 6 Step 2 used this
method and it worked. The foundation goes in first, so every worktree starts from the same
base. Alternative not chosen: one PR per piece stacked on the foundation. It gives smaller
reviews but about fifteen PRs, repeated rebases over the shared files, and a CI run per
piece with nothing usable until the last merge.

#### Checkpoints

Decision of 2026-12-19: the full review (`crisol-reviewer`, `docs-auditor`, walkthrough
in `docs/walkthrough/`, checkpoint report) runs ONCE, at the end of the branch. At A and B
the coordinator only runs `make check`, `make mutate FILES=<changed modules>` and the
`mutation-checker` agent on the merged branch, and fixes what they find.

- **A:** 112-148 (foundation and wave 1). CI green on GitHub, `make check`, `make mutate`,
  `mutation-checker`.
- **B:** 159-169 (wave 2) and the CLI pieces 149-158 (built after wave 2), after spikes S1
  and S2; same checks.
- **C:** 170-175 (integration and release `v0.7.0`): CI green, then the full review once
  (`crisol-reviewer`, `docs-auditor`, walkthrough, report). Commit 173 and the real
  experiment need the user's GPU free; the user leaves the PC for them and is told when it
  is free again. The first real experiment (which factors, which model) is the user's
  choice and is not part of this phase's commits.

#### ADRs

- ADR-0035 (written with this plan): tuning by designed experiments, what V1 covers, no
  dependency, CLI only, the choose-the-best rule.

#### Phase 7 DoD

The template in `docs/dod.md`, plus:
- [x] Spikes S1-S7 recorded in `docs/research/phase-7-spikes.md` (S5, S6 and S7 recorded on 2026-12-20 after the release; see the 0.7.1 notes)
- [ ] `GpuSensor` has a contract test over the fake and the nvidia-smi adapter
- [ ] No unit test asserts on model output; design and analysis tests use hand-computed
      numbers (a published 2^3 example checked by hand) and seeded randomization
- [ ] No new dependency (`uv.lock` unchanged apart from the package version)
- [ ] An interrupted block resumes without repeating a finished run (tested)
- [ ] `tune apply` cannot write a preset without a passing confirmation (tested)
- [ ] `make check` green, CI green on GitHub
- [ ] `mutate`, `crisol-reviewer`, `mutation-checker`, `docs-auditor` and a walkthrough at
      each checkpoint
- [x] `docs/runtime.md` has the tuning procedure and the measured noise of this machine (done 2026-12-20, spike S6; one problem found: the shipped example marked every run dirty; fixed in 0.7.1)
- [ ] Backlog updated (sampling settings design, response surfaces, desirability score,
      more models, power limit by hand)

#### Risks

- **Thermal drift** looks like a factor effect. Mitigation: randomize inside blocks,
  cooldown wait, record start temperature and throttle per run, residuals against run
  order, a repeated baseline at the end of a block.
- **Short replies and slow sampling:** a 128-token reply lasts about 1.2 s. Mitigation:
  `max_tokens` 512 and several requests per run (S2 decides the interval).
- **Noise hides small effects:** only large effects will show. Mitigation: the
  repeatability run states the smallest visible effect before the experiment is run, and
  the report never calls a smaller one real.
- **The quality guard is weak:** 20 items catch only big drops. The report says so, and
  the guard is a veto, not evidence of "no harm".
- **Linear model on a bending response** (throughput saturates with batch size). Center
  points flag it; the choose step warns and does not extrapolate beyond the box.
- **VRAM cliffs:** a corner that does not fit gives no response. Mitigation: the worst
  corner is checked first with the fit estimate, then run once; the range shrinks, no
  imputation.
- **Editing `models.yaml` during a run:** a crash can leave the scratch preset. Mitigation:
  one reserved id, cleaned at start, reported by `tune plan`.
- **The user's other work on the PC** changes noise and temperature. Mitigation: the
  baseline VRAM and foreign GPU use are checked before each run; a run that starts dirty
  is marked and excluded from the fit, not silently kept.
- **Flag names differ between builds:** the levels in the shipped example are checked
  against b13119 (S4); the file stores the build id of each run.
- **KV estimate** comes from a formula and was checked against the load log in S5 (exact once the context is rounded up to 256). It is labeled
  "estimated" in every table.
- **Scope growth:** no weighted score, no response surfaces, no sampling factors, no
  second GPU, no multiple models at once. Each can be a later phase.

#### Out of scope

Sampling settings, response surface and steepest-ascent designs, Plackett-Burman and
definitive screening designs, a weighted desirability score, changing the power limit or
clocks (root), any web UI, tuning several models in one experiment, long unattended runs,
CPU temperature and RAM as outputs, speculative decoding as a factor until S4 has checked
its flags (it is still reachable as raw flags), and any dependency.

#### Open questions for the user (all accepted as recommended, 2026-12-19)

The user accepted every recommendation below: scratch preset `<model>:tune`, the
defaults, `applied.csv` in the tune folder, the baseline rule, the guard rule, the limits
rule, dirty starts excluded, the command names, and the first experiment (context size, KV
type and ubatch for chat on `qwen3-1.7b-q8_0`).

1. **How a setting reaches the server.** Plan: the scratch preset `<model>:tune` edited in
   `models.yaml` (reuses all existing code, reloads by itself) versus a throwaway llama-swap
   on another port (no edits to the user's file, but a second config and container).
   Recommendation: the scratch preset; revisit if S1 shows it is slow or fragile.
2. **Command names.** `crisol tune plan|noise|run|report|choose|confirm|apply`.
   Recommendation: keep them.
3. **Defaults** (all overridable in the file): requests per run 3, `max_tokens` 512,
   sample every 0.25 s, 2 center points, 2 replicates, block 20 minutes, cooldown to 55 C
   with a 120 s timeout, abort when other programs hold over 300 MiB of GPU memory.
   Recommendation: accept; S2 and S6 will correct them with data.
4. **Where the evidence lives.** In the tune folder (`applied.csv` with the file hash and
   the confirmation numbers), not in `models.yaml`, which keeps no comments.
   Recommendation: accept.
5. **The baseline** is the model's current settings, unless the file names one.
   Recommendation: accept.
6. **Guard strictness.** The guard vetoes a candidate when the sign test finds it worse at
   p under 0.05, and always prints the item counts. Recommendation: accept; a stricter
   rule would block everything at 20 items.
7. **Temperature and power as limits** use the maximum and the mean of the decode samples
   respectively. Recommendation: accept; say so in every table.
8. **Dirty starts.** A run that starts with foreign GPU use (memory in use before our model
   loads; growth after that baseline is not detected) is marked and excluded, and the
   block continues (the alternative is to stop the block). Recommendation: exclude and
   continue, and tell the user at the end.
9. **First experiment.** Which three or four factors and which job to run first (the plan
   suggests context size, KV type and ubatch for chat on the 1.7B). Needs the user's
   choice and a free GPU.
10. **Order after this phase** (user, 2026-12-20): Phase 10 (`v0.8.0`), then Phase 9
    (`v0.9.0`), then a backlog review.

