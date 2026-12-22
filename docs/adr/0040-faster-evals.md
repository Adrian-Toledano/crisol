# ADR-0040: Faster evals

- Status: Accepted (2026-12-21, after the measurement below)
- Date: 2026-12-21

## Context

The full eval suites are too slow for the owner's PC: about 38 min for IFEval and about 25 min
for GSM8K with the 8B model, about 5 min for BFCL. He wants a way to measure a model in a few
minutes. Time is the tokens generated per item times one request at a time. The existing
output (pass count and a 95 percent Wilson range, an exact sign test for pairs) is the
reference for what a shorter run may give up.

Alternatives considered: the first N items (`--limit`, exists; biased by file order);
a fixed stratified sample; no-think mode; a smaller token budget; shorter prompts (changes
the public items, rejected); early stopping by a running p-value (peeking inflates errors,
rejected); early stopping by a count bound against a reference score (exact on the sample);
reuse of stored results for an unchanged model, build and item; parallel requests to one
loaded model (llama-swap runs `--parallel 1`; more slots split the context and VRAM on an
8 GB card, may change greedy output slightly, and the runner is sync-only; not now).

## Decision

Add a quick mode built from a fixed stratified sample per suite, no-think and a 512-token
budget, an early stop that is a count bound against a reference model's score on the same
items, and reuse of stored results keyed by model, preset, think, server build, item id and an
item hash. Every quick result prints its sample size and range. The full run is unchanged.
No new port: the sample is a pure function over `EvalItem`, and the reuse reads `eval.csv`
through the existing reader.

`eval.csv` gets two appended columns, `item_hash` and `mode`, migrated by the existing header
mechanism. The item hash covers the prompt, the tools, the answer budget and what scores the
item (the IFEval instruction ids and arguments, the GSM8K expected answer, the BFCL expected
calls), so correcting an items file stops the reuse of the old rows. Rows written before this
rule keep their old 16-hex hashes and simply never match. The mode is `quick`, `full` or
`quick-stopped`; the last one is written for a suite that `--against` ended early, is shown as
its own row in `eval report` and `eval compare`, is never that model's quick score, and is
never used as a reference.

Reuse applies to any run whose key matches, quick runs included. The budget is in the hash, so
a quick (512-token) result is never reused by a full run.

`--against` uses a reference only when its stored rows have the same item hash as the run (same
prompt, tools, budget and scoring inputs), the same mode (`quick` or `full`, as produced) and
the same thinking switch. The server build must also be the same: the build the server reports
for the run (read by the one-token probe) must equal the build of the reference rows. A
different build, a reference row without a build, or a server that reports none is refused
after the probe and before any item, with one line naming both builds and saying to run the
reference again (an unknown build is never matched, as in reuse). If none match, the command exits with one line saying that a
reference run with the same items and budget is needed, and suggests running the reference with
`--quick`. A stopped suite prints "stopped early at n=12 of 97", and `reused N of M` counts
the items the run was meant to do, not the rows written. The sample sizes are a first guess,
checked in plan commit 287 (below).

## Consequences

A quick run costs a few minutes but has a wider range (about 18 points half-width at 30 items
near 50 percent), so it cannot rank close models; it can rule out clearly worse ones, which is
what the early stop states. Quick scores are no-think and must not be read against thinking-on
tables. Reuse is wrong if weights change under the same model id; `--fresh` is the remedy and
the help says so. Parallel requests stay a later option, after a machine with room exists
(Phase 11). If commit 287 shows the quick ranking disagrees with the full one, the sizes
change or this ADR is rejected.

A reused row copies `completion_tokens` and `detail` from the old row but gets a fresh `at` and
`run_id`, so an average over `at` counts reused rows as new. `--against` together with
`--presets` applies the one reference score to every preset of the run, and naming the model
under test as its own reference is not rejected.

## Measurement (plan commit 287, 2026-12-21)

One PC, 8 GB card, one request at a time, no-think in both modes. Quick runs took 128 s
(`qwen3-1.7b-q8_0`) and 340 s (`qwen3-8b-q4_k_m`) for 80 items; the full suites took 380 s and
967 s for 187 items, so a quick run is about a third of the time. A rerun of the 1.7B quick run
printed `reused 80 of 80` and took 1.9 s.

The full score of all six model and suite cells lies inside the quick 95 percent range, and the
order of the two models is the same in the three suites. Quick cannot separate close models: on
IFEval it gave 80 against 77 percent where the full run gave 79 against 63 percent (paired
difference +16.5 points, sign test p 0.002). The 30-item IFEval sample also scored the 1.7B 14
points above the full suite (inside its range). So the sizes 30, 30 and 20 hold for what this
ADR claims (a screen that rules out clearly worse models and large gaps), and not for ranking
close models; the output already says so. No size change. The table is in `docs/runtime.md`.
