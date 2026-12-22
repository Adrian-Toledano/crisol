# Decision policy

Approved by the owner on 2026-12-22. The aim: the owner takes
as many decisions as early as possible, so he can do other things while the
project is built, and the coordinator has enough autonomy to keep moving
without waiting on small choices.

## The owner's stance (2026-12-22)

The owner does not want to babysit the work, and does want to take the
important decisions that steer the project toward the outcome he wants. So the
rule of thumb is: **the owner decides direction and anything that costs
him something** (his machine, his money, his name, hard-to-undo choices); **the
coordinator decides how**, and reports it.

## Three tiers

**Tier 1: the coordinator decides alone and tells the owner afterwards.**
Reversible choices inside the approved plan:

- names of functions, files and tests; refactors; test design;
- fixing a bug a reviewer or a test found;
- a threshold that follows a number already measured;
- documentation-only changes, including merging a docs-only PR when CI is
  green (the standing rule);
- splitting work between agents and the order of the merges.

**Tier 2: the coordinator decides, states the choice and the reason, and the
owner replies only to object.** Design choices with a clear best option, for
example the output format of a command or which of two equal fixes to use. The
message says "I chose X because Y; say if you want Z". The coordinator does not
wait for an answer, and a change of mind costs one small commit.

**Tier 3: the coordinator always asks first.**

- a dependency whose licence is not permissive, or a banned one (torch,
  transformers, unsloth), and anything that breaks the layering rules;
- a licence or the model a project ships;
- anything that touches the owner's running stack, config or real data files;
- CPU or GPU time, downloads and anything that changes how his machine behaves;
- merging a code PR that the standing grant below does not cover, and every release and tag;
- public wording (README, licence notices) and anything hard to undo;
- the README review: the owner is the main reviewer (2026-12-22); agents may
  help edit and check small changes, never take the review over;
- a failure not fixed after two tries, or a plan that is silent or in conflict.

## Habits that make it work

1. **Decisions up front.** At the start of each phase the coordinator sends one
   batch of every tier 3 question the phase will need, each with a
   recommendation, so one reply ("all recommendations", or the numbers to
   change) settles them. Later questions are the exception.
2. **A default after a wait.** A tier 2 question names its default. If the owner
   says nothing, the default stands.
3. **A decision list at the end of each report.** Anything still waiting for the
   owner is numbered, with its recommendation and the moment it arrives.
4. **Decisions are written down.** Answers go into the plan or an ADR as soon
   as they are given, so nobody asks the same thing twice.
5. **Resource windows are granted once, with a cap.** The owner gives a total
   (for example 60 minutes of machine time); the coordinator splits it, says
   when each run starts and ends, and stops to ask if it would go over.
6. **Plain words.** A technical term is explained at first use.

## Queueing several phases

The owner wants to take decisions early and leave several phases queued.

1. **A decision sheet per phase.** Before a phase starts, the coordinator
   writes one page with every tier 3 decision the phase needs, each with a
   recommendation. One reply settles the sheet.
2. **Machine time granted per phase, up front.** A total for CPU time, GPU
   time and downloads (for example "CPU 30 minutes, GPU 20 minutes, 3 GB").
   The coordinator splits it, says when each run starts and ends, and stops to
   ask before going over.
3. **Release authorization is the owner's choice, per phase.** The owner may
   say "merge and tag this phase if CI is green, the review finds no real bug
   and the measured results are inside the limits written in the plan".
   Without that sentence the coordinator stops at the merge and waits.
4. **What stops the queue:** a plan that is silent or in conflict, a new port,
   dependency or ADR when the conditions of the conditional grant below do not
   hold, a failure not fixed after two tries, or anything outside a granted
   window. The coordinator then reports and, where it can, starts the
   next queued phase.
5. **The queue is written down** (a list in `docs/backlog.md` or the plan) with
   each phase's sheet and its state, so a new session can resume it.

## Conditional grant: new ports, dependencies and ADRs (owner, 2026-12-22)

The owner grants the coordinator the right to add, without stopping the queue:

- **a new port or ADR** when the plan needs it. The coordinator writes the ADR,
  adds the contract test CLAUDE.md requires for a port, and lists the change at
  the top of the report;
- **a new dependency** when its licence is permissive (Apache-2.0, MIT or BSD),
  it is pinned in `uv.lock`, it is recorded in `docs/licenses.md` and in an ADR
  line saying why, and it respects the layering rules (`domain` stays stdlib
  only).

**A dependency must carry its own weight (owner, 2026-12-22).** The grant is not a
licence to add packages because they are handy. Before adding one, the
coordinator checks, and the ADR line records:

1. what the code would need without it (the standard library, or a few lines of
   our own), and why that is worse;
2. what it costs: install size, its own dependencies, how well it is maintained,
   and its licence;
3. that it is used by real code, not kept "just in case".

If the standard library or a short function does the job, no dependency is
added. A dependency used in one small place is a reason to write that place
ourselves.

This takes effect when the owner approves this policy and the stop rule in
`CLAUDE.md` is updated to match.

## Standing grants (owner, 2026-12-22)

- **Release authorization for Phases 12, 14 and 13**, in that order (v0.10.0,
  v0.11.0, v0.12.0): the coordinator merges and tags when CI is green on the head
  commit, the review finds no real bug left, the docs audit has no HIGH or MEDIUM
  item left, a fresh-checkout `make check` passes and, for Phases 14 and 13, the
  measured results are inside the limits written in the plan. Merged branches
  are deleted afterwards. Phase 15 (consolidation) is not covered.
- **Small code PRs (owner, 2026-12-22):** the coordinator squash-merges a code
  PR itself, and tells the owner afterwards, when all of these hold: CI is green
  on the exact head commit; a fresh locked checkout passes `make check`; the
  review finds no real bug left; and the change is small, adds no port and no
  dependency, and changes no default or behavior a user would notice beyond the
  fix or feature it names. Merged branches are deleted afterwards. Still asked:
  anything that adds a port or a dependency beyond the conditional grant,
  anything that changes a default, and every tag and release.
- **Machine time:** 75 minutes in total for the router eval and the quick-eval
  timing (Phase 14), the CPU measurement and the CPU baseline run (Phase 13), and
  the real-stack tests. A run starts only when the GPU has no model loaded and
  Open WebUI has had no request for 10 minutes; the coordinator reports each
  start and end.
- **`crisol runtime recover`** may be run under the same idle condition
  (Open WebUI is down for about a minute).
- **Consolidation findings (Phase 15):** the owner approves findings by name;
  the coordinator applies the approved ones and, alone, the low-risk
  behavior-preserving ones (renames, unused code, duplicated helpers, tests
  unchanged). Anything that moves modules or changes a structure, and every
  release and tag of Phase 15, waits for the owner.
