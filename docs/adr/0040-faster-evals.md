# ADR-0040: Faster evals

- Status: Proposed
- Date: 2026-12-22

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
through the existing reader. `eval.csv` gets two appended columns (`item_hash` and `mode`), migrated by the
existing header mechanism. The item hash includes the answer budget, so a quick (512-token)
result is never reused by a full run. The sample sizes are a first guess, checked in plan commit 287.

## Consequences

A quick run costs a few minutes but has a wider range (about 18 points half-width at 30 items
near 50 percent), so it cannot rank close models; it can rule out clearly worse ones, which is
what the early stop states. Quick scores are no-think and must not be read against thinking-on
tables. Reuse is wrong if weights change under the same model id; `--fresh` is the remedy and
the help says so. Parallel requests stay a later option, after a machine with room exists
(Phase 11). If commit 287 shows the quick ranking disagrees with the full one, the sizes
change or this ADR is rejected.
