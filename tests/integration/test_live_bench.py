"""`crisol bench` against a real, throwaway llama-swap.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_live_bench.py`. It starts its
OWN llama-swap container on a free loopback port (never 8080) with a temp
config and a read-only model mount, writes the CSV under `tmp_path`, and
removes only that container by name. It never touches the user's running
stack or the user's bench CSV. It skips when Docker, the pinned image, the
GPU, `deploy/runtime/.env` or the model file is missing.

The file is ordered constants, classes, functions, then tests.
"""

import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.bench.results_csv import COLUMNS, read_results
from crisol.entrypoints.cli.main import app
from tests.integration.test_live_preset_routing import (
    CONTAINER_PREFIX,
    MODEL_FILE,
    REPO_ROOT,
    Throwaway,
    free_port,
    read_env,
    remove,
    require_prerequisites,
    start,
    wait_until_up,
)

pytestmark = pytest.mark.slow

MODEL_ID = "qwen3-1.7b-q8_0"
REPEATS = 2
LONG_CASE = "long"
# With two repeats the spread is (max - min) / median, so below 100 percent
# means the slower repeat is within a factor of 3 of the faster one. A cached
# repeat is about 100 times faster, far above this.
MAX_PROMPT_SPREAD_PCT = 100.0
WIDE_TERMINAL = "120"
BENCH_CONTAINER_PREFIX = f"{CONTAINER_PREFIX}-bench"
CONFIG_TEXT = f"""\
healthCheckTimeout: 240
models:
  "{MODEL_ID}":
    cmd: |
      /app/llama-server --host 127.0.0.1 --port ${{PORT}}
      --n-gpu-layers 99 --parallel 1 --jinja
      --model /models/{MODEL_FILE}
      --ctx-size 8192
    ttl: 60
"""


def bench_environment(box: Throwaway, csv_path: Path) -> dict[str, str]:
    """
    Build the `CRISOL_*` settings that point bench at the throwaway.

    :param Throwaway box: The throwaway server.
    :param Path csv_path: The CSV the run writes, under `tmp_path`.
    :returns: The environment variables.
    :rtype: dict[str, str]
    """
    return {
        "CRISOL_PROVIDER": "openai_compat",
        "CRISOL_RUNTIME": "llamaswap",
        "CRISOL_HARDWARE": "nvidia-smi",
        "CRISOL_BASE_URL": f"{box.base_url}/v1",
        "CRISOL_DEFAULT_MODEL": MODEL_ID,
        "CRISOL_BENCH_CSV": str(csv_path),
        "CRISOL_BENCH_PROMPTS": str(
            REPO_ROOT / "config" / "bench" / "prompts.yaml"
        ),
    }


@pytest.fixture
def throwaway(tmp_path: Path) -> Iterator[Throwaway]:
    """
    A running throwaway llama-swap, removed afterwards by its name.

    :param Path tmp_path: A temp folder for the config.
    :returns: The server settings; the container is up and answering.
    :rtype: Iterator[Throwaway]
    """
    image, models_dir = require_prerequisites(read_env())
    config = tmp_path / "llama-swap.yaml"
    config.write_text(CONFIG_TEXT)
    name = f"{BENCH_CONTAINER_PREFIX}-{time.time_ns()}"
    box = Throwaway(name, image, config, models_dir, free_port())
    assert box.port != 8080
    try:
        start(box)
        wait_until_up(box)
        yield box
    finally:
        remove(name)


def test_bench_writes_a_current_schema_row_and_reports_it(
    throwaway: Throwaway,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A short real bench writes rows with the full schema and the report
    shows them.

    :param Throwaway throwaway: The running throwaway server.
    :param Path tmp_path: Holds the CSV.
    :param pytest.MonkeyPatch monkeypatch: Sets the `CRISOL_*` settings.
    :returns: Nothing. Passes when the run exits 0, the CSV header is the
        current column tuple, every row has a positive generation speed, a
        non-empty server build and the repeats given, and
        `bench report --csv` exits 0 and names the model. The generated
        text is not read.
    :rtype: None
    """
    csv_path = tmp_path / "bench.csv"
    for key, value in bench_environment(throwaway, csv_path).items():
        monkeypatch.setenv(key, value)
    runner = CliRunner()
    run = runner.invoke(app, ["bench", "--repeat", str(REPEATS)])
    assert run.exit_code == 0, run.output
    header = csv_path.read_text().splitlines()[0]
    assert tuple(header.split(",")) == COLUMNS
    results = read_results(csv_path)
    assert results
    for result in results:
        assert result.model == MODEL_ID
        assert (result.timings.gen_tps or 0) > 0
        assert result.server_build
        assert result.repeats == REPEATS
    report = runner.invoke(
        app,
        ["bench", "report", "--csv", str(csv_path)],
        env={"COLUMNS": WIDE_TERMINAL},
    )
    assert report.exit_code == 0, report.output
    assert MODEL_ID in report.output


def test_repeats_keep_measuring_prompt_eval(
    throwaway: Throwaway,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With the prompt cache off, repeats of the long case do not report a
    cached (near-zero) prompt eval.

    :param Throwaway throwaway: The running throwaway server.
    :param Path tmp_path: Holds the CSV.
    :param pytest.MonkeyPatch monkeypatch: Sets the `CRISOL_*` settings.
    :returns: Nothing. Passes when the long case has a stored prompt speed
        and the spread of its prompt speed over the repeats is under
        `MAX_PROMPT_SPREAD_PCT`. The generated text is not read.
    :rtype: None
    """
    csv_path = tmp_path / "bench.csv"
    for key, value in bench_environment(throwaway, csv_path).items():
        monkeypatch.setenv(key, value)
    run = CliRunner().invoke(app, ["bench", "--repeat", str(REPEATS)])
    assert run.exit_code == 0, run.output
    long_rows = [r for r in read_results(csv_path) if r.case == LONG_CASE]
    assert long_rows
    for row in long_rows:
        assert (row.timings.prompt_tps or 0) > 0
        assert row.prompt_spread_pct is not None
        assert row.prompt_spread_pct < MAX_PROMPT_SPREAD_PCT
