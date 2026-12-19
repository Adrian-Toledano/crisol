# Lessons learned

Written 2026-12-19, from Crisol, the first AI-assisted project of its
author. The goal is to reuse these lessons so the next projects are better,
bigger, faster to build, robust and useful, and possibly become a product.
Each lesson is stated so it applies to any new project; Crisol is only the
evidence.

## 1. How to use this file

- At the start of a new project, copy section 3 (the planning gate) into
  that project's plan and answer it before writing code.
- At each checkpoint, read section 2 again and ask which lesson applies.
- Section 4 is for when the project may become a product.
- Open questions we have not answered yet are in
  [open-questions.md](open-questions.md).
- Section 5 is yours. Edit the file in your own words; add lessons as they
  appear.

## 2. Lessons

Timeline (dates from the git log and the ADRs):

- 2026-12-13: the reflection loop and the server are deferred
  ([ADR-0022](adr/0022-defer-reflection-loop-and-server.md)).
- 2026-12-19: tests are moved to a temporary home (`623dd0b`).
- 2026-12-19: docs that called v0.5.0 released are corrected (`5e92fef`).
- 2026-12-19: the `connect copilot --write` claim is checked (`36322ae`).
- 2026-12-19: a 49152 preset is added for the 1.7B model (`d9fb97c`).
- 2026-12-19: the real window is found to be 40960 (PR #19).
- 2026-12-19: a drafted phase is withdrawn after a scope check
  ([ADR-0031](adr/0031-web-automation-lives-outside-crisol.md)).
- 2026-12-19: the user decides not to be quizzed on the code; the rule is
  dropped (lesson 2.12).

### 2.1 Plan longer before executing

- Lesson: with AI assistance, execution is fast, so ideation and planning
  are the cheap place to find mistakes. Spend more time there.
- What happened: whole phases were deferred or withdrawn after they were
  planned: the reflection loop and the server
  ([ADR-0022](adr/0022-defer-reflection-loop-and-server.md)), and a drafted
  phase withdrawn after a scope check
  ([ADR-0031](adr/0031-web-automation-lives-outside-crisol.md)). The
  phase notes in [plan.md](plan.md) record them.
- How we learned it: two planned pieces of work were later deferred or
  withdrawn. The author concluded that, since execution is now fast,
  planning longer is the cheaper place to find those mistakes.
- Next time: do the planning gate (section 3) before the first commit of
  the project and of each phase.

### 2.2 Ask "does this belong in the project?" before planning a feature

- Lesson: a use case is not a feature. A use case can be a separate
  project that uses yours as its base.
- What happened: the scope check in
  [ADR-0031](adr/0031-web-automation-lives-outside-crisol.md) found that
  nothing else in the project would use the ports the drafted phase needed,
  and that a separate project could use the existing endpoint unchanged.
  The ADR keeps a "stay lean and on objective" principle.
- How we learned it: a phase had already been fully drafted. Then the
  author asked whether it belonged in the project at all, the scope check
  said no, and the phase was moved out (ADR-0031).
- Next time: write the project's objective in one sentence. For each new
  feature ask whether it serves that sentence or a different product.

### 2.3 Verify against the real system early

- Lesson: configuration that looks right can be changed by the real system.
  Run the real thing before building on an assumption.
- What happened: a window of 49152 tokens was configured, but the server
  capped it at the model's trained 40960
  ([PR #19](https://github.com/Adrian-Toledano/crisol/pull/19), commit
  `daa74b6`; see [editor.md](editor.md)). The editor's agent mode sends
  about 36k tokens before the user types, which decides the minimum window
  ([editor.md](editor.md)).
- How we learned it: in the author's real VS Code session, agent mode sent
  36-38k prompt tokens, so a 16384 window failed with HTTP 400. A 49152
  preset was added and the author got it working. Later `crisol doctor`
  flagged the preset as below its window, and a one-token request showed
  the server really used 40960 (PR #19).
- Next time: when the plan depends on a real system (hardware, a server, a
  third-party tool), run a small spike against it first and record the
  numbers.

### 2.4 An assistant can be wrong with confidence

- Lesson: ask for evidence before acting on a claim that something is
  broken or that a command will work. Check environment assumptions.
- What happened: the assistant claimed that
  `connect copilot --write --yes` printed "unchanged" while the file had
  changed. That was wrong; the likely explanation is that the author had
  already run the command in his own terminal moments before. Two tests
  were added to pin the behavior (commit `36322ae`). Setup commands were
  first given without the three settings a real run needs (provider,
  runtime, registry); this was corrected, and [editor.md](editor.md) now says to set them for real
  runs.
- How we learned it: the assistant reported a bug in `connect copilot
  --write`, and tracing the code showed there was none. Setup commands it
  had given also left out three settings, which made `crisol doctor` print
  misleading output. Both were corrected, and the author now asks for
  evidence first.
- Next time: ask "show me" (the output, the file, the failing test) before
  accepting a diagnosis, and have the assistant check before it claims a
  bug. After a fix, add a test that pins the behavior.

### 2.5 Isolate tests from the real home directory from day one

- Lesson: tests must never read or write the user's real files.
- What happened: commit `623dd0b` made every test run with a temporary
  home ([tests/conftest.py](../tests/conftest.py)), with a test that guards
  it ([tests/unit/test_isolation.py](../tests/unit/test_isolation.py)). The
  cause is an inference (a mutated test
  ignoring `XDG_CONFIG_HOME`) and was not reproduced.
- How we learned it: the isolation came after code that writes editor
  settings already existed. A test or mutation run is believed to have
  written to the real settings folder, so every test was moved to a
  temporary home.
- Next time: add the isolation fixture in the first commit that has tests.

### 2.6 Docs drift faster than code

- Lesson: audit the docs against the code, and call something released
  only after it is merged and tagged.
- What happened: commit `5e92fef` corrected docs that said v0.5.0 was
  released when it was only built and waiting for the merge. The
  [docs-auditor](../.claude/agents/docs-auditor.md) agent now checks the
  docs at each checkpoint.
- How we learned it: the docs said v0.5.0 was released while it was only
  built and waiting for the merge. The error was found and fixed
  (`5e92fef`), and a docs audit was added to every checkpoint.
- Next time: put a docs audit in the checkpoint routine from the start.

### 2.7 A robust test suite helps greatly

- Lesson: a large, fast suite is what lets you accept fast AI-written
  changes with confidence.
- What happened: 2463 tests run in the default check, with a contract test
  for every port ([tests/contracts/](../tests/contracts/)), fakes kept in
  the repository, and tests written before the code. This is the author's
  own observation.
- How we learned it: the author reports that the suite helped greatly. It
  let fast AI-written changes be accepted with confidence.
- Next time: write the test first, give every port a contract test, keep
  fakes in the source tree, and keep the suite fast.

### 2.8 Mutation testing works

- Lesson: when you stop reading the tests closely, add a second check of
  test quality. Mutation testing breaks the code on purpose and shows which
  changes no test notices.
- What happened: the assistant suggested it and the author reports it
  works great. It runs at every checkpoint with `make mutate FILES=...`
  (see the checkpoint rules in [CLAUDE.md](../CLAUDE.md) and the
  [Makefile](../Makefile)), next to a reviewer agent.
- How we learned it: the author stopped reading the tests closely, so the
  assistant suggested mutation testing as a second check. The author tried
  it and says it works great.
- Next time: add it once the suite is large enough to trust, and review
  the surviving mutants at each checkpoint.

### 2.9 Small commits, a draft PR, green CI before merge

- Lesson: one commit is one behavior; the work lives on a branch with a
  draft pull request from the first commit; merge only when CI is green.
- What happened: this is the workflow in [CLAUDE.md](../CLAUDE.md) and
  [ADR-0018](adr/0018-development-workflow.md). It keeps each change easy
  to review and to revert.
- How we learned it: the workflow was written down as a rule
  ([ADR-0018](adr/0018-development-workflow.md)) and has been followed
  since. Even the docs work in this file goes through a branch and a PR.
- Next time: set the same workflow up before the first feature.

### 2.10 Decisions in ADRs; the plan stays the source of truth

- Lesson: write significant decisions down with their alternatives, keep
  one plan as the source of truth, and when a request conflicts with the
  plan, say so instead of improvising.
- What happened: [docs/adr/](adr/) holds the decisions and
  [plan.md](plan.md) the phases. The assistant is told to stop and report a
  conflict ([CLAUDE.md](../CLAUDE.md)).
- How we learned it: the deferrals and the withdrawn phase (2.1) were
  each recorded as an ADR and in the plan, so the reasons stayed findable.
  That is why this file can point to them.
- Next time: start the ADR folder and the plan in the first week.

### 2.11 Steering is not understanding: stay curious

- Lesson: directing the work is different from understanding it. Keep
  asking why. How much the human must understand, and how, is still open:
  see [open-questions.md](open-questions.md).
- What happened: the author learned a lot while steering, even though the
  assistant executes. Walkthroughs ([docs/walkthrough/](walkthrough/)) are
  written at each checkpoint for him to read on demand.
- How we learned it: the author directed the work and the assistant
  executed it, and the author found he learned a lot anyway. He asked that
  this be kept as a lesson: stay curious.
- Next time: read the walkthroughs, ask the assistant to explain a
  decision, and try to predict the answer before asking.

### 2.12 Do not make the human the bottleneck

- Lesson: review decisions and interfaces, not everything. Automate the
  checks (tests, mutation testing, docs audit). A rule that is not executed
  should be removed.
- What happened: the project had a rule that the author would be quizzed on
  each walkthrough. It was never run, and it was removed from
  [CLAUDE.md](../CLAUDE.md). The author's words: "if the rule is not being
  executed is the same as if the rule does not exist."
- How we learned it: the author realized he was the bottleneck of the
  development and decided not to be quizzed. The rule was dropped.
- Next time: before writing a rule that needs the human to act, ask who
  runs it and how we will know it ran. If nobody, do not write it.

## 3. Planning gate checklist

Answer at the start of a project and of each phase.

- [ ] Objective: which sentence of the project objective does this serve?
- [ ] Use case versus feature: is this a feature of this project, or a use
      case that belongs in another project built on this one?
- [ ] Smallest capability: what is the least that delivers the value?
- [ ] Existing tool: does a tool that already exists do this?
- [ ] Spike: if the plan depends on real hardware or a real system, has a
      small test against it been run, with numbers recorded?
- [ ] Definition of done: how will we know it is finished?
- [ ] Cut criteria: what would make us cut or defer it?

## 4. From project to product (questions only)

- Who is the user?
- What problem do they have today, and how do they solve it now?
- How will we measure success?
- What is the smallest release that is useful to them?
- What do we cut from the first release?
- What would make them stop using it?
- What does it cost to run and to support?

## 5. Notes from the user

- 2026-12-19: "I should have invested more time on the planning and
  ideation phase. Now that execution is faster I can take more time to plan
  before execution."
- 2026-12-19: "Have a robust suite of test, I believe that has help
  greatly. Also thanks for telling me about mutation test, those are
  working great."
- 2026-12-19: "Stay curious, I have learn a lot on this project even
  though I am steering, but you the AI is the one executing."
