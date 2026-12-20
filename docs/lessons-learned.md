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
- Also: execution is now fast, so more time and effort should go into
  planning. Question a phase for its value before planning it: Phase 2 was
  deferred after the author asked why the reflection loop was needed at
  all.
- Next time: do the planning gate (section 3) before the first commit of
  the project and of each phase, starting with "why do we need this?".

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

### 2.13 Plain language before a decision

- Lesson: a decision question full of internal jargon cannot be answered.
- What happened: at least five times the author answered "What?" or said
  he did not understand the question.
- How we learned it: it happened on when a model would start running,
  on whether localhost was enough or another machine should reach the
  models, on a list that mentioned Continue models and llama-swap API
  keys ("What are continue models?"), and on two numbered decisions. Each
  needed an extra round of explanation before he could decide.
- Next time: explain the options and tradeoffs in plain words first, then
  ask.

### 2.14 Report progress without being asked

- Lesson: the human cannot see what the agents are doing, so silence looks
  like a stall.
- What happened: the author asked "Any update?" at least 16 times, and
  twice asked whether a stuck mutation checker was done.
- How we learned it: he cannot see the agents, so all he saw while they
  worked was silence.
- Next time: report progress proactively, in a line or two, at each
  step or wait.

### 2.15 Destructive actions need explicit arguments

- Lesson: a command that deletes must not guess what to delete.
- What happened: the author asked that `runtime unload` with no argument do
  nothing, and that deleting the model file, the presets and the entry be
  independent choices, with "all" written out.
- How we learned it: reviewing the runtime commands, the author asked
  that `crisol runtime unload` with no argument do nothing, with a special
  value or a separate command to unload everything. Later, on
  `model remove`, he said it was easy to confuse deleting the model file,
  its presets and its config entry, and decided they must be independent
  choices, plus a third option to delete all.
- Next time: make destructive commands do nothing without an argument, one
  flag per thing deleted, and "all" explicit.

### 2.16 Do not write a guessed layout into the user's real config

- Lesson: same idea as 2.5, for the user's live files: do not write what
  you have not confirmed.
- What happened: for Copilot the config was printed for the author to
  paste until the layout was confirmed. Writing came after, with a backup.
- How we learned it: asked to make `crisol connect copilot` write the
  editor settings, the assistant recommended printing the config to paste,
  because the file layout was a guess and a wrong write could break the
  author's real VS Code setup. The layout was confirmed with his help in
  the VS Code UI (custom endpoint, response format), and only then was
  `--write` used on the real file, with a backup.
- Next time: print first, confirm the layout, then write, with a backup.

### 2.17 Naming is a deliberate decision

- Lesson: names end up in ids, files and commands, so changing them later
  is expensive.
- What happened: "profile", "variant" and "preset" took three rounds, and
  ids were held until it was settled.
- How we learned it: the author questioned "profile", preferred
  "variant", the assistant noted "preset" is technically more correct, and
  he settled on "preset" after three rounds. Making model ids readable
  waited until the word was settled. The default, lightest model's display
  name was also changed so it identified the model.
- Next time: settle names before they appear in ids, files and commands.

### 2.18 Third-party UI is part of the product

- Lesson: what the user sees in someone else's tool is part of our result.
- What happened: the Copilot models appeared on a different tab and looked
  missing.
- How we learned it: after `connect copilot --write`, the author opened
  Copilot chat, saw only the project's agents and no models to run, and
  asked if that was expected. The models were on another tab (Manage
  Language Models). He found it himself and suggested making that tab
  easier to find.
- Next time: check where the third-party tool shows our output, and say so
  in the docs.

### 2.19 Explain tradeoffs before the choice

- Lesson: the author decides better with options laid out.
- What happened: he regularly asked for options with advantages and
  disadvantages before deciding.
- How we learned it: he asked "elaborate on the options, tell me the
  advantages and disadvantages", and to compare options A and B and say
  whether there were others. He also asked the assistant to justify its
  recommendations, for example why the assistant should author benchmark
  tests at all.
- Next time: present each choice with its options, advantages and
  disadvantages, and a recommendation.

### 2.20 Plan upfront, split into pieces, give them to different agents

- Lesson: plan the whole phase first, then split it into pieces that
  touch different files, give each piece to its own agent, and unify at
  the end.
- What happened: Phase 6 Step 2 ran as five pieces in separate worktrees.
  Phase 7 wave 1 ran as eight pieces, about 3400 tests, and merged with no
  conflicts in about an hour. Three things made it safe: a serial
  foundation first (shared types and empty packages, no shared files), a
  table of pieces with the files each one owns and its dependencies, and
  one branch and one PR.
- Costs we saw: tokens, and a rate limit was hit. Review debt builds up
  (hundreds of surviving mutants to look at). There were some test-first
  slips. Unifying at the end takes work. The serial foundation cannot be
  skipped.
- How we learned it: on 2026-12-19 the author saw that the project went
  much faster when phases were split into small changes, given to
  different agents, and unified afterwards. He said this reinforces that
  planning upfront matters.
- Next time: write the table of pieces (owned files, dependencies) in the
  plan before any agent starts, and build the serial foundation first.

### 2.21 The AI should parallelize its own work too

- Lesson: while one agent runs, start the independent work instead of
  waiting idle.
- What happened: waiting for a coder agent while nothing else ran made the
  run longer than needed.
- How we learned it: on 2026-12-20 the author said to try to parallelize
  what the AI does, because it speeds up the process.
- Next time: while an agent runs, start the independent checks (`make
  mutate`, the mutation checker, docs work, the next piece). Report
  progress without being asked (see 2.14).

### 2.22 The human must not be the bottleneck

- Lesson: keep the human on the decisions only they can make: what to
  build, what a term means, the user's hardware. Do not ask them to
  approve routine, reversible steps one at a time, such as status
  questions or docs-only merges.
- What happened: the author had to ask for updates and to say "merge" for
  steps that carried little risk. This repeats 2.12 and 2.14 for the
  parallel setting, where many pieces wait on one person.
- How we learned it: on 2026-12-20 the author said that as a human he has
  to try to avoid being the bottleneck.
- Next time: offer standing rules. A rule is not applied until the user says
  so. The first one was approved on 2026-12-20: a PR that changes only
  documentation is squash-merged by the AI when CI is green, without asking;
  the AI tells the user afterwards. Code, releases and tags still need the
  user's word. The AI reports progress by itself.

### 2.23 Mutation checks find missing tests; a real server finds what they cannot

- Lesson: a mutation check breaks the code on purpose and lists the breaks
  the tests do not notice. It finds missing tests, not bugs. Run it per
  piece on code where a mistake costs something: anything that asks before
  using the GPU, writes a preset or config, vetoes a result or decides one.
  For display-only code (table layout, message wording) the cheap
  `make mutate` pass at the end is enough. Keep a test against the real
  server as a gate for anything that talks to it.
- What happened: in Phase 7 the checks found that the `--yes` flag could be
  ignored, that the quality guard could score the baseline twice, that
  `tune apply` could write the baseline as the tuned setting, and that the
  llama-swap config sync had no test. None was a bug in the code, but
  nothing would have caught a later change. The one real bug, a reload
  check that never matched a context size the server rounds up, came from
  the live test on the real server, which no fake or mutation could show.
- How we learned it: on 2026-12-20 the author asked whether the mutation
  check was necessary and whether to run it more often.
- Next time: ask each coder to break its own code before it commits, which
  makes the later rounds smaller. Run the mutation-checker per piece on the
  risky modules. Do not chase survivors that only change wording, layout or
  behavior that is the same.

## 3. Planning gate checklist

Answer at the start of a project and of each phase.

- [ ] Value: why do we need this at all? Would we notice if we dropped it?
- [ ] Objective: which sentence of the project objective does this serve?
- [ ] Use case versus feature: is this a feature of this project, or a use
      case that belongs in another project built on this one?
- [ ] Smallest capability: what is the least that delivers the value?
- [ ] Existing tool: does a tool that already exists do this?
- [ ] Spike: if the plan depends on real hardware or a real system, has a
      small test against it been run, with numbers recorded?
- [ ] Names: are the names of the new things settled before they appear in
      ids, files and commands?
- [ ] Third-party UI: where will the user see our output in someone else's
      tool?
- [ ] Destructive actions: do they need explicit arguments, with nothing
      done by default?
- [ ] Options: have the tradeoffs been written in plain words before asking
      the author to choose?
- [ ] Pieces: is the work split into pieces with owned files and
      dependencies, with a serial foundation first, so agents can run in
      parallel?
- [ ] Human decisions: which steps need the author, and which can follow a
      standing rule he has approved?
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
