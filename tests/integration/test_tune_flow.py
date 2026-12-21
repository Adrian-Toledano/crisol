"""The whole `crisol tune` flow on fakes, through the real Typer app.

plan, noise, run (both blocks), report, choose, confirm and apply run in
one test over a temporary results folder, models file and settings file;
nothing of the user's is read or written. The provider is a scripted one:
its speed depends on whether the scratch preset in `models.yaml` asks for
a q8_0 cache, so the design finds a real effect, and its power reading is
missing, so the flow also shows how an unmeasured response is reported.

The test never asserts on what a model said.

The file is ordered constants, classes, functions, then tests.
"""

import csv
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol import bootstrap
from crisol.application.tuning.run_one import RunDeps
from crisol.config.settings import Settings
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    Timings,
)
from crisol.domain.ports import GpuSensor, LLMProvider
from crisol.domain.tuning import Experiment
from crisol.domain.tuning_runs import GpuReading
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import FakeGpuSensor, FakeLLMProvider
from tests.unit.bootstrap_support import patch_bootstrap

real_run_deps = bootstrap.build_run_deps
REPO = Path(__file__).parents[2]
RUNNER = CliRunner()
SCRATCH_MODEL = "qwen3-1.7b-q8_0:tune"
FAST_FLAG = "--cache-type-k q8_0"
SLOW_TPS = 100.0
FAST_TPS = 130.0
MODELS_TEXT = """\
shared:
  base: >
    /app/llama-server --host 127.0.0.1 --port ${PORT}
models:
  - alias: qwen3-1.7b-q8_0
    id: qwen3-1.7b-q8_0
    file: Qwen3-1.7B-Q8_0.gguf
    roles: [chat]
    context_length: 8192
"""
EXPERIMENT_TEXT = """\
name: flow-test
model: qwen3-1.7b-q8_0
task: chat
seed: 11
factors:
  - name: ctx
    kind: numeric
    key: context_length
    low: 2048
    high: 4096
    scale: log
  - name: kv_type
    kind: categorical
    levels:
      f16: ["--cache-type-k f16", "--cache-type-v f16"]
      q8_0: ["--cache-type-k q8_0", "--cache-type-v q8_0"]
responses: [gen_tps, vram_used_mb, power_w]
objective:
  maximize: gen_tps
  limits: {vram_used_mb: "<= 7000"}
design: {type: full, center_points: 2, replicates: 2, block: replicate}
measurement:
  case: long
  max_tokens: 16
  requests: 2
  warmup_requests: 1
  sample_every_s: 0.001
  cooldown: {gpu_temp_c: 70, timeout_s: 5}
  abort_if_foreign_gpu_mb_over: 5000
  block_minutes: 20
guard:
  eval: ifeval
  test: sign
"""
GPU_READING = GpuReading(None, 50.0, 1800, 7000, 90, 40, (), 2000, 8192)


@dataclass
class Flow:
    """
    The files of one flow test.

    :ivar Path experiment: The experiment file.
    :ivar Path models: The models file the tools edit.
    :ivar Path results: The results root.
    """

    experiment: Path
    models: Path
    results: Path


class SpeedProvider:
    """
    A provider whose speed follows the scratch preset on disk.

    A request reads `models.yaml`: when the preset asks for a q8_0 cache the
    final chunk reports a faster speed. A little jitter that depends only
    on how many requests came before keeps the runs from being identical.
    """

    def __init__(self, models: Path) -> None:
        """
        Build the provider.

        :param Path models: The models file to read the preset from.
        :returns: Nothing.
        :rtype: None
        """
        self._models = models
        self._inner: LLMProvider = FakeLLMProvider(
            known_models=[SCRATCH_MODEL]
        )
        self._count = 0

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Answer a whole request.

        :param ChatRequest request: The request.
        :returns: The reply.
        :rtype: ChatResult
        """
        return self._inner.chat(request)

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Stream the reply with the speed of the current preset.

        :param ChatRequest request: The request.
        :returns: The chunks; the last one carries the timings.
        :rtype: Iterator[ChatChunk]
        """
        self._count += 1
        text = self._models.read_text(encoding="utf-8")
        base = FAST_TPS if FAST_FLAG in text else SLOW_TPS
        speed = base + (self._count % 5) * 0.1
        timings = Timings(2000.0, speed, timedelta(milliseconds=50))
        for chunk in self._inner.stream_chat(request):
            yield replace(chunk, timings=timings) if chunk.done else chunk


def build_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Flow:
    """
    Write the files of a flow and point the settings at them.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: The flow's files.
    :rtype: Flow
    """
    models = tmp_path / "models.yaml"
    models.write_text(MODELS_TEXT, encoding="utf-8")
    experiment = tmp_path / "flow.yaml"
    experiment.write_text(EXPERIMENT_TEXT, encoding="utf-8")
    results = tmp_path / "tune"
    prompts = REPO / "config" / "bench" / "prompts.yaml"
    config = tmp_path / "config.yaml"
    config.write_text(
        f"registry: yaml\nmodels_file: {models}\ntune_dir: {results}\n"
        f"bench_prompts: {prompts}\n"
        f"llama_swap_config: {tmp_path / 'llama-swap.yaml'}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CRISOL_CONFIG", str(config))
    patch_bootstrap(
        monkeypatch, "build_provider", lambda _s: SpeedProvider(models)
    )
    patch_bootstrap(monkeypatch, "build_gpu_sensor", fake_sensor)
    patch_bootstrap(monkeypatch, "build_run_deps", instant_run_deps)
    return Flow(experiment, models, results)


def instant_run_deps(
    settings: Settings,
) -> Callable[[Experiment, Path], RunDeps]:
    """
    Build the real run dependencies, but with waits that return at once.

    The real flow sleeps between sensor reads and reload checks; the fakes
    answer on the first read, so the waits only cost seconds.

    :param Settings settings: The user settings.
    :returns: A function from the experiment and its `runs.csv` path to
        the dependencies, with a sleep that does not wait.
    :rtype: Callable[[Experiment, Path], RunDeps]
    """
    make = real_run_deps(settings)

    def make_instant(experiment: Experiment, runs_path: Path) -> RunDeps:
        return replace(make(experiment, runs_path), sleep=no_sleep)

    return make_instant


def no_sleep(seconds: float) -> None:
    """
    Return at once instead of waiting.

    :param float seconds: Ignored.
    :returns: Nothing.
    :rtype: None
    """
    del seconds


def fake_sensor(settings: object) -> GpuSensor:
    """
    Give a sensor that always reads the same cool GPU without power.

    :param object settings: Ignored.
    :returns: The sensor.
    :rtype: GpuSensor
    """
    del settings
    return FakeGpuSensor([GPU_READING])


def tune(flow: Flow, *arguments: str) -> str:
    """
    Run `crisol tune ...` on the flow's experiment and check it worked.

    :param Flow flow: The flow's files.
    :param str arguments: The subcommand and its options.
    :returns: The output.
    :rtype: str
    """
    command, *options = arguments
    result = RUNNER.invoke(
        app, ["tune", command, str(flow.experiment), *options]
    )
    assert result.exit_code == 0, f"{command}: {result.output}"
    return result.output


def test_the_whole_tune_flow_on_fakes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Plan, measure, analyse, choose, confirm and apply one experiment.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means every command exits 0, the runs and the
        evidence are on disk, a response nobody measured is called
        unavailable, the scratch preset is gone and the new preset is the
        only change in the models file.
    :rtype: None
    """
    flow = build_flow(tmp_path, monkeypatch)
    assert "block" in tune(flow, "plan")
    noise = tune(flow, "noise", "--yes")
    assert "baseline repeated 5 times" in noise
    assert "power_w: unavailable" in noise
    first = tune(flow, "run", "--yes")
    assert "block 1 is done" in first
    assert "power_w unavailable" in first
    assert "block 2 is done" in tune(flow, "run", "--yes")
    assert "gen_tps" in tune(flow, "report")
    chosen = tune(flow, "choose")
    assert "best point predicted" in chosen
    assert "power_w unavailable" in chosen
    assert "kv_type" in chosen
    assert "confirmation passed" in tune(flow, "confirm", "--yes")
    applied = tune(flow, "apply", "--name", "fast", "--yes")
    assert "wrote the preset qwen3-1.7b-q8_0:fast" in applied
    check_disk(flow)


def check_disk(flow: Flow) -> None:
    """
    Check what the flow left on disk.

    :param Flow flow: The flow's files.
    :returns: Nothing; fails when the files are wrong.
    :rtype: None
    """
    folder = next(flow.results.iterdir())
    assert (folder / "runs.csv").is_file()
    assert (folder / "confirm.json").is_file()
    with (folder / "applied.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["preset_id"] for row in rows] == ["qwen3-1.7b-q8_0:fast"]
    text = flow.models.read_text(encoding="utf-8")
    assert "fast:" in text
    assert "tune:" not in text


def test_apply_before_confirm_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse to apply a preset when nothing was confirmed.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit code 1 naming `tune confirm` and an
        unchanged models file.
    :rtype: None
    """
    flow = build_flow(tmp_path, monkeypatch)
    before = flow.models.read_text(encoding="utf-8")
    result = RUNNER.invoke(
        app,
        ["tune", "apply", str(flow.experiment), "--name", "fast", "--yes"],
    )
    assert result.exit_code == 1
    assert "tune confirm" in result.output
    assert flow.models.read_text(encoding="utf-8") == before
