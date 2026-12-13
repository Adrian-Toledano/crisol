.PHONY: check lint format typecheck imports test setup docker-setup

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

# Python dependencies only (no sudo).
setup:
	uv sync

# System setup (sudo, via the script): Docker and the NVIDIA toolkit.
# Dry run by default; ARGS=--yes installs, ARGS="--upgrade --yes" updates.
docker-setup:
	deploy/runtime/install-prereqs.sh $(or $(ARGS),--dry-run)
