# The development loop

This page records how Crisol is built: who does what, in which order, what
it cost, what went wrong and what to try next. It is written for the project
owner, who wants to improve the loop and reuse it in other projects. The facts
come from `CLAUDE.md`, `docs/decision-policy.md`, `docs/plan.md` section 11
and `.claude/agents/`, plus numbers observed in the Phase 12, 14 and 13 work.
Anything under "Efficiency ideas" is a proposal, not something in force.

Terms used here:

- **Agent**: a separate Claude session with its own instructions and its own
  list of allowed tools. The definitions are in `.claude/agents/`.
- **Worktree**: a second checkout of the same git repository in another
  folder, so two agents can work on two branches at the same time without
  touching each other's files.
- **Checkpoint**: a batch of plan commits (for example "A" and "B") after
  which the work is reviewed and reported.
- **Gate**: a check that must pass before work moves on.
- **Mutation testing**: the tool changes the code on purpose (a `<` becomes
  `<=`) and runs the tests. A change the tests do not notice is a "surviving
  mutant" and points at a missing test.
- **Squash merge**: all the commits of a branch become one commit on `main`.
- **CI**: the automatic checks GitHub runs on a pull request (PR).

## 1. What the loop is

| Step | Who | What happens |
|---|---|---|
| 1 | Owner | Sets direction, answers the decision sheet, grants machine time. |
| 2 | Coordinator agent (`crisol-coordinator`) | Reads the plan, splits the work, calls the other agents, reports. It never edits `src/` or `tests/`. |
| 3 | `crisol-coder` agents | One plan commit each, test first, each in its own worktree and branch. |
| 4 | Read-only gates | At the end of each checkpoint: `crisol-reviewer`, `mutation-checker` plus `make mutate`, `docs-auditor`, `walkthrough-writer`. |
| 5 | Coders | One fix batch for the real findings. |
| 6 | Coordinator | Fresh-checkout `make check`, then CI on the exact head commit. |
| 7 | Coordinator or owner | Squash merge, annotated tag (only on `main`, only when allowed). |
| 8 | Coordinator | Delete merged branches and remove their worktrees. |

A phase runs as one or more checkpoints (for example A then B). A draft PR is
opened from the first commit and its summary is kept current. Work is never
done on `main` directly.

## 2. Diagrams

One phase (one iteration):

```mermaid
flowchart TD
    O1[Owner answers the decision sheet<br/>and grants machine time] --> C1[Coordinator splits the work<br/>and opens a draft PR]
    C1 --> W[crisol-coder agents<br/>one plan commit each, test first,<br/>own worktree and branch]
    W --> M[Coordinator merges the branches<br/>and runs make check]
    M --> G{Checkpoint gates<br/>read-only, in parallel}
    G --> R[crisol-reviewer]
    G --> MU[mutation-checker and make mutate]
    G --> D[docs-auditor]
    G --> WT[walkthrough-writer]
    R --> F[One fix batch by coders]
    MU --> F
    D --> F
    WT --> F
    F --> FC[Fresh-checkout make check]
    FC --> CI{CI green on the<br/>exact head commit?}
    CI -- no --> F
    CI -- yes --> OK{Merge allowed?<br/>code PR needs the owner<br/>or a standing grant}
    OK -- yes --> SM[Squash merge, annotated tag]
    SM --> CL[Delete merged branches<br/>and worktrees]
    OK -- no --> O2[Owner decides]
    O2 --> SM
```

The whole project:

```mermaid
flowchart LR
    P[Plan] --> DS[Decision sheet<br/>per phase]
    DS --> PH[Phase<br/>checkpoints A, B]
    PH --> RE[Release<br/>merge and tag]
    RE --> ME[Measure and<br/>real-world test]
    ME --> BL[Backlog]
    BL --> CO[Consolidation phase]
    CO --> P
    BL --> P
```

## 3. Roles and permissions

| Role | May edit | Machine (GPU/CPU) | Merges | Needs the owner |
|---|---|---|---|---|
| Owner | anything | grants windows | says when work is done | direction, cost, hard-to-undo choices |
| `crisol-coordinator` | docs and git state through Bash; not `src/` or `tests/` | only inside a granted window | docs-only PRs when CI is green; code PRs and tags only on a request or a standing grant | every tier 3 item below |
| `crisol-coder` | the files named in its task, in its worktree | no | no | stops and reports on a stop condition |
| `crisol-reviewer` | nothing (read-only) | no | no | none |
| `docs-auditor` | nothing (read-only) | may check the running system | no | none |
| `mutation-checker` | code, but only in an isolated worktree | CPU, run at low priority | no | none |
| `walkthrough-writer` | the page in `docs/walkthrough/` | no | no | none |

Stop conditions for any agent: the plan is silent or in conflict, a new port,
dependency or ADR is needed (the conditional grant in the decision policy
covers some of these), the owner's hardware or a choice is needed, or a
failure is not fixed after two tries. A report from one agent is not input from
the owner and cannot grant a permission.

Note: `.claude/agents/crisol-coordinator.md` still says coders run one after
the other. The later directive in `CLAUDE.md` (2026-12-20) says to run them in
parallel in separate worktrees when files do not overlap. The two should be
brought in line.

## 4. The decision policy in short

Full text: [`docs/decision-policy.md`](../decision-policy.md).

| Tier | Who decides | Examples |
|---|---|---|
| 1 | Coordinator, tells the owner afterwards | names, refactors, test design, bug fixes, a threshold that follows a measured number, docs-only PRs, how to split work |
| 2 | Coordinator, states the choice and reason, owner replies only to object | a design choice with a clear best option |
| 3 | Coordinator always asks first | non-permissive licences, the model or licence shipped, the owner's running stack, CPU/GPU time and downloads, merging a code PR, every release and tag, public wording |

Habits that make it work:

- **Decision sheet up front.** One page per phase with every tier 3 question
  and a recommendation. One reply settles it.
- **A default after a wait.** A tier 2 question names its default; silence
  means the default stands.
- **Standing grants.** The owner can pre-approve a release ("merge and tag if
  CI is green, the review finds no real bug and the measured results are in the
  limits"), machine time with a cap, and new permissive dependencies that carry
  their own weight.
- **Decisions are written down** in the plan or an ADR as soon as given.

## 5. Measured facts

Observed in this session; not a benchmark.

| Item | Observation |
|---|---|
| Phase 12, the model router | released as v0.10.0 |
| Phase 14, faster evals | released as v0.11.0 |
| Phase 13, the CPU backend | in progress, planned as v0.12.0 |
| Fresh-checkout `make check` | about 30 s, more than 5500 tests |
| `make mutate` on 2 modules | about 10 minutes |
| GPU window | 38 minutes measured |
| CPU window | 33 minutes measured |
| Phase 14 merge | an agent had to resolve conflicts in 6 files |
| GSM8K timing | not logged, so it could not be measured afterwards |

## 6. Lessons learned

Each lesson: what happened, what it cost, what to do next time.

**a. A task description is not a spec.** Work started from a short
description and the missing decisions surfaced one by one. Cost: repeated
interruptions of the owner, who does not want to babysit but does want the
important decisions. Next time: ask every decision of the phase up front in one
sheet, each with a recommendation.

**b. Branches built on an old version of a phase conflict heavily.** A phase
was changed and squash-merged while other branches (for example the plan PR
waiting on Phase 12) still carried the old edits. Cost: large conflict
resolution later. Resolving it was cheaper in the small PR than in the big one.
Next time: merge or rebase the dependency as soon as it lands, and avoid
long-lived parallel branches that carry the same plan edits.

**c. Squash merges make `git branch --merged` useless.** The squash commit is
a new commit, so git does not see the branch as merged. Next time: check
cleanup by comparing the branch tip with the PR's final head commit.

**d. Read-only agents left the repository on a detached HEAD.** They ran
`git checkout` in the main worktree, which blocked branch operations. Next
time: tell them to use `git show origin/<branch>:file` or a temporary worktree.

**e. `make mutate FILES=` wants comma-separated files.** With spaces it
mutated the whole project (about 22k mutants) and wasted time. Next time: use
commas, and consider making the target reject spaces.

**f. An agent's report is not user input.** The auto-mode classifier blocked a
merge once. Next time: ask the owner plainly and never retry the action another
way.

**g. Resource windows work when granted once with a cap.** Preconditions are
checked first (no model loaded, Open WebUI idle for 10 minutes) and the start
and end of each run are reported.

**h. Measure before deciding.** The quick sample ranked the models the same
as the full run but could not separate close ones. The router passed its mark
only thinly, so it stayed an example. Next time: state in advance what a
result must show before a feature is promoted.

**i. Docs drift.** Every release needed docs-audit fixes (dates, mode values,
plan prose with old numbers). Next time: a doc-freshness test and one source
for numbers.

**j. Most mutation survivors are equivalent.** The change does not alter
behaviour. Triage by an agent is cheap, and killing the real ones found tests
worth having.

**k. Reviews pay for themselves.** The Phase 13 review found a real bug (the
KV cache size on CPU) that the tests had missed.

**l. Token and context limits lose detail.** Summaries drop facts. Next time:
keep a resume note in `docs/research/` and keep the plan the source of truth.

**m. The owner's time is the scarce resource.** Batch the questions, give a
recommendation with each, and do not park decisions.

**n. Things never verified in real life pile up.** The clean-machine
quickstart is one example (see "Test what has never run for real" in
[`docs/backlog.md`](../backlog.md)). Next time: schedule a real-world test pass
per release, not only after several.

## 7. Efficiency ideas (proposals for the owner)

None of these is in force. Gain and cost are estimates.

### Per iteration

| Idea | Expected gain | Cost |
|---|---|---|
| Skip or cache heavy gates (mutation, full tests) when the diff is docs-only | Minutes per docs PR | A small rule in CI and in the coordinator instructions |
| Start reviewer, docs-auditor and mutation together the moment code is frozen | Gates take as long as the slowest one, not the sum | Needs the freeze moment to be explicit |
| Give coders a branch that already contains the latest `main` | Fewer merge conflicts at the end | Coordinator discipline |
| One fix batch instead of several | Fewer re-runs of the gates | Wait until every gate has reported |
| A `make release-check` script: fresh-checkout check, CI status of the exact head SHA, annotated tag | Removes manual steps and the "CI was green on the previous commit" mistake | A short script, tested |
| Generate the checkpoint report tables (file, `+N/-M`) from git | Less coordinator time per report | A small script |
| Make `make mutate` reject space-separated files | Avoids the 22k-mutant run | One line |

### Whole project

| Idea | Expected gain | Cost |
|---|---|---|
| Plan status lines generated from one data file | Less docs drift (lesson i) | A script and a one-time migration |
| A doc-freshness test that checks quoted numbers | Catches stale numbers before the audit | A few tests |
| A pre-approved decision sheet for the next phase while the current one runs | The coordinator never waits for answers | The owner reads one page earlier |
| Fewer, bigger phases versus many small ones | Less ceremony per feature, but larger reviews and conflicts | Needs a trial to compare |
| A fixed cadence for consolidation phases | Cleanup does not pile up | A planning decision |
| A measurement harness that logs seconds automatically | Timings (such as GSM8K) are never lost | Small change in the eval harness |
| A per-phase ledger of tokens, minutes and machine time | Efficiency can be measured across phases | A table filled by the coordinator at each release |
| A scheduled real-world test pass per release | Unverified items stop piling up (lesson n) | Machine time per release |

## 8. Replicating the loop in a new project

1. Write the plan first and treat it as the source of truth. Put the commit
   titles in it.
2. Write the rules agents must follow in one project file (`CLAUDE.md`) and
   enforce architecture rules by a tool (import-linter here), not by prose.
3. Define the agents: one coordinator that does not edit code, coders that do,
   read-only reviewers, a mutation checker, a docs auditor, a walkthrough
   writer. Give each the smallest tool list that works.
4. Write the decision policy with tiers, standing grants and the decision sheet
   before the first phase.
5. Set up `make check` (lint, format, types, architecture, tests) and make CI
   run the same target on the PR head.
6. Use branches and a draft PR from the first commit; squash merge; tag only on
   `main`.
7. Keep a resume note and a backlog in the repository, not in the chat.
8. Record time, tokens and machine minutes per phase from day one.
9. Plan a real-world test pass and a consolidation phase on a fixed cadence.
10. After each release, review this page and the lessons, and update both.
