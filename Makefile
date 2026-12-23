.PHONY: live-ttl test-changes check lint format typecheck imports test mutate mutate-progress mutate-status mutate-watch mutate-times review-hints setup docker-setup perf-tooling design-metrics secrets secrets-gitleaks secrets-detect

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

# Fail a branch that removes or skips tests without a `Test-change:` commit
# trailer (scripts/check_test_changes.py, standard library only). CI runs it
# on pull requests; locally ARGS="--base <ref>" (default origin/main). It
# compares commits, so commit first. Not part of check.
test-changes:
	python3 scripts/check_test_changes.py $(ARGS)

# Opt-in live check of the ttl (about a minute, ttl 5 s). It starts its own
# throwaway llama-swap container. MODEL is the path to a .gguf file; BACKEND
# is cuda (default) or cpu. Not part of check or CI.
live-ttl:
	@if [ -z "$(MODEL)" ]; then \
		echo "make live-ttl: set MODEL=<path to a .gguf> [BACKEND=cpu]"; \
		exit 2; \
	fi
	CRISOL_LIVE_TTL_MODEL="$(MODEL)" \
	CRISOL_LIVE_TTL_BACKEND="$(or $(BACKEND),cuda)" \
	uv run pytest -m slow -k live_ttl

# First-pass mutation test of chosen files (not part of check or CI).
# FILES="src/a.py src/b.py" (space or comma separated). mutmut runs from a
# throwaway uv environment: it is not a project dependency and .venv,
# pyproject dependencies and uv.lock are untouched. Results go to mutants/.
MUTMUT = uv run --isolated --frozen --with mutmut --with pytest-xdist mutmut
# `run` goes through scripts/mutate_run.py, which limits mutant generation to
# FILES (the other 200 or so files of src/ are not mutated, so about 20 s less).
MUTMUT_RUN = uv run --isolated --frozen --with mutmut --with pytest-xdist python scripts/mutate_run.py $(subst $(comma), ,$(FILES)) -- run
MUTANT_GLOBS = $(addsuffix .*,$(subst /,.,$(patsubst src/%.py,%,$(subst $(comma), ,$(FILES)))))
comma := ,

mutate:
	@if [ -z "$(strip $(FILES))" ]; then \
		echo "make mutate: set FILES, e.g. make mutate FILES=src/crisol/application/runtime_control.py"; \
		exit 2; \
	fi
	@$(MUTMUT_RUN) $(MUTANT_GLOBS); status=$$?; \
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

# Read the mutants/ folder of a `make mutate` run, in progress or finished
# (scripts/mutate_status.py): mutants done of total, the counts, the module
# and the time left. It only reads, so it never changes what the run
# measures. Set FILES (the same as `make mutate`) for the exact total.
# `mutate-watch` prints again every 10 seconds until the run ends (Ctrl-C
# stops it). Run them from a second terminal. Not part of check.
mutate-status:
	python3 scripts/mutate_status.py $(subst $(comma), ,$(FILES))

mutate-watch:
	@test -n "$(FILES)" || { echo "error: mutate-watch needs FILES=<same files as make mutate>"; exit 2; }
	python3 scripts/mutate_status.py --watch $(subst $(comma), ,$(FILES))

# Where the time of a `make mutate` run went (scripts/mutate_times.py): per
# module the mutants, seconds, mean and slowest mutant; for the run the stats
# phase, the tests per mutated function, the time by result and the five
# slowest mutants. It only reads `mutants/`. Optional FILES as for `make
# mutate`; add ARGS="--csv path" to append a row per module to a CSV file.
# Not part of check.
mutate-times:
	python3 scripts/mutate_times.py $(subst $(comma), ,$(FILES)) $(ARGS)

# Phase 9 review hints (plan Phase 9, piece F). Prints hints for a reader; a
# hint is never a finding. Runs vulture and coverage from throwaway uv
# environments (not project dependencies). Writes nothing under src/: the
# coverage data goes to a temporary directory. A tool that cannot run (for
# example no network to fetch it) prints a note and the target still exits 0.
review-hints:
	@echo "== vulture (unused code, 80 percent confidence) =="
	@uv run --isolated --frozen --with vulture vulture src --min-confidence 80 \
		|| echo "vulture exited non-zero: hints above, or it could not run (needs network)"
	@echo; echo "== coverage (fast suite, lines not covered) =="
	@hints=$$(mktemp -d 2>/dev/null || echo /tmp); \
		COVERAGE_FILE=$$hints/coverage uv run --isolated --frozen --with coverage \
		coverage run --source=src -m pytest -qq \
		&& COVERAGE_FILE=$$hints/coverage uv run --isolated --frozen --with coverage \
		coverage report --skip-covered --show-missing \
		|| echo "coverage did not run (needs network, or a test failed); skipped"
	@echo; echo "== repeated lines (10+ copies, 30+ characters) =="
	@git grep -h -I -E '.{30,}' -- 'src/*.py' | sed 's/^[[:space:]]*//' \
		| sort | uniq -c | sort -rn | awk '$$1 >= 10' | head -n 20 || true
	@echo; echo "== churn (commits per file, top 20) =="
	@git log --name-only --pretty=format: -- src | grep . | sort | uniq -c \
		| sort -rn | head -n 20 || true
	@exit 0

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

# Secret scan, same scanners and pins as .github/workflows/security.yml
# (docs/security.md). gitleaks runs from its official image, pinned by
# digest, with no network and a read-only mount: over the full history
# (the git directory), then over the working tree. detect-secrets runs over
# the tracked files against .secrets.baseline. Needs docker and uvx.
GITLEAKS = ghcr.io/gitleaks/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f
GITLEAKS_RUN = docker run --rm --network none \
	-e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory \
	-e GIT_CONFIG_VALUE_0=/repo \
	-v "$$PWD/.gitleaks.toml:/gitleaks.toml:ro"
GIT_DIR_ABS = $$(git rev-parse --path-format=absolute --git-common-dir)
DETECT_SECRETS = uvx --from detect-secrets==1.5.0 detect-secrets-hook

secrets: secrets-gitleaks secrets-detect

secrets-gitleaks:
	$(GITLEAKS_RUN) -v "$(GIT_DIR_ABS):/repo:ro" $(GITLEAKS) \
		git /repo -c /gitleaks.toml --redact --exit-code 1
	$(GITLEAKS_RUN) -v "$$PWD:/repo:ro" $(GITLEAKS) \
		dir /repo -c /gitleaks.toml --redact --exit-code 1

secrets-detect:
	git ls-files -z | grep -zv '^uv\.lock$$' | \
		xargs -0 $(DETECT_SECRETS) --baseline .secrets.baseline
