# Open questions

Questions we have not answered yet. Each entry says what we know, what we
do not, and what would settle it.

## Keeping the human in the loop

Question: how do we keep the human involved in development? How does the
human assimilate the project knowledge needed to work with it effectively?
Is that still necessary, or is it now a different skill (judging and
verifying rather than writing)? How would we know, and what would we
measure?

What we know:

- The assistant was wrong with confidence twice in this project (see
  lesson 2.4 in [lessons-learned.md](lessons-learned.md)).
- Decisions such as the scope check came from the human understanding the
  plan.
- A quiz on the walkthroughs was a rule that was never run. It was dropped
  because the human became the bottleneck (lesson 2.12).

What we do not know:

- How much project knowledge the human needs to judge the assistant's work.
- Whether reading is enough, or whether the human must also write.

Candidate alternatives:

- Explain a change back before approving it.
- Read walkthroughs on demand.
- Review decisions and interfaces, not every line.
- What the human must know: architecture and ports, decisions and their
  reasons, how to verify with `make check` and `crisol doctor`, and where
  the risks are.

What would settle it: a measure to choose, such as how often the human
catches a wrong claim, or the time from a change to its approval, compared
across the alternatives above.

## Parallel work with less oversight

Question: for the next project, or the next phase, can we plan as much as
possible upfront so the assistant can develop with less oversight? Phases
would remain, but be split into small pieces so several agents can work in
parallel. An agent whose piece is stuck moves on to another piece.

What we know:

- So far coders ran one after another, because commits share the `bootstrap` package,
  `CHANGELOG.md` and `tests/contracts/harness.py`.
- The author agreed in principle to parallel coders if they cannot collide.

Evidence from two runs (2026-12-19/20):

- Phase 6 Step 2: five pieces in worktrees.
- Phase 7 wave 1: eight pieces, about 3400 tests, merged with no conflicts
  in about an hour. It worked because of a serial foundation, a table of
  pieces with owned files, and one branch and PR.
- See lessons 2.20 to 2.22 in [lessons-learned.md](lessons-learned.md).

Caveats:

- Token cost, and a rate limit was hit.
- Review debt builds up (hundreds of surviving mutants).
- The planning effort moves to the front, and the serial foundation
  cannot be skipped.

The question is still open: how much oversight can we remove?

What we do not know:

- How much upfront planning is enough.
- How to detect a hidden dependency between pieces.
- What an integration failure costs.

Candidate alternatives:

- One git worktree per agent.
- A clear owner for each file.
- A design that avoids shared-file conflicts, for example one CHANGELOG
  fragment per piece, and registration without editing a central file.
- Someone who owns merge order and integration checks.
- A stuck piece must not block the others.
- Pieces small enough that the upfront plan states each one's files and
  acceptance test.

What would settle it: try it on one phase and compare time, conflicts and
defects with the sequential flow.
