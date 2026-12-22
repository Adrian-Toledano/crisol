"""Tests for the composition of the tune tools in `bootstrap.py`.

Nothing here touches the network or the GPU: respx plays llama-swap, the
sensor is the fake and the files are copies in `tmp_path`.

The file is ordered constants, functions, then tests.
"""

import shutil
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from crisol import bootstrap
from crisol.application.model_apply import ApplyTools
from crisol.application.tuning.run_one import RunDeps
from crisol.application.tuning.scratch_preset import (
    apply_setting,
    clean_scratch,
)
from crisol.application.tuning.tools import TuneError, TuneTools
from crisol.config.bench_cases import load_bench_cases
from crisol.config.experiment_file import load_experiment
from crisol.config.settings import Settings
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelSpec
from crisol.domain.tuning import (
    Experiment,
    Factor,
    FactorKind,
    Goal,
    Objective,
    RunSetting,
)
from crisol.domain.tuning_runs import GpuReading, RunRecord
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from crisol.infrastructure.sensors.nvidia_smi_sensor import NvidiaSmiSensor
from tests.unit.bootstrap_support import patch_bootstrap

REPO = Path(__file__).parents[2]
EXPERIMENT = REPO / "config" / "tune" / "ctx-kv-batch.yaml"
SCRATCH = ModelId("qwen3-1.7b-q8_0", "tune")
ROOT = "http://stub.test:8080"
CMD = "/app/llama-server\n--cache-type-k q8_0\n--ctx-size 4096\n"
LOW_READING = GpuReading(100.0, 40.0, 1800, 7000, 90, 40, (), 100, 8192)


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


class ApplySpy:
    """
    Stands in for `run_apply` and notes what the models file held.

    :ivar Path models: The models file to read at each call.
    :ivar list[str] seen: The models file text at each call.
    :ivar list[tuple[bool, bool]] answers: What each call was given: the
        answer to a question, and the `assume_yes` flag.
    :ivar list[object] tools: The tools each call was given.
    """

    def __init__(self, models: Path) -> None:
        """
        Build the spy.

        :param Path models: The models file to read at each call.
        :returns: Nothing.
        :rtype: None
        """
        self.models = models
        self.seen: list[str] = []
        self.answers: list[tuple[bool, bool]] = []
        self.tools: list[object] = []

    def __call__(
        self, tools: object, confirm: Callable[[str], bool], assume_yes: bool
    ) -> None:
        """
        Note the call.

        :param object tools: Ignored.
        :param Callable[[str], bool] confirm: The question callback.
        :param bool assume_yes: The `--yes` flag.
        :returns: Nothing.
        :rtype: None
        """
        self.tools.append(tools)
        self.seen.append(self.models.read_text(encoding="utf-8"))
        self.answers.append((confirm("really?"), assume_yes))


def llamaswap_settings(tmp_path: Path) -> Settings:
    """
    Build settings for the llama-swap runtime over `tmp_path`.

    :param Path tmp_path: The scratch folder.
    :returns: The settings.
    :rtype: Settings
    """
    return tune_settings(tmp_path, runtime="llamaswap", base_url=f"{ROOT}/v1")


def test_every_models_write_is_followed_by_an_apply_with_llamaswap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Sync llama-swap after the scratch preset is written and removed.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the apply ran once after the write, with
        the scratch preset already in the file, and once after the
        removal, with it gone; each time it was told to assume yes.
    :rtype: None
    """
    settings = llamaswap_settings(tmp_path)
    spy = ApplySpy(settings.models_file)
    patch_bootstrap(monkeypatch, "run_apply", spy)
    tools = bootstrap.build_scratch_tools(settings)
    apply_setting(tools, "qwen3-1.7b-q8_0", RunSetting(("--x 1",), 2048))
    assert len(spy.seen) == 1
    assert "tune" in spy.seen[0]
    assert clean_scratch(tools, "qwen3-1.7b-q8_0") is True
    assert len(spy.seen) == 2
    assert "tune" not in spy.seen[1]
    assert spy.answers == [(True, True), (True, True)]
    assert all(isinstance(t, ApplyTools) for t in spy.tools)


def test_the_fake_runtime_writes_models_without_an_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Leave llama-swap alone when there is no llama-swap.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the models file got the preset and no
        apply ran.
    :rtype: None
    """
    settings = tune_settings(tmp_path)
    spy = ApplySpy(settings.models_file)
    patch_bootstrap(monkeypatch, "run_apply", spy)
    tools = bootstrap.build_scratch_tools(settings)
    apply_setting(tools, "qwen3-1.7b-q8_0", RunSetting(("--x 1",), 2048))
    assert "tune" in settings.models_file.read_text(encoding="utf-8")
    assert spy.seen == []


def test_the_named_preset_write_does_not_sync_llamaswap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Write the preset of `tune apply` to `models.yaml` only.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means writing through the named edit tools ran
        no apply, even with llama-swap.
    :rtype: None
    """
    settings = llamaswap_settings(tmp_path)
    spy = ApplySpy(settings.models_file)
    patch_bootstrap(monkeypatch, "run_apply", spy)
    edit = bootstrap.build_tune_parts(settings).named_edit
    edit.write_models(edit.read_text())
    assert spy.seen == []


def test_the_parts_read_guard_items_from_the_bench_folder(
    tmp_path: Path,
) -> None:
    """
    Load the guard items from the folder of the bench prompts.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means three items of the asked suite.
    :rtype: None
    """
    parts = bootstrap.build_tune_parts(tune_settings(tmp_path))
    items = parts.guard_items("ifeval", 3)
    assert len(items) == 3
    assert {item.suite for item in items} == {"ifeval"}


def test_the_parts_clock_is_the_current_utc_time(tmp_path: Path) -> None:
    """
    Stamp `applied.csv` with the wall clock in UTC.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means an aware UTC time within a minute of now.
    :rtype: None
    """
    parts = bootstrap.build_tune_parts(tune_settings(tmp_path))
    stamp = parts.now()
    assert stamp.utcoffset() == timedelta(0)
    assert abs(datetime.now(UTC) - stamp) < timedelta(minutes=1)


def fake_gpu(_settings: object) -> FakeGpuSensor:
    """
    Give a sensor that answers.

    :param object _settings: Ignored.
    :returns: A fake sensor with one reading.
    :rtype: FakeGpuSensor
    """
    return FakeGpuSensor([LOW_READING])


def make_deps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> RunDeps:
    """
    Build the run dependencies of the example experiment.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: The dependencies, over a sensor that answers.
    :rtype: RunDeps
    """
    patch_bootstrap(monkeypatch, "build_gpu_sensor", fake_gpu)
    settings = tune_settings(tmp_path)
    make = bootstrap.build_run_deps(settings)
    return make(load_experiment(EXPERIMENT), tmp_path / "runs.csv")


def test_the_run_dependencies_carry_the_model_and_the_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Build a run's dependencies with a sensor that answers.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the context is the model's own, the
        prompt is the case's text, the runs file is the one given and the
        time sources are the real ones.
    :rtype: None
    """
    deps = make_deps(tmp_path, monkeypatch)
    cases = load_bench_cases(tune_settings(tmp_path).bench_prompts)
    wanted = deps.experiment.measurement.case
    prompt = next(case.prompt for case in cases if case.name == wanted)
    assert deps.default_context == 16384
    assert deps.prompt == prompt
    assert deps.runs_path == tmp_path / "runs.csv"
    assert deps.clock is time.monotonic
    assert deps.sleep is time.sleep
    assert deps.now().utcoffset() == timedelta(0)
    assert abs(datetime.now(UTC) - deps.now()) < timedelta(minutes=1)


def test_the_header_of_the_model_file_reaches_the_dependencies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Hand over the GGUF header that was read for the model.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the header read is the one the
        dependencies carry.
    :rtype: None
    """
    header = GgufHeader("qwen3", 2, 4, (2, 2), 64, 64, 4096, 1000)
    patch_bootstrap(monkeypatch, "read_header", lambda *_a: header)
    assert make_deps(tmp_path, monkeypatch).header is header


def test_a_model_without_a_context_gets_the_fallback_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Fall back to 4096 tokens when the model registers no context.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the default context is the fallback.
    :rtype: None
    """
    real = bootstrap.find_model

    def without_context(settings: Settings, model_id: str) -> ModelSpec:
        return replace(real(settings, model_id), context_length=None)

    patch_bootstrap(monkeypatch, "find_model", without_context)
    deps = make_deps(tmp_path, monkeypatch)
    assert deps.default_context == bootstrap.FALLBACK_CONTEXT


def test_an_unknown_base_model_expects_no_context(tmp_path: Path) -> None:
    """
    Skip the context comparison for a model the file does not list.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means no expected context.
    :rtype: None
    """
    expected = bootstrap.build_expected_context(tune_settings(tmp_path))
    assert expected(ModelId("no-such-model"), RunSetting(())) is None


def test_the_no_gpu_message_is_exact(tmp_path: Path) -> None:
    """
    Say how to get a GPU sensor when none answers.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the message is word for word.
    :rtype: None
    """
    make = bootstrap.build_run_deps(tune_settings(tmp_path))
    with pytest.raises(TuneError) as caught:
        make(load_experiment(EXPERIMENT), tmp_path / "runs.csv")
    assert str(caught.value) == (
        "no GPU sensor answered: set `hardware: nvidia-smi` in the "
        "settings and check that `nvidia-smi` works"
    )


@respx.mock
def test_the_check_expects_the_model_context_and_the_command(
    tmp_path: Path,
) -> None:
    """
    Compare the real server with the registered context when the setting
    has none, and with the flags on the command line.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the models file's 16384 is expected, and
        a command without the setting's flag is not in force.
    :rtype: None
    """
    settings = llamaswap_settings(tmp_path)
    props = respx.get(f"{ROOT}/upstream/{SCRATCH}/props")
    running = respx.get(f"{ROOT}/running")
    plain = RunSetting(())
    flagged = RunSetting(("--cache-type-k q8_0",), None)
    check = bootstrap.build_reload_check(settings)
    running.respond(json={"running": [running_entry()]})
    props.respond(json={"n_ctx": 16384})
    assert check(SCRATCH, plain) is True
    props.respond(json={"n_ctx": 4096})
    assert check(SCRATCH, plain) is False
    props.respond(json={"n_ctx": 16384})
    stale = {"model": str(SCRATCH), "state": "ready", "cmd": "/app/x\n"}
    running.respond(json={"running": [stale]})
    assert check(SCRATCH, flagged) is False


def test_a_model_that_is_not_registered_is_named(tmp_path: Path) -> None:
    """
    Name the model that the models file does not list.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the message is word for word.
    :rtype: None
    """
    with pytest.raises(TuneError) as caught:
        bootstrap.find_model(tune_settings(tmp_path), "no-such-model")
    assert str(caught.value) == "model 'no-such-model' is not registered"


def test_an_unreadable_models_file_is_explained(tmp_path: Path) -> None:
    """
    Say that the models file could not be read, with the cause.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the message starts with the plain words.
    :rtype: None
    """
    settings = tune_settings(tmp_path)
    settings.models_file.write_text("models: [", encoding="utf-8")
    with pytest.raises(TuneError) as caught:
        bootstrap.find_model(settings, "qwen3-1.7b-q8_0")
    assert str(caught.value).startswith("cannot read the models file: ")
    assert len(str(caught.value)) > len("cannot read the models file: ")


def test_a_model_without_a_file_has_no_header(tmp_path: Path) -> None:
    """
    Skip the GGUF header of a model that names no file.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means None, and None also for a file that is
        not a GGUF.
    :rtype: None
    """
    settings = tune_settings(tmp_path, models_dir=tmp_path)
    spec = bootstrap.find_model(settings, "qwen3-1.7b-q8_0")
    assert bootstrap.read_header(settings, replace(spec, file=None)) is None
    (tmp_path / "junk.gguf").write_bytes(b"not a gguf")
    junk = replace(spec, file="junk.gguf")
    assert bootstrap.read_header(settings, junk) is None


def test_a_bad_bench_file_and_a_missing_case_are_explained(
    tmp_path: Path,
) -> None:
    """
    Say which bench file is bad, or which case it lacks.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the case message is word for word and
        the file error is not empty.
    :rtype: None
    """
    settings = tune_settings(tmp_path)
    with pytest.raises(TuneError) as missing:
        bootstrap.read_prompt(settings, "no-such-case")
    assert str(missing.value) == (
        f"bench case 'no-such-case' not found in {settings.bench_prompts}"
    )
    broken = tmp_path / "prompts.yaml"
    broken.write_text("cases: [", encoding="utf-8")
    bad = tune_settings(tmp_path, bench_prompts=broken)
    with pytest.raises(TuneError) as caught:
        bootstrap.read_prompt(bad, "long")
    assert "prompts.yaml" in str(caught.value)


def test_the_cpu_backend_runs_without_a_gpu_sensor(tmp_path: Path) -> None:
    """
    Build the run dependencies on the CPU backend with no GPU sensor.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means no TuneError, and the sensor reads
        nothing.
    :rtype: None
    """
    settings = tune_settings(tmp_path, backend="cpu")
    make = bootstrap.build_run_deps(settings)
    deps = make(cpu_experiment(), tmp_path / "runs.csv")
    assert deps.sensor.read() is None


def test_the_cpu_backend_refuses_a_gpu_only_experiment(
    tmp_path: Path,
) -> None:
    """
    Say in one line why the shipped example cannot run on the CPU.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means a TuneError names the CPU backend and no
        file changed.
    :rtype: None
    """
    settings = tune_settings(tmp_path, backend="cpu")
    before = settings.models_file.read_text(encoding="utf-8")
    make = bootstrap.build_run_deps(settings)
    with pytest.raises(TuneError, match="CPU backend") as caught:
        make(load_experiment(EXPERIMENT), tmp_path / "runs.csv")
    assert "\n" not in str(caught.value)
    assert settings.models_file.read_text(encoding="utf-8") == before


def cpu_experiment() -> Experiment:
    """
    Build the example experiment without anything that needs a GPU.

    :returns: A context factor, speed responses and a speed objective.
    :rtype: Experiment
    """
    ctx = Factor("ctx", FactorKind.NUMERIC, 2048, 8192, key="context_length")
    return replace(
        load_experiment(EXPERIMENT),
        factors=(ctx,),
        responses=("gen_tps",),
        objective=Objective("gen_tps", Goal.MAXIMIZE),
    )
