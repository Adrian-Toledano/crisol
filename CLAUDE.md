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
- Run `make check` before proposing a commit. Do not commit if it fails.
- Do not commit or push until the user has reviewed. Present changes in this order:
  1. the tests, with one plain-language line per test stating the behavior it specifies;
  2. the implementation;
  3. the `make check` output.
- Stop after each commit and wait for approval before starting the next.

## Conventions
- Python 3.12, uv, ruff (line length 100), mypy --strict.
- Each port docstring lists its invariants and a `Since:` version.
- Significant decisions get an ADR in `docs/adr/` (template: `0000-template.md`).
- Update `CHANGELOG.md` (Keep a Changelog) for user-visible changes.
