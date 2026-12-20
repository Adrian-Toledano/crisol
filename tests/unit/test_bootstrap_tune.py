"""Tests for the composition of the tune tools in `bootstrap.py`.

Nothing here touches the network or the GPU: respx plays llama-swap, the
sensor is the fake and the files are copies in `tmp_path`.

The file is ordered constants, functions, then tests.
"""

import shutil
from pathlib import Path

import httpx
import pytest
import respx

from crisol import bootstrap
from crisol.application.tuning.tools import TuneError, TuneTools
from crisol.config.settings import Settings
from crisol.domain.model_ids import ModelId
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import RunRecord
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from crisol.infrastructure.sensors.nvidia_smi_sensor import NvidiaSmiSensor

REPO = Path(__file__).parents[2]
EXPERIMENT = REPO / "config" / "tune" / "ctx-kv-batch.yaml"
SCRATCH = ModelId("qwen3-1.7b-q8_0", "tune")
ROOT = "http://stub.test:8080"
CMD = "/app/llama-server\n--cache-type-k q8_0\n--ctx-size 4096\n"


def tune_settings(tmp_path: Path, **changes: object) -> Settings:
    """
    Build settings whose files live in `tmp_path`.

    :param Path tmp_path: The scratch folder.
    :param object changes: Settings to replace.
    :returns: The settings: a copy of the models file, the repo's bench
        prompts and a results folder under `tmp_path`.
    :rtype: Settings
    """
    models = tmp_path / "models.yaml"
    shutil.copy(REPO / "config" / "models.yaml", models)
    values: dict[str, object] = {
        "registry": "yaml",
        "models_file": models,
        "bench_prompts": REPO / "config" / "bench" / "prompts.yaml",
        "tune_dir": tmp_path / "tune",
        "llama_swap_config": tmp_path / "llama-swap.yaml",
    }
    return Settings(**(values | changes))  # type: ignore[arg-type]


def build(tmp_path: Path, **changes: object) -> TuneTools:
    """
    Build the tune tools from settings in `tmp_path`.

    :param Path tmp_path: The scratch folder.
    :param object changes: Settings to replace.
    :returns: The tools.
    :rtype: TuneTools
    """
    return bootstrap.build_tune_tools(tune_settings(tmp_path, **changes))


def running_entry() -> dict[str, str]:
    """
    Build the `/running` entry of the ready scratch model.

    :returns: The JSON entry.
    :rtype: dict[str, str]
    """
    return {"model": str(SCRATCH), "state": "ready", "cmd": CMD}


def print_nothing(record: RunRecord) -> None:
    """
    Ignore a progress record.

    :param RunRecord record: The record.
    :returns: Nothing.
    :rtype: None
    """
    del record


def test_the_gpu_sensor_follows_the_hardware_setting() -> None:
    """
    Read the real GPU only when the settings say nvidia-smi.

    :returns: None. A pass means nvidia-smi gives the real sensor and the
        default gives a sensor that sees no GPU.
    :rtype: None
    """
    real = bootstrap.build_gpu_sensor(Settings(hardware="nvidia-smi"))
    assert isinstance(real, NvidiaSmiSensor)
    fake = bootstrap.build_gpu_sensor(Settings())
    assert isinstance(fake, FakeGpuSensor)
    assert fake.read() is None


def test_the_tools_plan_an_experiment_into_the_tune_dir(
    tmp_path: Path,
) -> None:
    """
    Plan the example experiment with the results under `tune_dir`.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the plan names the model and a results
        folder inside `tmp_path`, and nothing is written.
    :rtype: None
    """
    report = build(tmp_path).plan(EXPERIMENT)
    assert report.model == "qwen3-1.7b-q8_0"
    assert report.results_dir.parent == tmp_path / "tune"
    assert not (tmp_path / "tune").exists()


def test_a_run_without_a_gpu_sensor_says_so(tmp_path: Path) -> None:
    """
    Refuse to run when no GPU answers, before touching any file.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means a TuneError names the sensor and
        `models.yaml` is unchanged.
    :rtype: None
    """
    settings = tune_settings(tmp_path)
    before = settings.models_file.read_text(encoding="utf-8")
    tools = bootstrap.build_tune_tools(settings)
    with pytest.raises(TuneError, match="nvidia-smi"):
        tools.run_noise(EXPERIMENT, print_nothing)
    assert settings.models_file.read_text(encoding="utf-8") == before


def test_the_fake_runtime_always_says_the_setting_is_in_force(
    tmp_path: Path,
) -> None:
    """
    Skip the server question when there is no server.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the check is true without a request.
    :rtype: None
    """
    check = bootstrap.build_reload_check(tune_settings(tmp_path))
    assert check(SCRATCH, RunSetting(("--x 1",), 5)) is True


@respx.mock
def test_the_real_check_asks_the_server_what_it_runs(tmp_path: Path) -> None:
    """
    Compare the setting with what `/props` and `/running` report.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the same setting is in force when the
        server runs it and not when it still runs the old context.
    :rtype: None
    """
    settings = tune_settings(
        tmp_path, runtime="llamaswap", base_url=f"{ROOT}/v1"
    )
    props = respx.get(f"{ROOT}/upstream/{SCRATCH}/props")
    respx.get(f"{ROOT}/running").respond(
        json={
            "running": [{"model": str(SCRATCH), "state": "ready", "cmd": CMD}]
        }
    )
    setting = RunSetting(("--cache-type-k q8_0",), 4096)
    check = bootstrap.build_reload_check(settings)
    props.respond(json={"default_generation_settings": {"n_ctx": 4096}})
    assert check(SCRATCH, setting) is True
    props.respond(json={"default_generation_settings": {"n_ctx": 2048}})
    assert check(SCRATCH, setting) is False
    props.mock(side_effect=httpx.ConnectError("down"))
    assert check(SCRATCH, setting) is False


def test_the_check_expects_the_model_context_for_a_setting_without_one(
    tmp_path: Path,
) -> None:
    """
    Compare with the registered context when the setting leaves it out.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the models file's context is expected.
    :rtype: None
    """
    settings = tune_settings(tmp_path)
    expected = bootstrap.build_expected_context(settings)
    assert expected(SCRATCH, RunSetting(("--x 1",), 777)) == 777
    assert expected(SCRATCH, RunSetting(())) == 16384
