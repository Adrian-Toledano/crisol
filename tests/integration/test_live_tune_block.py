"""One short `crisol tune run` block against a real, throwaway llama-swap.

The test is `slow`: `make check` and CI skip it. Run it, with the GPU free
and only after the owner agrees, with
`uv run pytest -m slow tests/integration/test_live_tune_block.py`.

It starts its OWN llama-swap container on a free loopback port (never
8080) with a temp config folder and a read-only model mount, and removes
only that container by name. It never touches the user's running stack or
files: the models file, the settings, the experiment and the results all
live in `tmp_path`. It uses the 1.7B model only, an experiment of three
runs (two corners and one center of one factor) and skips when Docker, the
pinned image, `deploy/runtime/.env` or the model file is missing.

The test asserts structure only: the exit code, the number of recorded
runs, that no run failed on the reload check and that the scratch preset is
gone. It never reads or asserts on what the model said.

The file is ordered constants, functions, then tests.
"""

import csv
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.entrypoints.cli.main import app
from tests.integration.test_live_preset_routing import (
    MODEL_FILE,
    REPO_ROOT,
    Throwaway,
    docker,
    free_port,
    read_env,
    remove,
    require_prerequisites,
    wait_until_up,
)

pytestmark = pytest.mark.slow

MODEL_ID = "qwen3-1.7b-q8_0"
CONTAINER_PREFIX = "crisol-slow-tune"
CONFIG_FOLDER = "/app/cfg"
RUNS = 3
RELOAD_FAILURE = "did not pick up"
MODELS_TEXT = f"""\
shared:
  base: >
    /app/llama-server --host 127.0.0.1 --port ${{PORT}}
    --n-gpu-layers 99 --parallel 1 --jinja
  health_check_timeout: 240
  ttl: 60
models:
  - alias: {MODEL_ID}
    id: {MODEL_ID}
    file: {MODEL_FILE}
    roles: [chat]
    context_length: 4096
"""
EXPERIMENT_TEXT = f"""\
name: live-block
model: {MODEL_ID}
task: chat
seed: 7
factors:
  - name: ctx
    kind: numeric
    key: context_length
    low: 2048
    high: 4096
    scale: log
responses: [gen_tps, vram_used_mb]
objective:
  maximize: gen_tps
design: {{type: full, center_points: 1, replicates: 1, block: replicate}}
measurement:
  case: long
  max_tokens: 32
  requests: 1
  warmup_requests: 1
  sample_every_s: 0.25
  cooldown: {{gpu_temp_c: 90, timeout_s: 30}}
  abort_if_foreign_gpu_mb_over: 8000
  block_minutes: 20
guard:
  eval: ifeval
  test: sign
"""


def start_container(box: Throwaway, config_folder: Path) -> None:
    """
    Start the throwaway server on its own port, mounting a config folder.

    :param Throwaway box: The throwaway settings.
    :param Path config_folder: The host folder with `llama-swap.yaml`.
    :returns: Nothing.
    :rtype: None
    :raises pytest.skip.Exception: If the container does not start.
    """
    result = docker(
        "run",
        "-d",
        "--name",
        box.name,
        "--gpus",
        "all",
        "-p",
        f"127.0.0.1:{box.port}:8080",
        "-v",
        f"{box.models_dir}:/models:ro",
        "-v",
        f"{config_folder}:{CONFIG_FOLDER}:ro",
        box.image,
        "--config",
        f"{CONFIG_FOLDER}/llama-swap.yaml",
        "--listen",
        "0.0.0.0:8080",
    )
    if result.returncode != 0:
        pytest.skip(f"container did not start (GPU?): {result.stderr}")


def settings_environment(
    box: Throwaway, tmp_path: Path, config_folder: Path
) -> dict[str, str]:
    """
    Build the `CRISOL_*` settings that point tune at the throwaway.

    :param Throwaway box: The throwaway server.
    :param Path tmp_path: Holds the models file and the results.
    :param Path config_folder: The folder of the llama-swap config.
    :returns: The environment variables.
    :rtype: dict[str, str]
    """
    return {
        "CRISOL_PROVIDER": "openai_compat",
        "CRISOL_RUNTIME": "llamaswap",
        "CRISOL_HARDWARE": "nvidia-smi",
        "CRISOL_REGISTRY": "yaml",
        "CRISOL_BASE_URL": f"{box.base_url}/v1",
        "CRISOL_MODELS_FILE": str(tmp_path / "models.yaml"),
        "CRISOL_LLAMA_SWAP_CONFIG": str(config_folder / "llama-swap.yaml"),
        "CRISOL_MODELS_DIR": str(box.models_dir),
        "CRISOL_TUNE_DIR": str(tmp_path / "tune"),
        "CRISOL_BENCH_PROMPTS": str(
            REPO_ROOT / "config" / "bench" / "prompts.yaml"
        ),
    }


@pytest.fixture
def throwaway(tmp_path: Path) -> Iterator[tuple[Throwaway, Path]]:
    """
    A running throwaway llama-swap, removed afterwards by its name.

    :param Path tmp_path: A temp folder for the files.
    :returns: The server settings and the config folder; the container is
        up and answering.
    :rtype: Iterator[tuple[Throwaway, Path]]
    """
    image, models_dir = require_prerequisites(read_env())
    config_folder = tmp_path / "cfg"
    config_folder.mkdir()
    name = f"{CONTAINER_PREFIX}-{time.time_ns()}"
    box = Throwaway(
        name, image, config_folder / "llama-swap.yaml", models_dir, free_port()
    )
    assert box.port != 8080
    (tmp_path / "models.yaml").write_text(MODELS_TEXT, encoding="utf-8")
    try:
        yield box, config_folder
    finally:
        remove(name)


def test_one_short_block_runs_against_a_throwaway_server(
    throwaway: tuple[Throwaway, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Run a three-run block through the real reload check and the server.

    :param tuple[Throwaway, Path] throwaway: The setup, from the fixture.
    :param Path tmp_path: Holds the files.
    :param pytest.MonkeyPatch monkeypatch: Sets the `CRISOL_*` settings.
    :returns: Nothing. Passes when `model apply` and `tune run` exit 0,
        `runs.csv` holds three rows, no row failed on the reload check
        and the models file has no scratch preset left. The generated
        text is not read.
    :rtype: None
    """
    box, config_folder = throwaway
    for key, value in settings_environment(
        box, tmp_path, config_folder
    ).items():
        monkeypatch.setenv(key, value)
    runner = CliRunner()
    applied = runner.invoke(app, ["model", "apply", "--yes"])
    assert applied.exit_code == 0, applied.output
    start_container(box, config_folder)
    wait_until_up(box)
    experiment = tmp_path / "live-block.yaml"
    experiment.write_text(EXPERIMENT_TEXT, encoding="utf-8")
    run = runner.invoke(app, ["tune", "run", str(experiment), "--yes"])
    assert run.exit_code == 0, run.output
    runs_file = next((tmp_path / "tune").iterdir()) / "runs.csv"
    with runs_file.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == RUNS
    assert all(RELOAD_FAILURE not in row["error"] for row in rows)
    models = (tmp_path / "models.yaml").read_text(encoding="utf-8")
    assert "tune:" not in models
