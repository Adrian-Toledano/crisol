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
