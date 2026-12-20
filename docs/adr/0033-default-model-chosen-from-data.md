# ADR-0033: Default model chosen from data

- Status: Accepted
- Date: 2026-12-19

## Context

`qwen3-1.7b-q8_0` has been the first-run default since Phase 3 without a
recorded comparison. Phase 6 was meant to end with a decision taken from
measurements on this machine (RTX 4060, 8 GB). Step 1 (v0.6.0) made speed and
memory repeatable. Step 2 (v0.6.1) added `crisol bench eval`, which scores a
model on small public sets.

The full real run was not done. With thinking on (the default setting) one
entry takes 30 to 60 minutes or more, and the plan needs the base model, the
`agent` preset and `qwen3-8b-q4_k_m`, so the run would take hours. On
2026-12-19 the user deferred it. Only one entry finished: `qwen3-1.7b-q8_0`,
thinking on, 2026-12-20 UTC, server build `b13119-d26407674`: IFEval 66/97
(68%, 95% range 58-76%), GSM8K 44/50 (88%, 76-94%), BFCL 38/40 (95%, 83-99%),
with 10 items truncated at the 4096-token limit. A short run with thinking
off and 20 items per suite followed (2026-12-19/20): the 1.7B scored 14, 17 and
18 of 20 (IFEval, GSM8K, BFCL) and `qwen3-8b-q4_k_m` 17, 18 and 20 of 20. The
paired comparison calls none of the three differences real (sign test p 0.250,
1.000 and 0.500), and the two think switches cannot be compared with each
other.

## Decision

1. **The default stays `qwen3-1.7b-q8_0`.** It is the lightest registered
   model, which fits the 8 GB card with room for a long context. It is not
   confirmed by a comparison; it is unchanged because no data says to change
   it.
2. **The rule.** The default changes only if data measured on the user's
   hardware says so: the same suites, the same think switch, the same
   server build, the full sets, and a difference the paired comparison
   (`bench eval compare`, exact sign test) calls real, weighed against the
   speed and VRAM of `bench`. A single run, a different think switch or a
   difference inside the 95 percent range is not enough.
3. **The comparison with `qwen3-8b-q4_k_m` and the `agent` preset is
   deferred.** The commands are in `docs/runtime.md` ("Real numbers") and
   `docs/backlog.md`. Until it is run, this ADR does not claim the 1.7B is
   better, worse or equal to the 8B.
4. **Copied sets and their licenses** (each folder under `config/bench/` has
   an `ATTRIBUTION.md` and the license text; `NOTICE` lists them):
   - IFEval, Google Research Authors, Apache-2.0: 97 of 541 prompts, copied
     unchanged; the checks are our own port with the standard library
     (upstream commit `49a903f099d140bc4793760b115ded6cc2845e2b`). Strict
     scoring only.
   - GSM8K, OpenAI, MIT: 50 of 1319 test problems, with an added `id` field
     (upstream commit `3101c7d5072418e28b9008a6636bde82a006892c`).
   - BFCL, UC Berkeley (Gorilla), Apache-2.0: 40 items from
     `simple_python` and `multiple`, converted to OpenAI-format tools, which
     is a modification (upstream commit
     `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8`).

Alternatives considered: switching the default to the 8B on the strength of
its size (rejected: no measurement here, and it is slower and heavier);
running the full eval with thinking on before releasing (rejected by the
user: hours of GPU time); authoring our own items (rejected: a public item
has a known license, a published scoring rule and reported numbers).

## Consequences

- v0.6.1 ships the tool, one full-size real entry and a short 20-item run
  with thinking off, not a model comparison. The 8B is ahead on every suite
  of the short run, but inside the noise, so the default does not change.
  `docs/runtime.md` has the tables and says what is missing.
- Scores with thinking on and with `--no-think` are not comparable; a later
  comparison must use one switch.
- A sample of 50 items cannot rank close models (a range of about 14 points
  near 50 percent); the report prints counts and ranges, never a bare
  percentage.
- When the deferred run is done, this ADR is superseded or confirmed by a new
  one; the rule in item 2 stays.
