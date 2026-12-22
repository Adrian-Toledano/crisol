# Contributing

Crisol is a one-maintainer portfolio project. Issues are welcome. Pull
requests are welcome too, but a review or a merge is not promised.

## Rules

- `docs/plan.md` is the source of truth. If a change conflicts with it, open an
  issue first.
- Write the failing test first, then the code.
- `make check` must pass before you open a pull request.
- Use conventional commit titles (`feat:`, `fix:`, `docs:`, `test:`, ...).
- Keep pull requests small: one behavior each.
- Do not add torch, transformers or unsloth as dependencies.
- The layering (domain, application, infrastructure) is enforced by
  import-linter; `make check` runs it.
- Never post secrets, tokens or private data in issues or pull requests.

## Running the checks

```
uv sync --locked
make check
```

## Licence and review

By contributing you agree your work is licensed under Apache-2.0. The
maintainer reviews every pull request and squash-merges it.
