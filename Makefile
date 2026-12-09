.PHONY: check lint format typecheck test

# Single quality gate shared by local runs and CI (plan §11).
# lint-imports joins this target in the commit that adds the import-linter contracts.
check: lint typecheck test

lint:
	uv run ruff check
	uv run ruff format --check

format:
	uv run ruff format
	uv run ruff check --fix

typecheck:
	uv run mypy

test:
	uv run pytest
