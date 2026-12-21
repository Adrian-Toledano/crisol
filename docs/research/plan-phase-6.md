### Phase 6: Benchmarks → `v0.6.0` (Step 1; Step 2 provisional)

Status: **DRAFT for the user's review, nothing built (2026-12-19).** All decisions below
were answered by the user on 2026-12-19; the commit list, numbering and versions are
proposals. Research and spike record:
[`docs/research/phase-6-benchmarks.md`](phase-6-benchmarks.md).

#### Goal

Choose the default model and preset with data measured on this machine, and keep the
numbers so later runs can be compared. Step 1 hardens `crisol bench` (repeats, memory
baseline, preset comparison, a report). Step 2, only if Step 1 works and the user still
wants it, adds small quality checks copied from public sets.

#### Planning gate (docs/lessons-learned.md section 3)

- **Objective served:** the project objective of a local AI platform whose defaults are
  chosen by measurement, not by guess (`qwen3-1.7b-q8_0` is the default today without a
  recorded comparison).
- **Use case or feature:** a platform feature. It measures Crisol's own models and
  presets through its own endpoint. It needs nothing from another project and adds no
  other project's logic (ADR-0031, keep Crisol lean).
- **Smallest capability:** repeated, comparable speed and memory numbers per model and
  preset, stored in an append-only CSV, with a side-by-side table. Quality checks are
  Step 2 and optional.
- **Existing tools considered:** `llama-bench` (manual cross-check only, never in
  tests), `lm-evaluation-harness` (optional external cross-check, separate
  environment), `llama-perplexity` (cut: it does not rank different models), and the
  public sets IFEval, GSM8K and BFCL (copied in Step 2). See the research doc, section 5.
- **Spikes done (2026-12-19, this machine, recorded in the research doc):**
  S1 tool calls through llama-swap (4 of 5 right tool in both modes, `timings` present);
  S2 VRAM polling adds nothing (maximum equals the post-case reading within about 5 MiB;
  idle baseline 448 MiB); S3 variance over 11 runs (generation spread about 1 percent on
  the 1.7B, about 10 percent on the 8B; prompt speed from the long case only; the
  `agent` preset costs about 1.5 GB more VRAM and its fingerprint differs; this closes
  spike S5, presets route correctly); S4 the iGPU exists (Intel UHD Graphics 630, Mesa
  Vulkan works) and is deferred. UNVERIFIED: that `system_fingerprint` is the llama.cpp
  build id.
- **Definition of done:** below ("Phase 6 DoD").
- **What would make us cut it:** if variance or run time makes Step 2 impractical, stop
  after Step 1; if a license forbids a copy, that item is dropped, and only then is the
  user asked about a small authored set; if three repeats do not give stable speeds on
  the real stack, report that and stop.

#### Decisions (user, 2026-12-19)

1. **Scope B-reduced.** Step 1 (core, release `v0.6.0`): harden
   `crisol bench`, VRAM baseline plus post-case reading, preset comparison, report.
   Step 2, only if Step 1 works and the user still wants it: copied public subsets.
2. **No tests authored by the assistant in Phase 6.** Speed, memory and presets are
   measured through the real endpoint with the existing fixed prompts. Step 2 copies
   (IFEval, GSM8K, BFCL). Only if none of them works, the user is asked about a small
   authored set. Reason: a public item has a known license, a published scoring rule and
   numbers others have reported; an item written here has none of that.
3. **Quality evals** (lm-eval, perplexity, KL) cut to the backlog. `lm-evaluation-harness`
   is an optional external cross-check, in its own environment. `llama-bench` is a manual
   cross-check only and never runs in tests.
4. **Integrated graphics deferred** (backlog, merged with "small model for PCs without a
   GPU"). This machine has an Intel UHD Graphics 630 with a working Mesa Vulkan driver
   (checked with `lspci` and `vulkaninfo`, 2026-12-19). It would need a Vulkan llama-swap
   image, device access in the container and a second `HardwareDetector` adapter beside
   `nvidia_smi.py`. Whether it beats the CPU is unmeasured.
5. **A real MoE model deferred** (needs a model and license choice).
6. **Results storage:** append-only CSVs under `~/.local/share/crisol/`, never
   overwritten; each row carries model, preset id (`model` or `model:preset`), think,
   ctx, date and llama.cpp build. Summaries are written by hand in `docs/runtime.md`.
7. **Presets are compared side by side with the base model**, because the user wants to
   know how presets affect performance.
8. **Thinking models:** `--think/--no-think` is recorded and the answer length is
   reported separately.
9. **No new dependencies, sync only, `rich` for tables.** The tool-eval and quality CSVs
   are separate files from `bench.csv`, which stays readable by `crisol model show`.
10. **Default model for now:** the lightest available, `qwen3-1.7b-q8_0` (already the
    default). Phase 6 ends with an ADR that confirms or changes it from the data.
11. **Phase 10 later reuses this harness and CSV.**
12. **Step 2 decisions (user, 2026-12-19).**
    - IFEval: our own checks for the simple string-rule ids only (the 20 listed as
      easy, including `number_words` counted with `re.findall(r"\w+")`). Prompts that
      need `langdetect` or `nltk` are dropped. No new dependency. Strict scoring only.
    - GSM8K: the prompt asks the model to end with `#### <number>`. The answer is that
      number; if the marker is missing, the last number in the text.
    - BFCL: 30-50 items from `simple_python` and `multiple`, from the GitHub v4 files
      pinned to one commit hash. Types are converted to JSON Schema (`dict` to `object`,
      `float` to `number`, `tuple` to `array`, `any` unconstrained) and the conversion
      is marked as a modification. Dotted function names are escaped for the request and
      mapped back when checking.
    - The license summary in the research note is accepted.
    - The Step 2 pieces are built in parallel branches and merged.

#### Composition of the bench

| What is measured | How | Source of the items | Authored here? | Step |
|---|---|---|---|---|
| Generation speed (tok/s) | Median and spread of 3 repeats after a warmup, through the real endpoint | Existing `short` and `long` prompts (`config/bench/prompts.yaml`) | No (already in the repository) | 1 |
| Prompt speed (tok/s) | `long` case only; the `short` value is flagged as not meaningful | Existing `long` prompt | No | 1 |
| Prompt-eval time (`ttft_s`) and wall time to the first token | Server `prompt_ms` kept under a documented name; client-side wall time added | Existing prompts | No | 1 |
| Model load time | Time of the first call after `unload_all`, if it can be separated (UNVERIFIED) | Existing prompts | No | 1 |
| Memory (VRAM) | Idle baseline before the run plus one reading after each case; named as such, not a peak | Hardware port, existing | No | 1 |
| Preset effect | Same measures for `model` and `model:preset`, shown side by side with the base | Registry presets | No | 1 |
| Answer length and think | Completion tokens reported separately; `--think/--no-think` recorded | Existing prompts | No | 1 |
| Instruction following | Count of pass over about 60-100 prompts, ported easy checkers | IFEval subset (Apache 2.0, license text to read first) | No (copied, with attribution and a NOTICE) | 2 |
| Math reasoning | Count of pass over about 50 problems | GSM8K sample (MIT, VERIFIED 2026-12-19) | No (copied, with attribution) | 2 |
| Tool selection and arguments | Right tool and valid arguments over copied simple and multiple items, native `tools` | BFCL items (Apache-2.0, VERIFIED 2026-12-19; counts and format in the research page) | No (copied, with attribution and a NOTICE) | 2 |

#### The two steps

**Step 1 (checkpoint A, release `v0.6.0`).** Everything is measured through
the real endpoint. A CSV with an old header must still be read, and `crisol model show`
must keep working (tested with an old-format fixture).

**Step 2 (checkpoint B, provisional, only after the user confirms).** Copied public
subsets with counts and confidence ranges. Cut if Step 1 shows that variance or run time
makes it impractical. Licenses and formats of the three sets:
`docs/research/phase-6-eval-sources.md`.

#### Commits (numbering continues after 90; 91 and up are free again)

Each commit is one behavior, test first, no port unless first used here (none is
planned). Every commit title is a proposal. Commits marked (provisional) may change after
the user's review.

*Step 1, checkpoint A:*

91. `feat(domain): BenchResult records think, ctx, preset, memory baseline and server build`
92. `feat(bench): CSV schema version with an additive header migration` (old-format fixture; old rows still read; `crisol model show` still works)
93. `feat(openai_compat): read the server build from system_fingerprint` (UNVERIFIED that it is the build id; verify first, else leave the column empty)
94. `feat(bench): warmup and repeats with median and spread` (3 repeats by default)
95. `feat(bench): VRAM baseline and a post-case reading with honest names` (the old column stays readable)
96. `feat(bench): prompt-eval time documented, wall time to first token and load time added` (load time only if it can be measured)
97. `feat(cli): bench --repeat and --think/--no-think`
98. `feat(cli): bench checks that a model:preset id exists`
99. `feat(cli): bench several models or presets in one run`
100. `feat(cli): bench report, a table by model, preset and fingerprint beside the base model`
101. `test(slow): bench against a throwaway llama-swap on another port` (never the user's stack on 8080)
102. `docs: runtime.md bench procedure, architecture.md, CHANGELOG, ADR-0032; release v0.6.0`

*Step 2, checkpoint B (built on `phase-6b`; the titles below are the plan's, the built ones differ slightly):*

103. `docs: license and format checks for IFEval, GSM8K and BFCL, recorded` (docs only; before any copy)
104. `feat(domain): eval item and eval result types`
105. `feat(config): IFEval subset with attribution and NOTICE`
106. `feat(app): IFEval checkers (the easy ones)`
107. `feat(config,app): GSM8K sample and answer check`
108. `feat(config,app): BFCL-derived tool items and check` (or the user's decision on an authored set)
109. `feat(app,cli): bench eval with its own CSV`
110. `feat(app): paired item-by-item comparison with a confidence range`
111. `docs: ADR-0033 default model from the data, runtime.md summary, CHANGELOG; release v0.6.1` (built as the release commit; the default stays `qwen3-1.7b-q8_0` and the real comparison is deferred, see ADR-0033)

Extra commits of Step 2 that the plan did not list:
- `91c3f54 feat(openai_compat): send tools and read tool calls` (tool-call support in
  `ChatRequest.tools` and `ToolCall`, needed by the BFCL items).
- `3ac369a feat(cli): bench eval report, pass counts with ranges by model and preset`.
- `71d8dc9 feat(cli): bench eval compare, paired item-by-item with a confidence range`.
- The review fix batch of checkpoint B: `cfb70f6` (exact sign test for
  "distinguishable"), `7d8b70f` (truncated replies marked, prompt cache off),
  `a3b0a9a` (the `run_id` column, so a run is one `bench eval` entry and not a block of
  rows without a repeated item id), `4cbc5ec` (one write per append, foreign headers
  refused on read), `3e76540` and `b94366d` (the `--jinja` note and hint, the BFCL
  optional rule, one detail helper), `69d5995` (pinned upstream commits), then the
  boundary tests from the mutation pass.
- Further fix batches of checkpoint B: the review of the eval messages and the boundary
  tests of the checkers, the report and the CLI (`5d580c8`, `a3b3668`, `169e922`,
  `a08b36f`, `b33ee43`, `7e6498d`, `9e9d7e8`, `38f59bf`, `5fd1a35`, `ceb7aba`), the
  refactor that decides "distinguishable" by the sign test alone (`5e2949b`) and the
  tool-call merging tests (`bd9128c`).

Confidence arithmetic for 110 (half-width of a 95 percent interval near 50 percent,
1.96 x sqrt(p(1-p)/n)): n=30 about 18 points, 50 about 14, 100 about 10, 541 about 4.
Differences under about 10 points on 100 items are noise unless paired.

#### Checkpoints

- **A:** 91-102 (`v0.6.0`). CI green on GitHub, `crisol-reviewer`, `mutation-checker`,
  `make mutate FILES=<changed modules>`, `docs-auditor`, a walkthrough in
  `docs/walkthrough/`, then the report.
- **B:** 103-111 (`v0.6.1`), same checks, only after the user confirms Step 2.
- Live runs (101, and the real runs that fill the numbers in `docs/runtime.md`) need the
  user's GPU free; the user leaves the PC for them and is told when it is free again.

#### ADRs

- ADR-0032: bench CSV schema (version, additive migration, preset id, columns) and the
  VRAM method (baseline plus one post-case reading, no polling), from spike S2.
- ADR-0033 (Step 2): the default model confirmed or changed from the data, and which
  public sets were copied with their licenses.

#### Phase 6 DoD

The template in `docs/dod.md`, plus:
- [x] Spikes recorded in the research doc (done: S1-S4)
- [x] An old-format `bench.csv` is still read; `crisol model show` still works
- [x] No unit test asserts on model output
- [ ] `make check` green, CI green on GitHub
- [ ] `mutate`, `crisol-reviewer`, `mutation-checker`, `docs-auditor` and a walkthrough at each checkpoint
- [ ] Preset-versus-base table in `docs/runtime.md` from real runs, with the llama.cpp build (deferred 2026-12-19: the full eval is too slow with thinking on; one entry, `qwen3-1.7b-q8_0`, is recorded)
- [ ] Backlog updated (iGPU, MoE, quality evals, `llama-bench` cross-check, optional authored set)
- [x] The ADR on the default model (Step 2), or a note that Step 2 was not done and the default is unchanged (ADR-0033: default unchanged, comparison deferred)

#### Risks

- **Run time and GPU use:** repeats, warmup and cold loads make a full comparison take a
  long time and occupy the GPU. Mitigation: 3 repeats, a model list chosen by the user.
- **Noise:** one unexplained 108.9 tok/s outlier in S3; the first 8B run was about 5
  percent above the next two. Mitigation: median and spread, not a single value.
- **`system_fingerprint` may not be the build id** (UNVERIFIED). The column stays empty
  rather than guessed.
- **Load time may not be separable** from prompt processing from the client side
  (UNVERIFIED). It is dropped if it cannot be measured honestly.
- **Licenses and formats of IFEval, GSM8K and BFCL** were checked on 2026-12-19: Apache-2.0,
  MIT and Apache-2.0 (VERIFIED, `docs/research/phase-6-eval-sources.md`), and each folder
  under `config/bench/` carries its attribution. The scoring rules ported from the
  originals are not all ported (UNVERIFIED against real use; see the module docstrings).
- **Small samples:** a 50-item sample cannot rank close models; the report prints counts
  and intervals, never a bare percentage.
- **Thinking models** can spend `max_tokens` on thinking and truncate answers; answer
  length is reported and truncation is labeled.
- **Scope growth:** Step 2 can stop at any commit; Phase 10 reuses the harness later.

