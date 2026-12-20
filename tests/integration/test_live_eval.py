"""`crisol bench eval` against a real, throwaway llama-swap.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_live_eval.py`. It starts its
OWN llama-swap container on a free loopback port (never 8080) with a temp
config and a read-only model mount, writes the CSV under `tmp_path`, and
removes only that container by name. It never touches the user's running
stack or the user's CSVs. It skips when Docker, the pinned image, the GPU,
`deploy/runtime/.env` or the model file is missing.

The test asserts structure only (header, row counts, results recorded, one
line per detail). It never reads or asserts on what the model said.

The file is ordered constants, functions, then tests.
"""

import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.evals.results_csv import COLUMNS, read_eval_results
from crisol.domain.evals import EVAL_SUITES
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
ITEMS_PER_SUITE = 2
EVAL_CONTAINER_PREFIX = f"{CONTAINER_PREFIX}-eval"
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


def eval_environment(box: Throwaway, csv_path: Path) -> dict[str, str]:
    """
    Build the `CRISOL_*` settings that point eval at the throwaway.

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
        "CRISOL_EVAL_CSV": str(csv_path),
        "CRISOL_BENCH_CSV": str(csv_path.with_name("bench.csv")),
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
    name = f"{EVAL_CONTAINER_PREFIX}-{time.time_ns()}"
    box = Throwaway(name, image, config, models_dir, free_port())
    assert box.port != 8080
    try:
        start(box)
        wait_until_up(box)
        yield box
    finally:
        remove(name)


def test_eval_records_every_item_of_each_suite(
    throwaway: Throwaway,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A short real eval writes one well-formed row per item and suite.

    :param Throwaway throwaway: The running throwaway server.
    :param Path tmp_path: Holds the CSV.
    :param pytest.MonkeyPatch monkeypatch: Sets the `CRISOL_*` settings.
    :returns: Nothing. Passes when the run exits 0, the CSV header is the
        current column tuple, each suite has `ITEMS_PER_SUITE` rows for
        the model, every row has a known build, a token count and a
        one-line detail, and the bench CSV was not created. The generated
        text is not read.
    :rtype: None
    """
    csv_path = tmp_path / "eval.csv"
    for key, value in eval_environment(throwaway, csv_path).items():
        monkeypatch.setenv(key, value)
    run = CliRunner().invoke(
        app, ["bench", "eval", "--limit", str(ITEMS_PER_SUITE), "--no-think"]
    )
    assert run.exit_code == 0, run.output
    header = csv_path.read_text().splitlines()[0]
    assert tuple(header.split(",")) == COLUMNS
    results = read_eval_results(csv_path)
    counts = Counter(result.suite for result in results)
    assert counts == dict.fromkeys(EVAL_SUITES, ITEMS_PER_SUITE)
    for result in results:
        assert result.model == MODEL_ID
        assert result.think is False
        assert result.server_build
        assert result.completion_tokens is not None
        assert result.detail
        assert "\n" not in result.detail
    assert not csv_path.with_name("bench.csv").exists()
