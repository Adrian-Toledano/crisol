.PHONY: check lint format typecheck imports test mutate mutate-progress setup docker-setup perf-tooling design-metrics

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

# First-pass mutation test of chosen files (not part of check or CI).
# FILES="src/a.py src/b.py" (space or comma separated). mutmut runs from a
# throwaway uv environment: it is not a project dependency and .venv,
# pyproject dependencies and uv.lock are untouched. Results go to mutants/.
MUTMUT = uv run --isolated --frozen --with mutmut mutmut
MUTANT_GLOBS = $(addsuffix .*,$(subst /,.,$(patsubst src/%.py,%,$(subst $(comma), ,$(FILES)))))
comma := ,

mutate:
	@if [ -z "$(strip $(FILES))" ]; then \
		echo "make mutate: set FILES, e.g. make mutate FILES=src/crisol/application/runtime_control.py"; \
		exit 2; \
	fi
	@$(MUTMUT) run $(MUTANT_GLOBS); status=$$?; \
	echo; echo "List the survivors with: $(MUTMUT) results"; \
	echo "Show one mutant with: $(MUTMUT) show <name>"; \
	exit $$status

# `make mutate` module by module, with a progress line and the time left
# (scripts/mutate_progress.py). Same FILES as `make mutate`; the timing log
# goes to ~/.local/share/crisol/perf/mutate_progress.csv. Not part of check.
mutate-progress:
	@if [ -z "$(strip $(FILES))" ]; then \
		echo "make mutate-progress: set FILES, e.g. make mutate-progress FILES=src/crisol/application/runtime_control.py"; \
		exit 2; \
	fi
	python3 scripts/mutate_progress.py $(subst $(comma), ,$(FILES))

# Time the developer's tools into perf.csv (plan Phase 10, piece W). It says
# its length and asks first. ARGS="check" (3 niced runs, 10 min cap each),
# "mutate" (one module, 10 min cap), "tests" (slowest tests and suite totals,
# 10 min cap), "ci" (read only) or "all"; add --yes to skip the question.
# The file is $$CRISOL_PERF_DIR/perf.csv (default ~/.local/share/crisol/perf).
# Not part of check or CI.
perf-tooling:
	python3 scripts/perf_tooling.py $(ARGS)

# Design metrics (plan Phase 9, piece M): size, churn, coupling and files per
# change into design.csv, tagged with the git sha. ARGS="measure" (add
# --mutants FILE or --coverage-json FILE) or ARGS="compare <sha_a> <sha_b>".
# Takes seconds, never asks. The file is $$CRISOL_PERF_DIR/design.csv
# (default ~/.local/share/crisol/perf). Not part of check or CI.
design-metrics:
	python3 scripts/design_metrics.py $(ARGS)

# Python dependencies only (no sudo).
setup:
	uv sync

# System setup (sudo, via the script): Docker and the NVIDIA toolkit.
# Dry run by default; ARGS=--yes installs, ARGS="--upgrade --yes" updates.
docker-setup:
	deploy/runtime/install-prereqs.sh $(or $(ARGS),--dry-run)
