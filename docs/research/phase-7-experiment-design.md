# Phase 7 research: designed experiments for finding an optimum preset

Status: research, 2026-12-19. Nothing here is decided. It feeds the Phase 7
plan. Branch `docs/phase-7-plan`.

## 0. Summary

- Use a small two-level factorial design (full, or half-fraction) with center
  points and replicates. It finds main effects and interactions with 8 to 30
  runs. One-factor-at-a-time (OFAT) does not.
- Randomize the run order inside blocks. Keep each block to one sitting
  (about 20 minutes). A block is a unit that can be resumed.
- Report each response alone first. Combine them only at the end, with a
  simple rule: maximize one response subject to limits on the others. Use
  desirability only as an optional extra.
- Everything needed (designs, effects, simple regression, residual checks)
  fits in the standard library, about 300 to 450 lines. A dependency is not
  needed for Phase 7. p-values are the only awkward part (see section 4).
- Quality scores (20 items) are too noisy to optimize. Treat them as a guard:
  a non-inferiority check, not a response to maximize.

## 1. DoE basics, with the minimum math

Sources: NIST/SEMATECH e-Handbook, chapter 5 "Process Improvement"
(https://www.itl.nist.gov/div898/handbook/pri/pri.htm; section 5.3 "Choosing
an experimental design": https://www.itl.nist.gov/div898/handbook/pri/section3/pri3.htm).
Fetched pages gave only tables of contents for some sections, so statements
below that come from general knowledge of DoE are marked "(general)".

### 1.1 Words

| Term | Meaning | Crisol example |
|---|---|---|
| Factor | An input you set | context size, KV cache type, batch size, temperature |
| Level | A value of a factor | ctx 2048 or 8192 |
| Response | An output you measure | tokens/s, VRAM, power, temperature |
| Run | One setting of all factors plus its measurement | one llama-server start + bench |
| Replicate | Repeating the whole run (not just re-measuring) | restart server, measure again |
| Randomization | Shuffle run order | protects against thermal drift |
| Block | A group of runs done together (one sitting) | one 20 minute session |
| Center point | All numeric factors at the midpoint | ctx 4096, batch 512 |

Code the levels as -1 (low) and +1 (high). Center is 0. All the math below
uses coded levels.

### 1.2 Why not one factor at a time

OFAT changes one factor and keeps the rest at a baseline. Problems:

- It misses interactions. Example: a bigger batch may raise tokens/s only
  when the KV cache is f16 and not when it is q8_0. OFAT never tests that
  corner.
- It uses runs inefficiently. In a 2^3 factorial every run helps estimate all
  three main effects (each effect is a mean of 4 runs versus the mean of the
  other 4). In OFAT each effect is a difference of 2 runs.
- It can stop at a false optimum (general).

### 1.3 Full factorial 2^k

All combinations of k factors at 2 levels: 2^k runs.

| k | runs | what you can estimate |
|---|---|---|
| 2 | 4 | 2 main effects, 1 interaction |
| 3 | 8 | 3 main, 3 two-factor, 1 three-factor |
| 4 | 16 | 4 main, 6 two-factor, ... |
| 5 | 32 | too big for one sitting |

Effect of factor A = (mean response at A+) - (mean response at A-).
Interaction AB effect = mean of response where A*B = +1 minus where A*B = -1.
That is all the math for the main analysis.

### 1.4 Fractional factorial 2^(k-p), aliasing, resolution

Run only a fraction (1/2, 1/4) of the full design. The price is aliasing:
some effects cannot be told apart. Example 2^(3-1): set C = A*B. Then the
effect of C is mixed with the AB interaction. NIST shows exactly this
construction (https://www.itl.nist.gov/div898/handbook/pri/section3/pri3342.htm).

Resolution tells how bad the mixing is (general, standard definition):

| Resolution | Main effects aliased with | 2-factor interactions aliased with | Use |
|---|---|---|---|
| III | 2-factor interactions | main effects | screening only; assume interactions small |
| IV | 3-factor interactions (fine) | other 2-factor interactions | screening with some interaction info |
| V | 4-factor (fine) | 3-factor (fine) | full model of main + 2-factor effects |

Typical choices for tiny budgets:

| Factors | Design | Runs | Resolution |
|---|---|---|---|
| 3 | 2^3 full | 8 | full |
| 4 | 2^(4-1) | 8 | IV |
| 5 | 2^(5-1) | 16 | V |
| 5 | 2^(5-2) | 8 | III |
| 6 | 2^(6-2) | 16 | IV |
| 6 | 2^(6-3) | 8 | III |
| 7 | 2^(7-4) | 8 | III |

(Run and resolution values are standard; I did not verify each one on the
NIST summary page, which is
https://www.itl.nist.gov/div898/handbook/pri/section3/pri3342.htm only for
the 2^(3-1) case.)

If a screening result is confusing, a foldover (rerun with all signs flipped)
de-aliases main effects from two-factor interactions (general). It costs
another 8 runs, so it is a natural second sitting.

### 1.5 Screening designs

- Plackett-Burman (PB): 12, 20, 24 ... runs for up to N-1 two-level factors.
  Main effects only, heavily aliased with interactions (resolution III).
  Good when there are 6 to 11 candidate factors and you only want to know
  which 2 or 3 matter.
- Definitive screening design (DSD): 3 levels per factor, 2k+1 runs (13 runs
  for 6 factors, plus a few more to be safe). Main effects are not aliased
  with any 2-factor interaction, and quadratic effects can be detected. It is
  attractive for numeric factors. It is awkward for categorical factors (they
  stay 2-level, which needs the extended version). It needs a published
  construction table; the code is not trivial. I could not verify a
  stdlib-friendly recipe. Not recommended for the first version.

For Crisol, 2^(k-p) with k up to 6 is enough. PB adds little over a
resolution III fraction when k is 3 to 7, so skip PB in version 1.

### 1.6 Center points and curvature

A 2-level design assumes straight lines between levels. Add center points to
test this: if the mean at the center differs from the mean of the corner
runs, there is curvature. Also, replicated center points give a cheap
estimate of pure error (noise) (general).

Limits:

- Center points detect curvature but do not say which factor curves.
- A categorical factor (KV cache type: f16 vs q8_0) has no midpoint. Run the
  center points of the numeric factors once at each category (see the worked
  example). The curvature test then is only approximate.
- An 8-run design without center points cannot estimate curvature at all.

### 1.7 Response surface methods (RSM)

Used after screening, to model curvature near the optimum.

| Design | Factors | Levels | Runs (k=3) | Note |
|---|---|---|---|---|
| Central composite (CCD) | 2-6 | 5 (axial points beyond the cube) | 8 + 6 + center (about 15-20) | axial points may go out of the allowed range |
| Box-Behnken | 3+ | 3 | 12 + center (about 15) | never tests the corners; stays inside the box |
| Face-centered CCD | 2-6 | 3 | 8 + 6 + center | axial points on the cube faces; safe ranges |

Fit y = b0 + sum(bi xi) + sum(bii xi^2) + sum(bij xi xj). With k=3 that is 10
coefficients, so you need at least 10 distinct runs plus replicates.

Honest limits for Crisol:

- RSM needs numeric, continuous factors. Cache type, flash-attention on/off,
  and mlock are categorical. Hold them fixed at the best level found in the
  screening step, then run RSM on numeric ones (ctx, batch, ubatch, threads,
  temperature, top-p, n-gpu-layers).
- Several llama.cpp numeric values are not continuous in practice (batch must
  be a power of two to be sensible; n-gpu-layers is an integer). Round the
  axial points and say so in the file.
- 15 to 20 runs per RSM is at the edge of the 20 minute sitting. Plan two
  blocks.

### 1.8 Analysis

1. Compute effects (section 1.3).
2. Plot effects on a normal probability plot or rank them by size. Big
   effects stand out from the pile (general). In a CLI, print a sorted table
   with a bar made of characters.
3. Interaction plot as a 2x2 table of means. Parallel lines (equal
   differences) mean no interaction.
4. ANOVA basics: split the variation into effects and error. Test effect
   significance with F or t. Pure error comes from replicates and center
   points.
5. Residual checks: residual = measured minus model prediction. Look for
   trend against run order (drift), unequal spread, and one huge outlier. If
   residuals trend with run order, thermal drift is present.
6. Confirmation runs: run the predicted optimum 2 to 3 times. The result must
   fall within the prediction interval. If not, the model is wrong, so do not
   write the preset.

## 2. Several responses

Sources: NIST section 5.5.3.2.2 gives the Derringer-Suich formulas
(https://www.itl.nist.gov/div898/handbook/pri/section5/pri5322.htm, fetched
and checked).

### 2.1 Options

| Method | How | Pros | Cons |
|---|---|---|---|
| Pareto front | Keep runs not beaten on all responses by another run | honest, no weights | many runs on the front; needs the user to pick |
| Constrained | Maximize one response subject to limits on others | simple, easy to explain, maps to the user's real needs | needs the user to write the limits |
| Desirability (Derringer-Suich) | map each response to 0..1, take the geometric mean | one number, standard in Six Sigma | hides weights and shape choices (L, T, U, s) |

Desirability, as on NIST:

- larger-is-better: d = 0 below L; ((y - L)/(T - L))^s between L and T;
  1 above T.
- smaller-is-better: d = 1 below T; ((y - U)/(T - U))^s between T and U;
  0 above U.
- overall D = (d1 * d2 * ... * dk)^(1/k). One response at 0 gives D = 0.
- NIST page does not discuss weights; the original paper does (general).

### 2.2 Recommendation for the CLI

1. Always print every response's effects separately.
2. Primary output: constrained optimization. The experiment file says
   `maximize: tps` and `limits: { vram_mib: "<= 7000", gpu_temp_c: "<= 80" }`.
   The CLI picks the best predicted point that meets all limits. The user can
   read it and check it.
3. Secondary: a Pareto listing for two responses (tps vs power) from the
   measured runs, flagged "measured, not modeled".
4. Desirability is optional later. If added, require the user to give L, T, U
   in the file, and print each d so nothing is hidden.

This is the simplest and most honest: the user's examples (tps over power,
tps over temperature, tps over free KV cache) are all "maximize one, bound
another".

Note about limits: a limit is judged on the prediction and on the measured
confirmation run, not on the prediction alone.

## 3. Noise and measurement quality

### 3.1 Repeatability (gauge R&R in plain words)

Gauge R&R asks: how much of what I see is the measuring system, not the
thing measured? Simple version for Crisol:

1. Before the experiment, run the baseline preset 5 times (restart server
   each time, same warmup). This is the repeatability run.
2. Compute the standard deviation (s) and the coefficient of variation
   (s / mean).
3. Rule of thumb (general): a factor effect must be bigger than about 3
   times the standard error of the mean to be believed. If the noise is too
   large, fix the method (more warmup, longer prompt) before experimenting.
4. Reproducibility (different operator, different day) is covered by
   running replicates in different blocks (different sittings).

### 3.2 Warmup and drift

- Warmup: discard the first generation after each server start (model load,
  CUDA graph capture, cache fill). Fixed number of discarded tokens, written
  in the file.
- Thermal drift: GPU clocks drop when hot. Randomize order so the drift does
  not line up with one factor level. Record GPU temperature and clock before
  each run as covariates. A cool-down wait (wait until temp < X, with a
  timeout) is a cheap and common option.
- Block by sitting: the block effect (different room temperature, other
  programs on the PC) is removed in the analysis by including a block term.
  The user's PC is shared, so record the other load (GPU memory used before
  start) and abort the run if it is not idle.
- Do not run other GPU work during a block; the CLI can check
  `nvidia-smi` for foreign processes (not verified how to do it reliably on
  every driver).

### 3.3 Responses with different noise

| Response | Typical noise | Handling |
|---|---|---|
| tokens/s (generation) | low (about 1-3 %, my estimate, to be measured) | 2 replicates enough |
| prompt processing tokens/s | low | same |
| VRAM used | almost zero (deterministic for the same flags) | 1 run enough; do not waste replicates |
| power, GPU temp | moderate, drift-prone | randomize, record clock |
| Quality pass rate (20 items) | very high (one item = 5 points) | do not optimize; guard only |

A 20 item pass rate has a standard error of about sqrt(p(1-p)/20), which is
about 11 points at p = 0.5. No factorial effect smaller than about 20 points
can be seen in a run budget this small. So do not make it a response in the
model.

### 3.4 Quality as non-inferiority

Question: "did this preset make quality worse than the baseline?" Use the
paired sign test already in the project, run on the same items for the
baseline and the candidate (paired by item).

- Hypothesis: candidate is not worse than baseline by a margin.
- With n items, count items where the candidate fails and baseline passes
  (b) versus the reverse (c). If b is much larger than c, the candidate is
  worse.
- With 20 items, a sign test has little power. State this in the output:
  "no evidence of harm" is not "proof of no harm". Use a bigger item set
  (the Phase 6 harder bench) for the final confirmation only, not in the
  design runs.
- Where quality moves with a factor (temperature, top-p, KV cache type), run
  the quality check on the confirmation point, and on the two most extreme
  corners if the budget allows.

Sampling parameters add a trap: with temperature > 0, tokens/s barely
changes but quality does. Split factors into two groups: "speed factors"
(ctx, batch, cache type, ngl) measured with tps/VRAM, and "sampling factors"
(temperature, top-p, top-k) measured with quality only. Do not mix them in
one design unless the response set matches.

## 4. Pure-Python tooling

### 4.1 Libraries

| Library | Gives | Needs | Note |
|---|---|---|---|
| pyDOE3 | fullfact, fracfact, pbdesign, ccdesign, bbdesign, lhs, more | numpy (scipy for some) | BSD-3. The GitHub page I fetched lists these functions and said the repo is archived; I could not confirm this or the version (https://github.com/relf/pyDOE3). Unverified. |
| statsmodels | OLS, ANOVA tables, p-values | numpy, scipy, pandas, patsy | heavy |
| numpy | linear algebra | C extension | enough for regression |
| scipy | F and t distributions | numpy | gives p-values |

The project forbids a new dependency without an ADR, and the prompt says
never add torch and friends. numpy would need an ADR too.

### 4.2 What stdlib alone can do

| Piece | stdlib approach | Lines (estimate) |
|---|---|---|
| Full factorial | `itertools.product([-1, 1], repeat=k)` | 5 |
| Fractional factorial | start from a full 2^(k-p) base, add generator columns as products (for example D = A*B*C) | 30-50 |
| Plackett-Burman | N=12 and N=20 from the published first row, cyclic shifts, last row all -1 | 25 (if wanted) |
| Central composite | cube + 2k axial points at +-alpha + centers | 30 |
| Box-Behnken | ±1 pairs with others 0 | 25 |
| Randomization, blocks | `random.Random(seed).shuffle` per block | 15 |
| Effects and interactions | means of subsets | 30 |
| Regression with intercept and terms | normal equations (X^T X) b = X^T y with Gaussian elimination, or Cholesky | 40-60 |
| Residuals, R^2, pure error from replicates | plain sums | 30 |
| Confidence limits | t critical values from a small table (df 1-30) | 20 |
| Exact p-values (F, t) | regularized incomplete beta function by continued fraction | 40-60, needs care and tests |
| Sign test | `math.comb` | already in project |

Total: about 300 to 450 lines for designs, effects, regression and
residuals. Exact p-values add another 50 or so; alternatively report t-ratios
and compare to a table (no p-value). `statistics.linear_regression` exists
in Python 3.10+ but is simple (one predictor) only, so it does not help for
multi-factor models.

Numerical care: coded +-1 factors make X^T X nearly diagonal for orthogonal
designs, so Gaussian elimination is stable. For CCD with axial points it is
still fine at k <= 6.

Recommendation: stdlib only for Phase 7 version 1 (factorial, fractional,
center points, effects, plain regression, t-table). Open an ADR for numpy
only if RSM and 6+ factors become real needs. This matches the "domain is
stdlib only" rule: the design generators and the analysis are pure
functions and belong in `domain` or `application`.

## 5. Recommended workflow for Crisol

Seven steps.

1. Goal and responses. Write the task (for example "chat on the 1.7B
   model"), one response to maximize, and limits for the others.
2. Factors and ranges. List what can be set, with a low and high level that
   are safe on this PC (it must not run out of VRAM at any corner; check the
   worst corner first, in a single dry run).
3. Design. 2-3 factors: full 2^k. 4-6 factors: fraction with resolution IV
   or better when the budget allows, resolution III for pure screening.
   Always add 2 or more center points. Add replicates to fit the noise
   measured in section 3.1.
4. Run. Randomize inside blocks. One block = one sitting (about 20 min).
   Each run writes its result to a results file immediately, so a stopped
   job resumes at the next unrun row. Record warmup, temperature, clock and
   foreign GPU load per run.
5. Analyze. Effects table, interaction table, curvature check, residual vs
   run order, per-response models.
6. Confirm. Run the predicted best 2 to 3 times, plus the baseline in the
   same block. Run the quality non-inferiority check against the baseline.
7. Write the preset. Only if the confirmation agrees with the prediction and
   the guard passes. The preset records the experiment file hash, the date
   and the evidence.

If the effects show curvature, or the optimum sits at an edge of the range,
move the ranges and run a follow-up (steepest ascent) or an RSM block.

### 5.1 The experiment file

Fields:

| Field | Meaning |
|---|---|
| `name`, `model`, `task` | identity |
| `seed` | makes the randomization reproducible |
| `factors[]` | name, kind (numeric/categorical), flag or parameter, levels, center (numeric only), scale (linear/log) |
| `responses[]` | name, source (llama-bench field, nvidia-smi query), unit, goal (maximize/minimize/limit) |
| `design` | type (full, fractional, ccd), generators, center_points, replicates, blocks |
| `measurement` | warmup tokens, measured tokens, cooldown rule, abort rule |
| `objective` | maximize this response, limits on others |
| `guards` | quality check set, margin, test |
| `limits_budget` | minutes per block |

Example:

```yaml
name: ctx-kv-batch-1p7b
model: qwen3-1.7b-q4
task: chat
seed: 20261219
factors:
  - name: ctx
    kind: numeric
    flag: --ctx-size
    low: 2048
    high: 8192
    center: 4096        # log scale midpoint
    scale: log
  - name: kv_type
    kind: categorical
    flag: --cache-type-k/--cache-type-v
    low: f16
    high: q8_0
  - name: batch
    kind: numeric
    flag: --batch-size
    low: 256
    high: 2048
    center: 512         # log scale midpoint
    scale: log
responses:
  - {name: tps, source: llama-bench.tg, unit: tokens/s, goal: maximize}
  - {name: vram_mib, source: nvidia-smi.memory.used, unit: MiB, goal: limit}
design:
  type: full_factorial
  center_points: 2        # one per kv_type level, categorical has no midpoint
  replicates: 2
  block_by: replicate     # one replicate per sitting
measurement:
  warmup_runs: 1
  measured_runs: 3        # llama-bench -r 3, take the mean
  cooldown_until_gpu_temp_c: 60
  cooldown_timeout_s: 120
  abort_if_foreign_gpu_mib_over: 300
objective:
  maximize: tps
  limits: {vram_mib: "<= 7000"}
guards:
  quality: {set: bench-small, test: paired_sign, margin_items: 1}
```

### 5.2 Worked example

Three factors, 1.7B model, two responses (tokens/s, VRAM).

Levels:

| Factor | -1 | +1 | Center |
|---|---|---|---|
| A: ctx | 2048 | 8192 | 4096 |
| B: batch | 256 | 2048 | 512 |
| C: KV cache | f16 | q8_0 | none (categorical) |

Run count: 2^3 = 8 corners x 2 replicates = 16, plus 2 center points = 18
runs. Two blocks of 9 runs: each block has the 8 corners once plus one
center point. Block 1 center uses C = f16, block 2 center uses C = q8_0.
Allow 60 to 90 s per run (start server, warmup, measure, stop), so one
block is about 10 to 15 minutes. That is my estimate; to be measured on the
real machine.

What this design can and cannot do:

- It estimates 3 main effects, 3 two-factor interactions and 1 three-factor
  interaction for each response.
- Pure error: 8 degrees of freedom from the replicated corners (8 pairs).
- Curvature: one test, center mean versus corner mean, for A and B jointly.
  Because the two centers have different C, the test is exact only if C has
  no strong effect, otherwise compare each center to the corners of its own
  C level (4 corners per replicate, 8 in total). Say this in the report.
  It cannot say whether the curvature is in A or in B. An 8-run version
  (no replicates, no centers) cannot test curvature or noise.
- VRAM is nearly deterministic, so the second replicate adds little for VRAM
  but is needed for tokens/s.

Run list (standard order within the 2^3: A varies fastest; "C1/C2" are the
center points). Order below is an example of a randomized order (seed
20261219); the CLI must generate its own.

Block 1 (replicate 1):

| Order | Std run | ctx | batch | kv_type |
|---|---|---|---|---|
| 1 | 6 | 8192 | 256 | q8_0 |
| 2 | 2 | 8192 | 256 | f16 |
| 3 | 7 | 2048 | 2048 | q8_0 |
| 4 | 1 | 2048 | 256 | f16 |
| 5 | C1 | 4096 | 512 | f16 |
| 6 | 4 | 8192 | 2048 | f16 |
| 7 | 8 | 8192 | 2048 | q8_0 |
| 8 | 3 | 2048 | 2048 | f16 |
| 9 | 5 | 2048 | 256 | q8_0 |

Block 2 (replicate 2):

| Order | Std run | ctx | batch | kv_type |
|---|---|---|---|---|
| 1 | 3 | 2048 | 2048 | f16 |
| 2 | 8 | 8192 | 2048 | q8_0 |
| 3 | 1 | 2048 | 256 | f16 |
| 4 | 5 | 2048 | 256 | q8_0 |
| 5 | 4 | 8192 | 2048 | f16 |
| 6 | C2 | 4096 | 512 | q8_0 |
| 7 | 7 | 2048 | 2048 | q8_0 |
| 8 | 2 | 8192 | 256 | f16 |
| 9 | 6 | 8192 | 256 | q8_0 |

Analysis of this example by hand: for tps, effect of A = mean(tps where
ctx = 8192) - mean(tps where ctx = 2048), over 8 runs each; same for B and
C; AB, AC, BC from products of the coded columns; compare each effect to
2 x (pure error SD) / sqrt(8) as a rough 95 % bar (general rule of thumb:
effect standard error = 2s/sqrt(N) for a 2-level design with N runs, where
s is the pure-error SD). Residuals plotted against global run order (1..18)
show drift.

## 6. Honest limits

- Short runs, few replicates: only large effects will be visible. The design
  tells you which ones; it does not prove small ones are zero.
- A linear 2-level model can mislead when the response bends (for example
  throughput versus batch size saturates). Center points flag it; they do
  not fix it.
- Categorical factors do not fit RSM; cache type, flash-attn, and similar
  must be fixed after screening.
- Hardware ceilings (VRAM) are cliffs, not curves: a corner that does not
  fit makes a missing response. Check the worst corner first and shrink the
  range instead of imputing.
- Different tasks (prompt length, output length) can have different optima.
  A preset is valid for the benchmark used, and the file must say which.
- The 20-item quality set cannot find small quality losses. Non-inferiority
  there is weak evidence only.
- I did not run any experiment. Noise figures and run times above are
  estimates, not measurements.

## 7. Sources

- NIST/SEMATECH e-Handbook of Statistical Methods, chapter 5:
  https://www.itl.nist.gov/div898/handbook/pri/pri.htm
- Choosing an experimental design (table of contents only was returned):
  https://www.itl.nist.gov/div898/handbook/pri/section3/pri3.htm
- 2^(3-1) half-fraction construction and 13-run example:
  https://www.itl.nist.gov/div898/handbook/pri/section3/pri3342.htm
- Desirability function formulas (checked):
  https://www.itl.nist.gov/div898/handbook/pri/section5/pri5322.htm
- Multiple responses, steepest ascent (only partly useful):
  https://www.itl.nist.gov/div898/handbook/pri/section5/pri5321.htm
- pyDOE3 repository (function list read; "archived" claim and version not
  verified): https://github.com/relf/pyDOE3

Not verified: DSD construction details, resolution of each fraction in the
table in 1.4, the claim on the effect standard error rule (standard
textbook result), foreign-GPU-process detection on this driver, real noise
and run time on the RTX 4060.
