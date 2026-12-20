# Backlog review

Status: review, 2026-12-19. Nothing here is decided. It reads
[backlog.md](../backlog.md) item by item, against the plan, the ADRs, the
CHANGELOG and the code on `main` (head `4eb0325`).

## 1. Short answer

- The backlog has about 45 items. Most are valid ideas that wait for data or for
  hardware, not for code.
- Four items are done or nearly done and only need their text updated.
- The biggest cluster of value is **measurement and tuning**. Phase 7 (the
  tuning harness) unlocks five or six items.
- The README rework is the best item that needs no GPU and has no
  dependency. It can start now.
- Five items need an answer from the user before anyone can work on them.

## 2. How to read the tables

- Status: open, done, stale (the text is wrong or the item has no purpose),
  partly done.
- Value: high, medium or low, with the reason.
- Effort: small (under 1 day), medium (1 to 3 days), large (more).
- Recommendation: do next, batch with phase X, keep, drop, ask the user.
- "GPU run" means the item needs the user's RTX 4060 for a real run.

## 3. Items by theme

### Theme A. Presentation and onboarding

| Item | What it is | Status and evidence | Value | Effort | Depends on | Recommendation |
|---|---|---|---|---|---|---|
| README rework (recorded; not a bullet in backlog.md yet) | Move details out of the 553-line README, present the project better. | Open. `README.md` has Quickstart, install, architecture and troubleshooting in one file. | High: first contact for every reader. | Medium | Nothing | Do next. Add it to `backlog.md`. |
| Choose a license | Pick a license; there is no `LICENSE` file. | Open. README line 43 says "there is no license". No `LICENSE` in the repo. | High: without it nobody may reuse the code. Blocks any public use. | Small | The user's choice | Ask the user, then do next. |
| Cold-start onboarding timed run | Time the setup on a clean machine, excluding downloads (ADR-0023). | Open. README line 35 and 163 say not timed. | High: it is the stated v0.3.0 goal. | Small to run, medium to prepare a clean VM | A clean machine or VM | Ask the user (hardware). Batch with the README rework. |
| Open WebUI follow-ups and demo GIF | Check `crisol ui stop`, ttl expiry after a chat, demo GIF. | Open. README line 43 says the GIF is deferred. | Medium: GIF helps the README. The checks catch real bugs. | Small | A GPU run for the ttl check; the README rework for the GIF | Batch with the README rework. |
| Open WebUI default model and order | Does the picker start on `default_model` and follow `models.yaml` order? | Open (not checked in the UI). | Low to medium: cosmetic but visible. | Small | The browser, no GPU needed | Batch with the README rework (a 10-minute manual check). |
| Qwen3 1.7B Q4_K_M as first-run default | Smaller first download than the Q8_0. | Open. ADR-0033 chose the 1.7B Q8_0 from data. | Medium: shorter first download (about 15 minutes today). | Medium | Phase 7 harness (it gives the comparison) and a GPU run | Batch with Phase 7 as its first use. |

### Theme B. Measurement and tuning

| Item | What it is | Status and evidence | Value | Effort | Depends on | Recommendation |
|---|---|---|---|---|---|---|
| Full real eval run | Full thinking-on eval for the preset and the 8B. | Open and deferred (ADR-0033). One full entry exists (1.7B base). | Medium: the table in `docs/runtime.md` stays incomplete. | Small to start, hours to days to run | GPU free for many hours | Keep. Ask the user for a night slot. A `--no-think` pass is the cheap option. |
| Bench eval progress per item | One line per finished item and a confirm over 60 items. | Done. v0.6.1 CHANGELOG and README. | None left | None | None | Move to the Done list. |
| Log prints the entry summary only at the end | Rows of an entry are saved only when it ends. | Partly done. Per-item lines exist; the save and the per-suite count do not. | Medium: a stopped 40-minute run loses its rows. | Small | Nothing | Do next (small fix, own commit). Pair with the eval run. |
| Tool-selection eval gaps | BFCL on the default model and the 8B, rules not ported, more categories. | Partly done. `--suite bfcl` exists (v0.6.1). | Medium | Medium | GPU run | Batch with the full eval run. |
| Tool-call support in `LLMProvider` | Tools in the provider port. | Done in Phase 6 Step 2 (`ChatRequest.tools`). The tool loop is not built on purpose (ADR-0031). | None left | None | None | Move to Done. Text is stale as a backlog item. |
| Quality evals cut from Phase 6 | lm-evaluation-harness, perplexity, KL. | Open, cut on purpose. | Low: they do not rank different models. | Medium | Separate environment | Keep. Revisit only if Phase 7's guard proves too noisy. |
| `llama-bench` manual cross-check | Run by hand to check `crisol bench`. | Open, no code needed. | Low to medium: one-time sanity check of the harness. | Small | A GPU run | Batch with the Phase 7 spikes (S4, S6). |
| Automatic flag sweeps / auto-tune | Search flags automatically. | Mostly superseded. Phase 7 (ADR-0035) does designed experiments, not a search. | High, but already planned. | Large | Phase 7 | Mark "planned in Phase 7"; keep only the search-algorithm remainder. |
| Bench CSV column for the think switch | Record `think` in the bench CSV. | Done. `application/bench/results_csv.py` has a `think` column. | None left | None | None | Move to Done. Stale. |
| `bench` with an unknown preset | Check the id before any request. | Done in v0.6.0 (the text says so). | None left | None | None | Delete the line or move to Done. |
| Per-call timeouts | Revisit 5 s and 60 s with timing data. | Open. | Low | Small | Execution-time data | Batch with Phase 10. |
| Execution-time measurement | Time runtime, detector, provider and doctor calls. | Open. Same goal as Phase 10. | Medium | Medium | Phase 10 | Merge into Phase 10. Drop as a separate item. |
| An authored tool or format test set | Our own test set if public items fail. | Open, conditional. Step 2 copied public items and worked. | Low | Medium | A user decision | Drop (the condition did not happen). |
| A real MoE model | Pick a GGUF, add it, tune it. | Open, deferred twice. | Medium: shows the tuning on a harder model. | Medium | The user's model and license choice; GPU; best after Phase 7 | Ask the user. Batch with Phase 7 as a second experiment. |
| Reasoning text in history | Send thinking back in later turns. | Open (ADR-0021 says no). | Low | Small | A quality reason | Keep. |

### Theme C. Robustness and doctor

| Item | What it is | Status and evidence | Value | Effort | Depends on | Recommendation |
|---|---|---|---|---|---|---|
| `doctor` check for `#` in compose `cmd` | A YAML comment leaks into launch args. | Open. `infrastructure/compose/probes.py` only skips comment lines; it does not check this. | Medium: a silent, hard-to-find failure. | Small | Nothing | Do next. Small, own files. |
| Degraded hardware detection recovery | Retry and an "unknown" state when `nvidia-smi` compute query fails. | Partly done. `runtime unload --all` exists (v0.4.0). Retry and "unknown" are open. | Medium: can print a false "GPU idle". | Medium | A new domain field (touches a port, may need an ADR) | Do next, with the multi-GPU validation. Ask first if the port changes. |
| Hidden (unlisted) llama-swap models | Hidden models break `running() ⊆ available()`. | Open, unverified in v280 source. | Low | Small (verify), small (doctor check) | A look at the llama-swap source | Keep. One docs line is enough for now. |
| Live check of `ttl: 0` and "/" in ids | Not verified on a real llama-swap v280. | Open. | Medium: wrong assumptions break model ids. | Small | A GPU run (one session) | Batch into one "real server verification" session. |
| Not verified on a real server (v0.4.0) | `model_download: hub`, gated repo, `pull --force`, big models, ttl expiry. | Open. | Medium | Small to medium | GPU, a Hugging Face token | Batch with the live check above. Ask the user for a token. |
| Orphaned-GPU check cannot tell instances apart | It cannot say whose process holds the GPU. | Open. | Low | Medium | Process inspection | Keep. |
| `apply` validation only finds the Compose container | A llama-swap started another way is "NOT validated". | Open, by design. | Low | Small | Nothing | Keep. |
| GpuInfo validation | Index unique, used <= total. | Open. `domain/hardware.py` has no `__post_init__`. (Listed inside the multi-GPU item.) | Low to medium: cheap guard. | Small | Nothing | Do next as its own small item, split from multi-GPU. |
| Multi-GPU support | Device selection, per-GPU checks, flags. | Open. One GPU by user decision. | Low now | Large | A second GPU | Keep. Drop the "no hardware" blocker only when hardware exists. |

### Theme D. Editor integration

| Item | What it is | Status and evidence | Value | Effort | Depends on | Recommendation |
|---|---|---|---|---|---|---|
| Continue agent edits (`maxTokens`) | "Token limit reached" in agent mode. | Open, tried 2026-12-19. The user is not pursuing Continue now. | Medium if the user returns to Continue. | Small to test by hand, small to code | A real VS Code session; maybe the 8B | Keep. Ask the user if editor use is still wanted. |
| Other editor clients (Cline, Roo Code) | More clients. | Open, left out of Phase 5a. | Low | Medium each | The `EditorIntegration` port (exists, ADR-0030) | Keep. |
| Two-level model/preset dropdown | Group presets under a model. | Open, unverified in Continue. | Low | Small | Continue's UI | Keep. |
| Manual editor session of v0.5.0 | Plan says it is still open. | Partly done. Tried 2026-12-19 (the Continue entry). | Low | None | None | Close it in the plan. |

### Theme E. Deferred platforms and projects

| Item | What it is | Status and evidence | Value | Effort | Depends on | Recommendation |
|---|---|---|---|---|---|---|
| Windows/macOS deploy artifacts | Other OS targets. | Open. One Linux machine. | Low now | Large | Another machine | Keep. |
| llama-server router mode | Replace llama-swap. | Open, waits for idle GPU release. | Low | Large | Upstream change | Keep. |
| LocalDeploy as a reference | Recommend models for the detected GPU. | Partly done. v0.4.0 has the fit check only. | Medium: good first-run help. | Medium | Phase 7 data (what fits and how fast) | Batch with Phase 7 (use its results as the table). |
| AMD/Intel GPU detection | Other GPU vendors. | Open. No hardware. | Low | Medium | Hardware | Keep. |
| Small model for PCs without a GPU | CPU or Vulkan autocomplete. | Open. Needs a Vulkan image and a second detector. | Medium (reach), but unmeasured. | Large | Model and license choice; a spike vs CPU | Ask the user. |
| Pixel-level desktop automation | Screen-level automation. | Stale. Web automation left Crisol (ADR-0031). | None in Crisol | n/a | n/a | Drop. |
| Web-UI-testing project | Separate project. | Moved out (ADR-0031). The text mentions a "use case". | n/a | n/a | n/a | Move out of Crisol's backlog into its own repo notes. |
| Remote / client-server access | Non-loopback bind, API keys, TLS. | Open, Phase 8, low priority (ADR-0029). | Low now | Large | A user need | Keep. |
| Reflection loop (dropped) and `crisol server` | Dropped and deferred. | Open for the Phase 9 review (`fastapi`, `uvicorn`, plan placeholders). | Medium: removes dead weight. | Small | Phase 9 | Batch with Phase 9. |
| Phase 9: consolidation review | Remove unused code, ports and docs. | Open, placeholder. | Medium | Medium | Better after Phase 7 adds code | Keep; the user chooses 9 or 10 after Phase 7. |
| Phase 10: performance measurement | Find bottlenecks. | Open, placeholder. | Medium | Medium | Phase 7 harness | Keep; fold in execution-time and timeouts. |

## 4. Items that are really done (text to update)

| Item | Evidence |
|---|---|
| `bench eval` progress per item | CHANGELOG v0.6.1 |
| Bench CSV column for the think switch | `results_csv.py` has a `think` column |
| `bench` with an unknown preset | v0.6.0 |
| Tool-call support in `LLMProvider` | Phase 6 Step 2 |
| Manual v0.5.0 editor session | Continue session, 2026-12-19 |

Moving them to the Done list makes the backlog shorter and more honest.

## 5. Proposed order of three batches

### Batch 1. No GPU, small, now (parallel with Phase 7)

All files are different, so several agents can work at once.

| Piece | Files it touches | Notes |
|---|---|---|
| README rework | `README.md`, new pages under `docs/` | Move install, architecture and troubleshooting out. Add the demo GIF slot. |
| Backlog cleanup | `docs/backlog.md` only | Move the five done items; add the README item. |
| `doctor` check for `#` in `cmd` | `infrastructure/compose/`, `application/doctor/`, its tests | Own commit, test first. |
| GpuInfo validation | `domain/hardware.py`, its test | Tiny. Check no fake builds an invalid `GpuInfo`. |
| Open WebUI order check | None (manual, then one docs line) | 10 minutes in the browser. |

Do not run the `doctor` check and the GpuInfo piece with Phase 7's agents on
`bootstrap.py`, `CHANGELOG.md` or `tests/contracts/harness.py`. Those three
files are shared (see open-questions.md, "Parallel work").

### Batch 2. Needs the user's GPU, one session

One "real server verification" session, then the data work.

1. Live checks: `ttl: 0`, "/" in ids, `pull --force`, gated repo, ttl expiry.
2. Clean-machine timed onboarding run (needs a VM or a second machine).
3. Eval save-per-item fix (small code), then the full eval run overnight.
4. Fill the table in `docs/runtime.md`.

### Batch 3. After Phase 7 is merged

1. First-run default: compare 1.7B Q4_K_M with Q8_0 using the tuning harness.
2. Model recommendation by detected GPU, from Phase 7 data.
3. The MoE model, if the user picks one.
4. Then the user chooses Phase 9 or Phase 10 (already decided in the plan).
   Fold execution-time measurement and per-call timeouts into Phase 10.
   Fold the dead `fastapi`/`uvicorn` review into Phase 9.

## 6. Questions only the user can answer

| # | Question | Why it blocks |
|---|---|---|
| 1 | Which license (MIT, Apache-2.0, other)? | No `LICENSE` file; blocks any reuse. |
| 2 | Can you give a night of GPU time for the full eval run, or is `--no-think` enough? | Decides the cost of the eval table. |
| 3 | Is there a clean machine or VM for the timed onboarding run? | Needed to meet the ADR-0023 goal. |
| 4 | Which MoE model (and its license) do you want? | The registry placeholder was removed. |
| 5 | Do you still want editor integration (Continue), and should we test `maxTokens` and the 8B? | Decides if the Continue item stays. |
| 6 | Is a no-GPU model for integrated graphics worth a Vulkan image? | Large effort, unmeasured benefit. |
| 7 | Do you have a Hugging Face token for the gated-repo check? | The real-server session needs it. |
| 8 | May the degraded-detection fix add an "unknown" state to a domain type (a port change)? | CLAUDE.md says to stop and ask on port changes. |
| 9 | After Phase 7: Phase 9 or Phase 10 first? | Already planned as your choice. |

## 7. What is not in the backlog but should be

- The README rework (recorded by the user, not yet a bullet).
- A short list of the Phase 7 spikes that need the GPU (S1 to S6), so the
  GPU session in Batch 2 can be shared with them.

## 8. Limits of this review

- Items marked "open" were checked against the code only where cheap: the
  `think` column, the `GpuInfo` class, the `unload --all` command and the
  compose probes. The rest comes from the docs.
- The "hidden models" and "ttl: 0" items are not verifiable without a real
  llama-swap v280.
