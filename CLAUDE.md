# Crisol — instructions for Claude Code

Crisol is a local AI platform (chat, reflection loop, Open WebUI integration) running on
llama.cpp + llama-swap. The full approved plan is `docs/plan.md`. Read the relevant section
before every task; it is the source of truth. If a request conflicts with the plan, say so
and stop instead of improvising.

## Architecture rules (enforced by import-linter, see plan §6)
- Layers: `domain` → `application` → `infrastructure` / `entrypoints`. The `bootstrap` package (`src/crisol/bootstrap/`, ADR-0037) is the
  only package that instantiates adapters.
- `domain` is stdlib only: frozen, slotted dataclasses and `Protocol` ports. No pydantic, httpx or yaml.
- Define a port only in the phase that first uses it (plan §0, P4).
- Fakes live in `src/crisol/infrastructure/fakes/`, not in `tests/`.
- Sync code only. No async outside adapters that require it.
- Never add torch, transformers or unsloth as dependencies. No HTML/JS/CSS under `src/`.

## Workflow (plan §11)
- One commit = one behavior. Use the exact conventional-commit titles from plan §4.
- You write the tests and the implementation. Write the failing test first and run it to
  confirm it fails for the right reason. Then implement, then refactor.
- Ports get a contract test (`tests/contracts/`) parametrized over every implementation.
- Never assert on model-generated content in unit tests. Model quality is measured by the eval harness.
- Tests that need a GPU, llama-swap or Docker are marked `@pytest.mark.slow`.
- Never work on `main` directly, not even for docs or hotfixes. For every piece of work:
  1. update `main` and create a branch from it (`phase-N`, `hotfix/<topic>`, `docs/<topic>`);
  2. commit all the changes on that branch;
  3. open a draft pull request into `main` from the first commit and keep its summary current;
  4. squash and merge the PR (`gh pr merge --squash`) only when the user says the work is done
     and CI is green; the squash commit title is the PR title.
  Create tags only on `main`, after the merge, and only when the user asks.
  Standing rule (user, 2026-12-20): a PR that changes only documentation (no `src/`, `tests/`,
  `config/`, `deploy/`, version or release change) is squash-merged by the coordinator when CI is
  green, without asking; tell the user afterwards. CI runs on every PR; for a PR whose
  files are all `*.md` the `check` job only reports in seconds (the `main` ruleset requires it,
  so there is no `paths-ignore`). Exception: a PR that edits a licence notice or other public wording
  (not `README.md`) is not merged by the coordinator; tier 3 of `docs/decision-policy.md` keeps
  that with the owner. README rule (user, 2026-12-23): the coordinator may edit, approve and
  merge `README.md` changes, with as few modifications as possible unless the user instructs a
  larger one.
  Standing rule (user, 2026-12-22): the coordinator also squash-merges a small code PR, and tells
  the user afterwards, when CI is green on the exact head commit, a fresh locked checkout passes
  `make check`, the review finds no real bug left, and the change adds no port or dependency and
  changes no default. Tags and releases still need the user. In Phase 15 the coordinator applies the findings the
  owner approved and the low-risk behavior-preserving ones; release, tags and structural changes stay
  with the owner (`docs/decision-policy.md`).
- Run `make check` before every commit. Do not commit if it fails.
- Once the code works and `make check` passes, commit it on the work branch, then tell the user so they can review.
  Present, in this order:
  1. the tests, with one plain-language line per test stating the behavior it specifies;
  2. the implementation;
  3. the `make check` output.
- The user reviews and may ask for changes; apply them as further commits on the same branch.
- Check that CI is green on GitHub, not just `make check` locally, before saying work is ready or merging.
  CI runs on every PR; a docs-only PR gets a quick `check` (the slow steps are skipped), because
  the `main` ruleset requires that job.
- A PR is self-contained and self-conclusive (rule, user, 2026-12-23). Before it is marked ready or
  merged, everything that can be verified is verified and written as a result: the review and the
  mutation check run on the FINAL head (re-run after a fix batch), CI is green on that head, and
  a real-system check is done where it is possible without a window (read-only or dry-run, in
  scratch). A report has no "Not verified" list of things the coordinator could have checked. What
  truly cannot be verified in the PR (it needs the user's GPU, a download window, time or a fork
  account) is asked for up front, in one question, before the PR is called ready, and then done.
  What is left after the merge is a backlog item with an owner, never a loose end.
- Work in batches (checkpoints). Do several plan commits in a row, each test-first with its own
  commit, and stop only at the checkpoint. The status of finished phases is in `docs/plan.md`, `CHANGELOG.md` and the git tags.
  Phase numbers are the order of ideation, not of execution (plan §4).
  The user reviews the decisions and the
  report; style is enforced by tools and by the conventions below. Since 2026-12-13 the user no
  longer reads the tests closely. Test quality is therefore checked by `crisol-reviewer` and
  `mutation-checker` at every checkpoint: the report lists the surviving mutants and points out the
  few tests that carry risk. The one-line-per-test list stays in the report.
- Stop before the checkpoint only when: the plan is silent or conflicts with the request;
  something needs the user's hardware beyond a granted window, or a choice not yet made (a model,
  a license); a dependency has a non-permissive license or is banned, or a change breaks the
  layering rules; or a failure is not fixed after two tries. Ask, and wait. A new port, ADR or
  dependency no longer stops the work when the conditions in `docs/decision-policy.md` hold
  (owner grant, 2026-12-22); the report lists it.
- Decisions: `docs/decision-policy.md` says which decisions the coordinator takes alone, which it
  takes and reports, and which it always asks first, and how phases are queued.
- At each checkpoint: verify CI is green on GitHub, run the code-review skill on the batch, and
  add a walkthrough to `docs/walkthrough/` (layers touched, reading order, key decisions). The
  user can read it on demand; there is no quiz.
- At each checkpoint: run `make mutate FILES=<changed modules>` as a first pass (mutmut from an
  external uv environment, not a dependency; `mutmut results` lists survivors); `mutation-checker`
  stays for semantic breaks.
- At each checkpoint: run `docs-auditor` together with `crisol-reviewer` and `mutation-checker`; it
  checks the docs against the code and the running system, and its HIGH and MEDIUM findings go to
  `crisol-coder` as `docs:` fix commits on the same branch before the report.

## Splitting work (directive, user, 2026-12-20)
- Split every task into as many small, manageable pieces as possible, preferably pieces that
  do not touch the same files (separate modules, tests, docs), and hand them to several
  agents (`crisol-coder` and the others) at the same time. Do this by default, not only
  when the user asks. The human must not be the bottleneck, and one agent working alone on
  a long list is the slow path.
- Plan the split before starting: list the pieces, the files each one may touch, and the
  order in which the branches merge. Pieces that must touch the same file run one after the
  other.
- Agents that write in parallel each work in their own git worktree and branch, so they do
  not collide. The coordinator merges the branches with `--no-ff`, resolves conflicts, runs
  `make check` and pushes. Read-only agents (review, mutation check, docs audit,
  walkthrough) run in parallel with the writers.
- Limit: the machine and the tokens. Heavy jobs (`make mutate`, the full test suite) run
  `nice -n 19`; keep about four writers at once, six only for small independent pieces,
  unless the user says there is room. Never use the GPU without the user's go-ahead.

## Token budget (directive, user, 2026-12-20)
- Watch the remaining tokens and the time to the reset, whenever the session shows them. Be more
  careful the further the reset is. Where the session does not show them, work frugally and
  say so in the report instead of guessing.
- When the tokens are about to run out, stop starting new work and leave everything in a state
  from which it can resume: finish or park running pieces, merge what is green, push every
  branch, keep the draft PR summary current, and write or refresh a resume note in
  `docs/research/` (branch, last commit, running agents and their worktrees, what is merged,
  what is next, open decisions for the user). Then tell the user.
- After a reset, read that note first.

## After a release (directive, user, 2026-12-20)
- A GitHub release is titled `v<version>` (for example `v1.0.0`, `v1.0.1`), the same as its tag (rule, user, 2026-12-22).
- After the release tag of a phase is pushed, delete the merged branches other than `main`, local
  and remote, and remove their worktrees. Check each is merged first and keep any that is not.

## Conventions
- Python 3.12, uv, ruff (line length 79), mypy --strict.
- Python files are ordered: constants, classes, functions, then tests (tests last).
- Stepdown rule: within functions, the high-level function comes first and the helpers it calls
  follow it, in the order it calls them. Keep functions small: split a function when it does
  more than one step.
- Group related values in one tuple (or a typed object) when they are used together, instead of
  repeating several variables.
- Readability: name any literal collection used in a loop or comparison, and split dense
  comprehensions one clause per line. A cheap constant used in only one place is defined next
  to that use (a local variable); module-level constants are for values shared by several
  functions or expensive to build.
- Docstrings: opening quotes on their own line, text on the next, wrapped to the line length.
- Docstrings use reStructuredText field lists (PEP 287), not Google or NumPy style. Every
  function, method and test has `:param Type name: meaning`, `:returns:` plus `:rtype:`, and
  `:raises Type:` when it can raise. Omit `:param` when there are no arguments. Classes document
  fields with `:ivar Type name:`. A test returns `None`: say in `:returns:` what a pass means.
- No E203: never put whitespace before `:`. `ruff format` writes `x[a + 1 :]`, so avoid complex
  slice bounds: assign the bound to a variable first (`start = ...; x[start:]`). Ruff enforces E203.
- Each port docstring lists its invariants and a `Since:` version.
- Significant decisions get an ADR in `docs/adr/` (template: `0000-template.md`).
- Update `CHANGELOG.md` (Keep a Changelog) for user-visible changes.

## Checkpoint report format (mandatory, use at every checkpoint)
Keep it short; the PR diff has the detail. In plain prose with clickable links:

1. Open with the checkpoint (which plan commits) and the PR link. List each commit as
   `N. <hash> <title>`; say how to see a diff: `git show <hash>`.
2. For each commit, a table `File | Lines | What it is`. Every file name is a clickable link and
   `Lines` gives `+N/-M` (a new file is `+N`). Links are relative workspace paths
   (`[file.py](src/file.py#L10-L25)`) so they open in VS Code. Never link to the GitHub page
   (only the PR link is a URL). Line numbers refer to the current head of the branch.
   Under the table, for every file in table order, list the modified line ranges as clickable
   links (`[file.py](src/file.py#L10-L25)`) and say in one line what was done in each fragment
   (for a modified file only the changed ranges; for a new file its main blocks).
3. The tests as one plain-language line per test (grouped by commit).
4. `make check` output summary and whether CI is green on GitHub; whether deliberate bugs were
   caught by the tests (mutation check).
5. Close with "What's different from the plan" (anything added that the plan does not contain)
   and the one thing most worth checking.

The detailed per-file, per-line-range format (one heading per file with line-range links and
`+N/-M` counts, table order equal to text order) is used when the user asks for it.
