.PHONY: check lint format typecheck imports test

# Single quality gate shared by local runs and CI (plan §11).
check: lint typecheck imports test

lint:
	uv run ruff check
	uv run ruff format --check

format:
	uv run ruff format
	uv run ruff check --fix

imports:
	uv run lint-imports

typecheck:
	uv run mypy

test:
	uv run pytest
