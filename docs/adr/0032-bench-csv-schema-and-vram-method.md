# ADR-0032: Bench CSV schema version and the VRAM method

- Status: Accepted
- Date: 2026-12-19

## Context

Phase 6 hardens `crisol bench` so runs are repeatable and comparable. That
adds columns to `bench.csv` (think, ctx, preset, memory baseline, repeats,
spread, server build, wall time to the first token, load time) while files
written by v0.2.0 to v0.5.1 must still be read, and `crisol model show` must
keep working on them. Three names were also misleading: `peak_vram_mb` holds
one reading, not a peak; `ttft_s` is the server's prompt-evaluation time, not
the time a user waits; and a single request is noisy. Spike S2
(`docs/research/phase-6-benchmarks.md`) polled VRAM at 10 Hz during a reply
and found the maximum within about 5 MiB of the reading after the case, with
no overshoot during a cold load.

## Decision

1. **The header is the schema version.** There is no version column. Each
   version only appends columns to the previous one. The reader looks cells
   up by name, so a missing column reads as unknown. Appending to a file with
   an older known header first rewrites it atomically with the current header
   and padded rows. A header that is not a known one raises `BenchCsvError`
   naming the file; nothing is guessed or overwritten.
2. **Honest VRAM naming, no polling.** The domain field is
   `vram_after_case_mb`: one reading of GPU 0 after each case. The legacy
   `peak_vram_mb` column stays in the header so old files stay valid, but new
   rows leave it empty; the reader prefers the new column and falls back to
   the legacy one. The new column is appended at the end. The idle baseline
   (`vram_baseline_mb`) is read once per run, and only when nothing is
   running, so it is not the model's own memory. VRAM is not polled (spike
   S2).
3. **Two first-token times.** `ttft_s` keeps its name and means the server's
   prompt-evaluation time (`prompt_ms` from the timings). `wall_ttft_s` is
   measured on the client, from the request to the first chunk with text.
   `load_s` is the wall time of the warmup request when the model was idle
   (not loaded), and empty otherwise.
4. **Repeats.** One warmup request is discarded, then `--repeat` measured
   requests (3 by default). The stored speed is the median; the spread is
   `(max - min) / median * 100`, in percent, for generation and for prompt
   speed. A single repeat has no spread and the report marks it noisy.
5. **Server build.** `server_build` is taken from the reply's
   `system_fingerprint` in the form `b<build>-<commit>`; it stays empty when
   the fingerprint does not have that form.

Alternatives considered: a `schema_version` column (rejected: old files would
need it too, and the header already says which version a file is); renaming
`peak_vram_mb` in place (rejected: it breaks old files and mixes meanings in
one column); polling VRAM during the request (rejected by spike S2: it adds
code and a thread and no information).

## Consequences

- Old files keep working and are upgraded only when a new row is appended.
- Rows from different versions are comparable on the columns they share;
  newer columns read as unknown in old rows (shown as `-` in the report).
- A file with an unknown header (for example edited by hand) stops the run
  with a clear error instead of being overwritten.
- `load_s` is approximate: it includes the warmup's prompt and first token.
- The build id from `system_fingerprint` was not compared against
  `llama-server --version`; treat it as a label, not a proof.
- Going back is not supported. A v0.5 crisol reading a v0.6 file looks cells
  up by name, so it reads it, but it shows no VRAM (the legacy `peak_vram_mb`
  column is empty in new rows), and appending to it fails on the header it
  does not know. Rows written before v0.6 read as one repeat, so the v0.6
  report marks them noisy (`*`), and its note says why.
- The bench sends `cache_prompt: false` on every request, so the prompt
  numbers are cold-prompt numbers. Without it repeats hit llama-server's
  prompt cache and reported a near-zero prompt eval. Chat keeps the cache.
- A run takes longer (warmup plus repeats), and it should be run when nothing
  else uses the GPU, or the baseline and the speeds are not representative.
