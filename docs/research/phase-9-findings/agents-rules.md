# Agents and rules findings

Reader R8, principle 11. Scope: `.claude/agents/*.md` (6 files, 179 lines,
about 9.5 KB), `CLAUDE.md` (124 lines), `docs/lessons-learned.md` (432
lines), `docs/dod.md`, the `Makefile`. No hooks and no `.claude/settings.json`
are tracked; only the six agent files are (`git ls-files .claude`).
`.claude/settings.local.json` and `.claude/worktrees/` are ignored. Everything
here is a proposal; the user decides on rules. A finding that needs a rule
edit is "docs only" (no `src/`, no tests); none changes the public surface of
`crisol`.

| Id | Title | Principle | Public surface | Risk | Effort | Proposed commit |
|---|---|---|---|---|---|---|
| agents-01 | CLAUDE.md "test first" and principle 4 "code or tests" are not reconciled | 4, 11 | no | low | S | docs: state when test and code share a commit |
| agents-02 | Test first is a rule nobody checks | 11 | no | low | S | docs: coder returns the red run |
| agents-03 | Coder style rules are a second copy of CLAUDE.md Conventions | 9, 11 | no | low | S | docs: coder points to CLAUDE.md conventions |
| agents-04 | Stop conditions written three times | 9 | no | low | S | docs: one home for the stop conditions |
| agents-05 | Coordinator says "never in parallel", CLAUDE.md says parallel by default | 11 | no | low | S | docs: coordinator follows the splitting directive |
| agents-06 | Worktrees start from an older point; no agent verifies its base | 11 | no | low | S | docs: base check as the first step of a writer |
| agents-07 | Stray and untracked files after a run | 11 | no | low | S | docs: end-of-run clean status for writers |
| agents-08 | Writers that stop silently leave stale worktrees | 11 | no | low | S | docs: always report, even on stop |
| agents-09 | Coder cannot be messaged mid-run; the coordinator waits | 11, 2 | no | low | S | docs: coordinator waiting rules |
| agents-10 | Reviewers ask for permissions | 11 | no | medium | S | chore: tracked read-only allow list (user decides) |
| agents-11 | Stale bytecode rule lives in one agent only | 9, 11 | no | low | S | docs: one line for hand mutations |
| agents-12 | Lessons-learned holds rules and counts that duplicate CLAUDE.md | 9, 11 | no | low | S | docs: lessons keep the story, rules link to CLAUDE.md |
| agents-13 | Rules no agent can follow or check | 11 | no | low | M | docs: drop or assign each unchecked rule |
| agents-14 | CLAUDE.md carries per-phase checkpoint lists | 6, 11 | no | low | S | docs: move checkpoint lists to the plan |
| agents-15 | `make` leaks a temporary directory on every run | 5 | no | low | S | chore: evaluate the review-hints temp dir lazily |
| agents-16 | Checkpoint report format and `make check` | 5, 11 | no | low | S | docs: shorter checkpoint report |

## Evidence base

Cited by the coordinator from Phases 7 and 10; I did not re-observe these runs
and mark each "reported". Where the repo shows something, I cite the file.

## Findings

### agents-01: CLAUDE.md "test first" and principle 4 "code or tests" are not reconciled

- **Rule or principle:** Principle 4 (code or tests, never both in one
  commit) against CLAUDE.md Workflow ("Write the failing test first").
- **Where:** [CLAUDE.md:12-19](../../../CLAUDE.md#L12-L19),
  [crisol-coder.md:12-13](../../../.claude/agents/crisol-coder.md#L12-L13),
  [phase-9-method.md principle 4](../phase-9-method.md).
- **What is wrong:** A coder reading both gets two orders. CLAUDE.md and the
  coder file say "one commit = one behavior", test first, and the coder commits
  once ("Commit on the current branch"), so test and code land together. The
  method says a commit changes code or tests, not both. They only fit if
  principle 4 is read as applying to Phase 9 refactor and test-cleanup commits,
  and that is written nowhere an agent reads. The coder file has no Phase 9
  mode at all.
- **Cost of keeping:** Each Phase 9 coder prompt has to restate the exception,
  or a coder splits a new-behavior commit in two (breaking "one commit = one
  behavior"), or mixes a refactor with test edits.
- **Benefit of changing:** Two sentences end the ambiguity. Proposal for
  CLAUDE.md Workflow, one line: "New behavior: the failing test and the code
  are one commit. Refactors and test cleanup (Phase 9): code-only or
  tests-only commits (plan Phase 9, principle 4)." The coder file gets the same
  line as a mode switch given by the coordinator's prompt.
- **Churn:** CLAUDE.md and the coder file change rarely; one edit each.
- **Proof:** sameness. [CLAUDE.md:12-19](../../../CLAUDE.md#L12-L19) "One
  commit = one behavior ... failing test first" against
  [phase-9-method.md](../phase-9-method.md) principle 4 "never both in one
  commit". `git grep -n "tests-only" -- CLAUDE.md .claude` shows no hits.
- **Public surface:** no.
- **Risk:** low; wording only.
- **Proposed commit:** `docs: state when test and code share a commit`
  (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### agents-02: Test first is a rule nobody checks

- **Rule or principle:** Lessons 2.12 ("a rule that is not executed should be
  removed", and "who runs it and how will we know it ran"), CLAUDE.md Workflow.
- **Where:** [crisol-coder.md:12-13](../../../.claude/agents/crisol-coder.md#L12-L13),
  [crisol-reviewer.md:14-15](../../../.claude/agents/crisol-reviewer.md#L14-L15),
  [lessons-learned.md:320-324](../../lessons-learned.md#L320-L324).
- **What is wrong:** Reported: in Phase 7 coders wrote code and tests together
  with no failing test first. Lessons 2.20 already names "some test-first
  slips". The reviewer is told to check "Tests: written first", but it reads a
  squashed diff, where order is invisible. So the rule is written, the check
  cannot see it, and the slip repeated.
- **Cost of keeping:** A rule the user relies on for trust in the suite (lesson
  2.7) silently does not hold. Mutation survivors then carry the cost.
- **Benefit of changing:** Make the rule checkable with one line in the coder's
  return format: "the failing test name and the one-line failure of the red
  run (before the implementation)". The coordinator checks the line is present
  and plausible (an assertion error or `ImportError`, not a pass). The
  reviewer's bullet changes from "written first" to "the coder reported a red
  run". For Phase 9 refactors the equivalent is "existing tests pass
  untouched", which `git diff --stat` shows.
- **Churn:** low.
- **Proof:** `git grep -n "red\|fails for the right" -- .claude` hits only
  coder line 13 as an instruction, never as a field to return.
- **Public surface:** no.
- **Risk:** low. A coder can invent the line; it still costs less than the
  slip, and a reviewer can spot-check by running the test with the source
  reverted for one commit per checkpoint.
- **Proposed commit:** `docs: coder returns the red run` (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** agents-01.

### agents-03: Coder style rules are a second copy of CLAUDE.md Conventions

- **Rule or principle:** Principle 9 (merge copies that must change together),
  principle 11.
- **Where:** [crisol-coder.md:23-40](../../../.claude/agents/crisol-coder.md#L23-L40)
  against [CLAUDE.md:81-100](../../../CLAUDE.md#L81-L100) (Conventions);
  reviewer [crisol-reviewer.md:11-14](../../../.claude/agents/crisol-reviewer.md#L11-L14).
- **What is wrong:** About 18 lines of style rules (stepdown, tuples,
  constants, docstring fields, E203, file order, layers) are written twice in
  nearly the same words; the reviewer lists a third short version. The coder is
  already told "Read CLAUDE.md ... before writing anything" in its first line.
- **Cost of keeping:** Any change to a convention is two or three edits, and
  drift is silent (the coder file lacks "Each port docstring lists its
  invariants" nuance only by wording; it lacks the ADR rule). 18 of 47 lines of
  the coder prompt, 38 percent, is the copy.
- **Benefit of changing:** Replace the block with one line: "The Conventions and
  Architecture sections of CLAUDE.md apply and the reviewer checks them." Coder
  prompt falls from 47 to about 29 lines. One home: CLAUDE.md. The reviewer
  keeps a short list of what to look for, but as a pointer ("check the
  Conventions section") instead of a paraphrase.
- **Churn:** CLAUDE.md is a hot file; the agent files are not, which is how the
  copies drift.
- **Proof:** sameness, side by side: coder 25-26 "Domain is stdlib only. Sync
  code only. Layers" = CLAUDE.md 6-12; coder 31-32 "Stepdown ..." = CLAUDE.md
  85-86; coder 33-34 tuples = CLAUDE.md 88-89; coder 35-37 literal collections
  = CLAUDE.md 90-93; coder 38-40 docstrings = CLAUDE.md 94-99. What differs:
  only wording, and the coder omits ADRs and the CHANGELOG rule it states
  elsewhere.
- **Public surface:** no.
- **Risk:** low. A subagent that does not read CLAUDE.md would lose the rules,
  but its first line requires it.
- **Proposed commit:** `docs: coder points to CLAUDE.md conventions` (docs
  only).
- **Expected effect on execution time:** none on `crisol perf`; fewer prompt
  tokens per coder call (about 400 words), not measured by the probes.
- **Effort:** S.
- **Depends on:** none.

### agents-04: Stop conditions written three times

- **Rule or principle:** Principle 9.
- **Where:** [CLAUDE.md:52-54](../../../CLAUDE.md#L52-L54),
  [crisol-coder.md:42-44](../../../.claude/agents/crisol-coder.md#L42-L44),
  [crisol-coordinator.md:22-26](../../../.claude/agents/crisol-coordinator.md#L22-L26).
- **What is wrong:** The same four conditions (plan silent or conflicts; new
  port, dependency or ADR; hardware or a choice; failure after two tries) are
  spelled out in three files. The coder's task prompt in this run states them
  a fourth time.
- **Cost of keeping:** A change (for example, adding "a public surface change"
  for Phase 9, which method says needs the user's say) must be made three
  times.
- **Benefit of changing:** One home, CLAUDE.md. The coder and coordinator say
  "stop on the CLAUDE.md stop conditions". Phase 9 adds one item at the
  single home: a change to the public surface of `crisol`.
- **Churn:** low.
- **Proof:** sameness, as above; differences: the coder says "return, without
  committing"; the coordinator says "stop and ask the user". These are two
  actions, so keep one short line each for the action and drop the list.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: one home for the stop conditions` (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** agents-03 (same edit).

### agents-05: Coordinator says "never in parallel", CLAUDE.md says parallel by default

- **Rule or principle:** CLAUDE.md "Splitting work" (2026-12-20), lessons 2.20
  and 2.21, principle 11.
- **Where:** [crisol-coordinator.md:15-17](../../../.claude/agents/crisol-coordinator.md#L15-L17)
  against [CLAUDE.md:65-80](../../../CLAUDE.md#L65-L80).
- **What is wrong:** Coordinator step 2: "Run the coders one after the other,
  never in parallel, because commits share bootstrap.py, CHANGELOG.md and
  tests/contracts/harness.py." The directive added the same day says to split
  into as many pieces as possible and run them in parallel in separate
  worktrees, merging with `--no-ff`. The coordinator file was never updated, so
  a coordinator started with `--agent crisol-coordinator` follows the older
  text. The coordinator also has no merge step, no table of owned files, and no
  worker limit, all of which the directive expects.
- **Cost of keeping:** The default path is the slow one the user asked to avoid
  (lessons 2.21, 2.22). Or the coordinator breaks its own file.
- **Benefit of changing:** Replace step 2 with: "Plan the split as in CLAUDE.md
  Splitting work: a table of pieces, owned files and merge order. Pieces that
  share `bootstrap.py`, `CHANGELOG.md` or `tests/contracts/harness.py` run in
  sequence; the rest in parallel worktrees." The shared-file list is the useful
  part of the old rule and should stay.
- **Churn:** the coordinator file has one commit.
- **Proof:** sameness: coordinator 15-17 vs CLAUDE.md 65-80;
  `git log --oneline -- .claude/agents/crisol-coordinator.md` shows no edit
  after the directive.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: coordinator follows the splitting directive`
  (docs only).
- **Expected effect on execution time:** wall time of a checkpoint (not a
  `crisol perf` probe).
- **Effort:** S.
- **Depends on:** agents-06, agents-09.

### agents-06: Worktrees start from an older point; no agent verifies its base

- **Rule or principle:** Principle 11.
- **Where:** [crisol-coordinator.md:11-17](../../../.claude/agents/crisol-coordinator.md#L11-L17),
  [crisol-coder.md:1-9](../../../.claude/agents/crisol-coder.md#L1-L9),
  [mutation-checker.md:6-8](../../../.claude/agents/mutation-checker.md#L6-L8).
- **What is wrong:** Reported: a worktree agent starts from an older commit
  than the phase branch, so each prompt has to begin with `git merge <branch>`
  (this run did). Nothing in the agent files says so. A coder that forgets
  builds on stale code (missing modules, old `bootstrap.py`) and produces a
  conflict at merge time. `mutation-checker` uses `isolation: worktree` too and
  runs `git diff main...HEAD`, which is empty or wrong if its base is not the
  branch.
- **Cost of keeping:** The coordinator must remember a line in every prompt; a
  miss costs a whole coder run.
- **Benefit of changing:** Add to the coder and mutation-checker, as step 0:
  "If the prompt names a branch, run `git merge <branch>` first, then
  `git log -1 --oneline` and say it in the report." The coordinator's template
  prompt carries the branch name. This is checkable: the report's first line
  must show the merge base.
- **Churn:** low.
- **Proof:** this task's own prompt began with "first `git merge phase-9`";
  `git grep -n "merge" -- .claude/agents` has only the coordinator's "merges"
  mention in CLAUDE.md, no agent file.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: base check as the first step of a writer`
  (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### agents-07: Stray and untracked files after a run

- **Rule or principle:** Principle 11, principle 4 (a commit changes only what
  it names).
- **Where:** [crisol-coder.md:14-21](../../../.claude/agents/crisol-coder.md#L14-L21),
  [mutation-checker.md:19-21](../../../.claude/agents/mutation-checker.md#L19-L21),
  [crisol-coordinator.md:13-14](../../../.claude/agents/crisol-coordinator.md#L13-L14).
- **What is wrong:** Reported: a stray file landed in the repo root, and a
  mutation run wrote an untracked `docs/perf-baseline.md`. The coordinator
  gives "the files it may touch" but the coder is not asked to check its own
  `git status`. The mutation-checker says "Leave the worktree clean" but has no
  step that verifies it, and it holds `Edit` and `Bash`, so a test run can write
  files. `.gitignore` covers caches and `mutants/` but not these.
- **Cost of keeping:** A stray file either enters a commit through `git add -A`
  or sits untracked until someone finds it; a root file is a one-way door once
  merged.
- **Benefit of changing:** One checkable line for writers: "Before the commit
  and again at the end, run `git status --short`; every line must be a file you
  were allowed to touch; stage files by name, never `git add -A`." For
  mutation-checker: "End with `git status --short` and `git diff --stat`, both
  empty, and put the output in the report." The coordinator spot-checks both.
  (Whoever writes `docs/perf-baseline.md` during a mutation run, a perf or
  mutate script or a test, is for the tooling readers; this finding only makes
  the leak visible at once.)
- **Churn:** low.
- **Proof:** `git grep -n "git status\|git add" -- .claude CLAUDE.md` shows no
  hits.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: end-of-run clean status for writers` (docs
  only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### agents-08: Writers that stop silently leave stale worktrees

- **Rule or principle:** Principle 11; lessons 2.14 (report without being
  asked).
- **Where:** [crisol-coder.md:42-47](../../../.claude/agents/crisol-coder.md#L42-L47),
  [crisol-coordinator.md:27-36](../../../.claude/agents/crisol-coordinator.md#L27-L36).
- **What is wrong:** Reported: worktree agents stopped without a report and
  their worktrees stayed under `.claude/worktrees/` (ignored by git, so
  invisible in `git status`). The coder's "Return:" paragraph describes a
  success report; the stop clause says "Stop and return, without committing"
  but not what to return. The coordinator has no step that lists or removes
  worktrees at the end of a checkpoint.
- **Cost of keeping:** Disk, confusing `git branch` lists, and work lost when a
  half-done branch is forgotten.
- **Benefit of changing:** Coder: "On every exit, success or stop, return: the
  branch, `git log -1`, `git status --short`, and the reason." Coordinator last
  step: `git worktree list`, then `git worktree remove` for each merged one
  and a note for each unmerged one.
- **Churn:** low.
- **Proof:** `git grep -n "worktree remove\|worktree list\|prune"` over the
  repo shows no hits in `.claude`, CLAUDE.md or the Makefile.
- **Public surface:** no.
- **Risk:** low. Removing a worktree is destructive: the coordinator should
  only remove ones whose branch is merged.
- **Proposed commit:** `docs: always report, even on stop` (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### agents-09: Coder cannot be messaged mid-run; the coordinator waits

- **Rule or principle:** Lessons 2.21 (do not wait idle), 2.22; principle 2.
- **Where:** [crisol-coordinator.md:11-35](../../../.claude/agents/crisol-coordinator.md#L11-L35),
  [lessons-learned.md:333-343](../../lessons-learned.md#L333-L343).
- **What is wrong:** Reported: a coder cannot receive a message mid-run, so a
  course correction means waiting for the end or starting again. The only
  statement of "do not wait" is lessons 2.21 (a lesson, which the coordinator
  does not read). The coordinator file has no rule on what to do during a
  coder run, how to hand a correction (a new coder call on the same branch with
  the delta), or how long a coder prompt can be before a split is cheaper.
- **Cost of keeping:** Idle coordinator time (the user's complaint of
  2026-12-20) and rework from an unreachable coder.
- **Benefit of changing:** Three lines in the coordinator file: (1) while a
  coder runs, start the read-only agents on commits already merged and the next
  independent piece; (2) never poll; (3) a correction is a new call on the
  same branch with the delta, and the original prompt must be complete enough
  to run without questions (files, title, branch, stop conditions).
- **Churn:** low.
- **Proof:** the coordinator file has no verb for waiting; lessons 2.21 is the
  only text, `git grep -n "idle\|wait" -- .claude` shows no hits.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: coordinator waiting rules` (docs only).
- **Expected effect on execution time:** wall time of a checkpoint.
- **Effort:** S.
- **Depends on:** agents-05.

### agents-10: Reviewers ask for permissions

- **Rule or principle:** Principle 11; lessons 2.22 (the human is not the
  bottleneck).
- **Where:** [crisol-reviewer.md:1-6](../../../.claude/agents/crisol-reviewer.md#L1-L6),
  [docs-auditor.md:9-14](../../../.claude/agents/docs-auditor.md#L9-L14);
  `git ls-files .claude` (no `settings.json`).
- **What is wrong:** Reported: reviewers stop to ask for permission. The
  reviewer has `Bash` without a list of what it may run; the docs-auditor has
  a good list in prose, which no tool enforces. No project settings file is
  tracked, so nothing pre-approves `git diff`, `git log`, `git show`, `grep`,
  `uv run crisol ... --help`.
- **Cost of keeping:** Each prompt is a pause for the user, in the setting where
  the lessons say the human is the bottleneck.
- **Benefit of changing:** A tracked `.claude/settings.json` with an allow list
  of the read-only commands, and the same list written once (in CLAUDE.md) and
  referenced by the reviewer and auditor. This is a permission setting, which
  agents cannot change on their own: only the user can approve it, and I did not
  verify which prompts appeared.
- **Churn:** none yet.
- **Proof:** `git ls-files .claude` lists only the six agent files;
  `.gitignore` ignores `settings.local.json`.
- **Public surface:** no.
- **Risk:** medium: an allow list that is too wide lets a reviewer run
  commands the user did not intend (`docker run` is excluded in the auditor
  prose for a reason). The user decides the list.
- **Proposed commit:** `chore: tracked read-only allow list`, a config file
  only; user decision.
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### agents-11: Stale bytecode rule lives in one agent only

- **Rule or principle:** Principle 9, principle 11.
- **Where:** [mutation-checker.md:15-16](../../../.claude/agents/mutation-checker.md#L15-L16),
  [lessons-learned.md:380-382](../../lessons-learned.md#L380-L382).
- **What is wrong:** Reported: stale `.pyc` caches hid a failure during hand
  mutations; `PYTHONDONTWRITEBYTECODE=1` fixes it. Only mutation-checker says
  so (one hit across CLAUDE.md, lessons, Makefile, pyproject and the agents).
  Lessons 2.23 asks "each coder to break its own code before it commits", a
  hand mutation by a coder or coordinator, who will not know the flag.
- **Cost of keeping:** A false "caught/survived" result, which defeats the
  mutation check itself.
- **Benefit of changing:** One line in CLAUDE.md under the mutation rule:
  "Break code by hand only with `PYTHONDONTWRITEBYTECODE=1 uv run pytest -q`."
  `make mutate` uses mutmut and is not affected. Putting the variable in
  `make test` would slow imports for everyone; not proposed.
- **Churn:** low.
- **Proof:** `git grep -c PYTHONDONTWRITEBYTECODE` over those files: 1 hit, in
  `mutation-checker.md`.
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: one line for hand mutations` (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** agents-12 (if 2.23's "coders break their own code" is kept).

### agents-12: Lessons-learned holds rules and counts that duplicate CLAUDE.md

- **Rule or principle:** Principle 9, principle 11; lessons 1 ("each lesson
  applies to any new project").
- **Where:** [lessons-learned.md:138-149](../../lessons-learned.md#L138-L149)
  (2.7), [:151-164](../../lessons-learned.md#L151-L164) (2.8),
  [:345-360](../../lessons-learned.md#L345-L360) (2.22),
  [:362-383](../../lessons-learned.md#L362-L383) (2.23).
- **What is wrong:** The file is a lessons record with a "Next time" line per
  lesson, and several of those are rules that also live in CLAUDE.md or an
  agent file. Copies I found: test first and contract tests per port (2.7 =
  CLAUDE.md Workflow); mutation at every checkpoint (2.8 = CLAUDE.md
  checkpoint rules); the docs-only standing merge (2.22 = CLAUDE.md line
  30-33); parallelize (2.21 = CLAUDE.md Splitting work). Lesson 2.7 states
  "2463 tests", a count that is stale the next commit (the docs-auditor is
  told to recount counts). Lesson 2.23's rule "ask each coder to break its own
  code before it commits" and "run the mutation-checker per piece on the risky
  modules" exist only here, so no agent follows them.
- **Cost of keeping:** Three places to edit and a file of 432 lines that agents
  do not read, so rules placed only there are inert (this is agents-13's
  mechanism).
- **Benefit of changing:** Rule: lessons keep what happened and why, with one
  link to the home of the rule in CLAUDE.md; "Next time" becomes "Rule:
  CLAUDE.md, section X" where a rule exists. Rules that exist only in lessons
  (2.23) are either moved to the coder and coordinator or marked "not adopted".
  Replace the test count with "see the CI log".
- **Churn:** low.
- **Proof:** sameness by file:line above; `git grep -n "2463"` shows the count
  in lessons only, while `docs-auditor.md` line 35 tells it to recount.
- **Public surface:** no.
- **Risk:** low; lessons is the user's file ("Edit the file in your own
  words"), so the user decides, not an agent.
- **Proposed commit:** `docs: lessons keep the story, rules link to CLAUDE.md`
  (docs only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** none.

### agents-13: Rules no agent can follow or check

- **Rule or principle:** Lessons 2.12 ("before writing a rule that needs the
  human to act, ask who runs it and how we will know it ran"), principle 11.
- **Where:** [CLAUDE.md:35-41](../../../CLAUDE.md#L35-L41),
  [CLAUDE.md:76-80](../../../CLAUDE.md#L76-L80),
  [CLAUDE.md:81-100](../../../CLAUDE.md#L81-L100).
- **What is wrong:** Rules that fall in three groups. (a) Nobody runs it:
  "Once the code works ... tell the user so they can review. Present: tests,
  implementation, make check output" (35-39) duplicates the checkpoint report
  and conflicts with "the user no longer reads the tests closely" (line 49);
  "keep about four writers at once, six only for small independent pieces"
  (79) has no counter; "Never use the GPU without the user's go-ahead" has no
  check, only the agents' discipline. (b) Only a human reviewer can judge:
  stepdown, small functions, tuples for related values, naming collections;
  ruff selects `E W F I B UP SIM N RUF PT C90 ARG PTH TID` and no `D` rules, so
  the docstring field lists (`:param`, `:returns:`, `:rtype:`) are not
  machine-checked at all; they depend on the reviewer. (c) Written for
  something not yet existing: "code-review skill on the batch" (line 56) is
  not an agent file.
- **Cost of keeping:** Inert rules weaken the live ones (lesson 2.12), and the
  reviewer list grows without a way to tell what it actually checked.
- **Benefit of changing:** Per rule, one of three outcomes written down:
  keep with a named checker (a tool or an agent); drop; or mark "advice". The
  concrete proposal: (a) delete 35-39 (the report format covers it); give the
  GPU rule to the coordinator as an explicit stop; replace the writer count
  with "about four", with the coordinator saying how many it started in the
  report. (b) Ask the reviewer to report, per checkpoint, which of its
  checks it did, so a silent skip shows. Whether to add a ruff docstring rule
  (a tooling change that needs the user and probably many edits) is a separate
  question: out of scope for this finding. (c) Name the skill or drop the line.
- **Churn:** CLAUDE.md is one of the most edited files.
- **Proof:** `git grep -n "select = " pyproject.toml` shows the rule set
  above (no `D`); `git ls-files .claude` shows no skill; no file counts
  writers.
- **Public surface:** no.
- **Risk:** low for deletions; the user owns each choice.
- **Proposed commit:** `docs: drop or assign each unchecked rule` (docs only).
- **Expected effect on execution time:** none.
- **Effort:** M.
- **Depends on:** agents-12.

### agents-14: CLAUDE.md carries per-phase checkpoint lists

- **Rule or principle:** Principle 6 (stale content is a liability), 11.
- **Where:** [CLAUDE.md:42-46](../../../CLAUDE.md#L42-L46) (phase 1 done, phase
  3 and 4 checkpoint commit numbers, phase 2 dropped).
- **What is wrong:** A rules file that agents read in full on every call holds
  a historical list ("Phase 1 is done (v0.2.0)", "commits 41, 47, 48
  (checkpoint A)") that belongs to the plan, which already names checkpoints.
  The current phases (7, 10, 9) are not listed, so the list is already both
  stale and incomplete.
- **Cost of keeping:** Every agent reads about six lines it cannot use; the
  plan and CLAUDE.md can disagree.
- **Benefit of changing:** Replace with "checkpoints are listed in the plan
  section of the phase". Saves about 6 of 124 lines.
- **Churn:** CLAUDE.md edits are mostly of this kind.
- **Proof:** `git grep -n "checkpoint A" -- docs/plan.md` shows the plan holds
  the lists as well (to be confirmed by the plan reader; I read only the
  Phase 9 section).
- **Public surface:** no.
- **Risk:** low.
- **Proposed commit:** `docs: move checkpoint lists to the plan` (docs only).
- **Expected effect on execution time:** none.
- **Effort:** S.
- **Depends on:** none.

### agents-15: `make` leaks a temporary directory on every run

- **Rule or principle:** Principle 5 (do the same with less), principle 11
  (the Makefile is agent-facing).
- **Where:** [Makefile:56](../../../Makefile#L56) (`HINTS_DIR := $(shell mktemp
  -d 2>/dev/null || echo /tmp)`).
- **What is wrong:** `:=` is evaluated when the Makefile is read, for every
  target, so `make check`, `make lint` and `make -n` each create an empty
  directory in `/tmp`, and only `review-hints` uses it. Seen: `ls -d
  /tmp/tmp.*` went from 5 to 6 after one `make -n lint` (I removed the one I
  created).
- **Cost of keeping:** One empty directory per `make` call, by every agent and
  CI step, and it is the only `shell` call that runs at parse time.
- **Benefit of changing:** Evaluate lazily: use `=` instead of `:=`, or put
  `mktemp -d` inside the recipe with a `trap`. `make check` stops creating
  directories and spends one fewer fork.
- **Churn:** the Makefile changes a few times per phase.
- **Proof:** observed, as above; `git grep -n HINTS_DIR` shows 2 uses, both in
  the `review-hints` recipe.
- **Public surface:** no (a developer target, not the `crisol` CLI).
- **Risk:** low; `make review-hints` is not part of CI.
- **Proposed commit:** `chore: evaluate the review-hints temp dir lazily`
  (Makefile only).
- **Expected effect on execution time:** negligible; not a probe.
- **Effort:** S.
- **Depends on:** none.

### agents-16: Checkpoint report format and `make check`

- **Rule or principle:** Principle 5, principle 11, lessons 2.12.
- **Where:** [CLAUDE.md:104-124](../../../CLAUDE.md#L104-L124),
  [crisol-coordinator.md:32-36](../../../.claude/agents/crisol-coordinator.md#L32-L36),
  [Makefile:1-21](../../../Makefile#L1-L21).
- **What is wrong:** `make check` is already as simple as it can be: one
  target, four named steps (`lint typecheck imports test`), the same gate in CI.
  I propose no change to its shape. The report is the heavy part. It asks for
  per-commit tables, a second list of line-range links "under the table", one
  line per test, then the "detailed per-file format" on request: the same
  diff data in three forms, which the PR diff already has ("the PR diff has the
  detail", CLAUDE.md:105). The user has stopped reading tests closely
  (CLAUDE.md:49), yet the one-line-per-test list is mandated and the coordinator
  is told to "not shorten them away".
- **Cost of keeping:** Every checkpoint pays to write line-range prose that no
  tool checks and that goes stale on the next commit ("line numbers refer to
  the current head").
- **Benefit of changing:** Keep: PR link, commits with hashes, one table per
  commit (file, +N/-M, what), the `make check` and CI result, mutation
  survivors, and "what differs from the plan and the one thing to check".
  Drop: the second line-range list (keep line links only for the findings that
  need them) and the one-line-per-test list, or ask for it only for tests that
  carry risk, as CLAUDE.md:49-51 already says. A shorter report is also quicker
  for the user, which serves lesson 2.22. The user decides what they read.
  Separately, if `make check` time matters, `check` can run its independent
  steps with `make -j`; I have no timing, and `crisol perf` can measure it (the
  `perf-tooling check` target exists), so it is a measurement first.
- **Churn:** CLAUDE.md format section: one commit.
- **Proof:** sameness inside CLAUDE.md: table (lines 108-112), line-range list
  (112-115), then the detailed form (123-124); the count of the format's
  items is 5, with the per-test list and the tests list repeated at 35-37.
- **Public surface:** no.
- **Risk:** low; a report format.
- **Proposed commit:** `docs: shorter checkpoint report` (docs only).
- **Expected effect on execution time:** none on `crisol perf`; less writing
  per checkpoint.
- **Effort:** S.
- **Depends on:** agents-13.

## Prompt length and overlap

| File | Lines | Overlap with another home |
|---|---|---|
| crisol-coder.md | 47 | 18 lines style (CLAUDE.md), 3 lines stop conditions (CLAUDE.md, coordinator) |
| crisol-coordinator.md | 37 | stop conditions; report format points to CLAUDE.md (good); parallel text out of date |
| crisol-reviewer.md | 21 | style list repeats coder and CLAUDE.md |
| docs-auditor.md | 36 | none; the read-only command list is the model for the reviewer |
| mutation-checker.md | 21 | `git diff main...HEAD` also in reviewer and auditor (fine) |
| walkthrough-writer.md | 17 | none |

After agents-03, 04 and 05 the agent files total about 150 lines instead of
179, the largest saving being the coder (47 to about 29). The shorter
description of the reviewer is better as "check CLAUDE.md Conventions" with
a list of what it must report back. I did not find an agent file to remove.
A "reader" agent for Phase 9 does not exist; the method file serves as its
prompt, which is enough (a new agent file would add length).

## Top five

1. agents-05: coordinator forbids parallel work while CLAUDE.md requires it.
2. agents-01 and agents-02: test first versus code-or-tests, and no check that
   a red run happened.
3. agents-03: coder style rules are an 18-line copy of CLAUDE.md.
4. agents-06 and agents-07: base check and clean `git status` as the first and
   last step of every writer.
5. agents-10: tracked read-only allow list so reviewers stop asking (user
   decision).
