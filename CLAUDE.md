# Crisol — instructions for Claude Code

Crisol is a local AI platform (chat, reflection loop, Open WebUI integration) running on
llama.cpp + llama-swap. The full approved plan is `docs/plan.md`. Read the relevant section
before every task; it is the source of truth. If a request conflicts with the plan, say so
and stop instead of improvising.

## Architecture rules (enforced by import-linter, see plan §6)
- Layers: `domain` → `application` → `infrastructure` / `entrypoints`. `bootstrap.py` is the
  only module that instantiates adapters.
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
  4. merge the PR (merge commit) only when the user says the work is done and CI is green.
  Create tags only on `main`, after the merge, and only when the user asks.
- Run `make check` before every commit. Do not commit if it fails.
- Once the code works and `make check` passes, commit it on the work branch, then tell the user so they can review.
  Present, in this order:
  1. the tests, with one plain-language line per test stating the behavior it specifies;
  2. the implementation;
  3. the `make check` output.
- The user reviews and may ask for changes; apply them as further commits on the same branch.
- Check that CI is green on GitHub, not just `make check` locally, before saying work is ready or merging.
- Stop after each commit and wait for the user's review before starting the next.

## Conventions
- Python 3.12, uv, ruff (line length 79), mypy --strict.
- Python files are ordered: constants, classes, functions, then tests (tests last).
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

## Commit report format (mandatory, use after every commit)
Report each commit in this shape, in plain prose with clickable links:

1. Open with: `Commit N is <hash>. To see the raw diff yourself, run git show <hash>.`
   Say whether files are new or modified.
2. A table of files: `File | Lines | What it is` (mark generated files as such). Every file name
   in the table is a clickable link, e.g. `[pyproject.toml](pyproject.toml)`. The `Lines`
   column gives lines added and removed (`+N/−M`; a new file is `+N`).
3. Divide the description of code fragments by file: one heading per file, in the table's
   order (the table order and the text order must be identical), with that file's own clickable line-range links, e.g.
   `[pyproject.toml](pyproject.toml#L1-L17)`, one line per section or function saying what
   it does. Never mix fragments of different files in one list. For modified files,
   list only the changed ranges and why. Each file heading states its added and removed
   line counts, e.g. `pyproject.toml (+17/−0)`.
4. Tests (one plain-language line per test), then implementation, then `make check` output,
   as the workflow above requires.
5. Close with "What's different from the plan" (a short list, including anything
   added that the plan does not contain) and the one thing most worth checking.
