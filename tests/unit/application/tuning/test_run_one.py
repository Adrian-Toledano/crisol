"""Tests for running one planned run.

The file is ordered constants, classes, then tests.
"""

from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from crisol.application.tuning.run_one import RunDeps, run_one
from crisol.application.tuning.samples import read_samples, samples_path
from crisol.application.tuning.store import read_runs
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_ids import ModelId
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    GpuReading,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
)
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from tests.unit.application.tuning.preset_fakes import (
    BASE_CONTEXT,
    BASE_ID,
    Disk,
    make_disk,
    make_tools,
)
from tests.unit.application.tuning.runner_support import (
    CountingRuntime,
    FakeClock,
    ScriptedProvider,
    make_chunks,
    make_reading,
)
from tests.unit.application.tuning.store_support import make_experiment

LOW = make_reading(temp=40.0, used=100)
LOADED = make_reading(temp=60.0, used=2000)
HEADER = GgufHeader("qwen3", 2, 4, (2, 2), 64, 64, 4096, 1000)
CORNER = PlannedRun(1, 1, 1, RunKind.CORNER, 1, (-1.0, -1.0))
BASELINE = PlannedRun(2, 1, 0, RunKind.BASELINE, 1, (0.0, 0.0))


@dataclass
class Rig:
    """
    A run wired to fakes, with handles to inspect afterwards.

    :ivar RunDeps deps: The dependencies.
    :ivar Disk disk: The pretend `models.yaml`.
    :ivar ScriptedProvider provider: The provider.
    :ivar CountingRuntime runtime: The runtime.
    :ivar FakeClock clock: The clock.
    :ivar list[tuple[ModelId, RunSetting]] checks: Reload checks seen.
    """

    deps: RunDeps
    disk: Disk
    provider: ScriptedProvider
    runtime: CountingRuntime
    clock: FakeClock
    checks: list[tuple[ModelId, RunSetting]] = field(default_factory=list)


def make_rig(
    tmp_path: Path,
    readings: list[GpuReading | None] | None = None,
    reload_after: int = 0,
    header: GgufHeader | None = None,
    **changes: object,
) -> Rig:
    """
    Wire a run to fakes.

    :param Path tmp_path: The results folder.
    :param list[GpuReading | None] | None readings: The sensor script.
    :param int reload_after: How many checks say "not yet" first.
    :param GgufHeader | None header: The model geometry, if any.
    :param object changes: Experiment fields to replace.
    :returns: The rig.
    :rtype: Rig
    """
    experiment = make_experiment(model=BASE_ID, **changes)
    clock = FakeClock()
    provider = ScriptedProvider(clock, 0.1, make_chunks())
    runtime = CountingRuntime()
    disk = make_disk()
    checks: list[tuple[ModelId, RunSetting]] = []

    def reloaded(model_id: ModelId, setting: RunSetting) -> bool:
        checks.append((model_id, setting))
        return len(checks) > reload_after

    deps = RunDeps(
        experiment=experiment,
        edit=make_tools(disk),
        provider=provider,
        runtime=runtime,
        sensor=FakeGpuSensor(readings or [LOW, LOADED]),
        prompt="count to ten",
        runs_path=tmp_path / "runs.csv",
        reloaded=reloaded,
        clock=clock,
        sleep=clock.sleep,
        now=lambda: datetime(2026, 12, 20, tzinfo=UTC),
        default_context=BASE_CONTEXT,
        header=header,
        reload_timeout_s=2.0,
    )
    return Rig(deps, disk, provider, runtime, clock, checks)


def run(rig: Rig, planned: PlannedRun = CORNER) -> RunRecord:
    """
    Run one planned run on a rig.

    :param Rig rig: The rig.
    :param PlannedRun planned: The run.
    :returns: The record.
    :rtype: RunRecord
    """
    return run_one(rig.deps, planned)


def test_an_ok_run_records_responses_build_and_start(tmp_path: Path) -> None:
    """
    Specify the normal run.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means status OK, the medians of the
        measured requests, the server build and a clean start state.
    :rtype: None
    """
    record = run(make_rig(tmp_path))
    assert record.status is RunStatus.OK
    assert record.value("gen_tps") == 100.0
    assert record.value("vram_used_mb") == 2000.0
    assert record.server_build == "b13119"
    assert record.start.foreign_gpu_mb == 100
    assert record.error == ""


def test_sends_warmups_then_measured_requests_to_the_scratch_id(
    tmp_path: Path,
) -> None:
    """
    Specify the request count and target.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means one warmup plus three measured
        requests, all to `<model>:tune` with the prompt cache off.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig)
    requests = rig.provider.requests
    assert len(requests) == 4
    assert {r.model for r in requests} == {f"{BASE_ID}:tune"}
    assert not any(r.cache_prompt for r in requests)
    assert requests[0].messages[0].content == "count to ten"


def test_writes_the_decoded_setting_into_the_scratch_preset(
    tmp_path: Path,
) -> None:
    """
    Specify that the corner's flags and context reach the preset.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the preset holds context 2048 and the
        f16 cache flags of the all-low corner.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    record = run(rig)
    preset = rig.disk.specs[0].presets[0]
    assert preset.name == "tune"
    assert preset.context_length == 2048
    assert preset.flags == record.setting.flags
    assert "--cache-type-k f16" in preset.flags


def test_a_baseline_run_uses_no_extra_flags(tmp_path: Path) -> None:
    """
    Specify that the baseline is the model's own settings.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the record has no flags and no
        context of its own.
    :rtype: None
    """
    record = run(make_rig(tmp_path), BASELINE)
    assert record.setting == RunSetting(())


def test_unloads_everything_before_the_run(tmp_path: Path) -> None:
    """
    Specify the clean slate.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the runtime was told to unload once.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig)
    assert rig.runtime.unloads == 1


def test_waits_for_the_server_to_pick_up_the_setting(tmp_path: Path) -> None:
    """
    Specify the reload wait of spike S1.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the check was asked three times with
        the scratch id before the first request, and the wait used the
        injected sleep.
    :rtype: None
    """
    rig = make_rig(tmp_path, reload_after=2)
    record = run(rig)
    assert len(rig.checks) == 3
    assert rig.checks[0][0] == ModelId(BASE_ID, "tune")
    assert record.status is RunStatus.OK
    assert rig.clock.now >= 1.0


def test_a_setting_that_never_takes_effect_fails_the_run(
    tmp_path: Path,
) -> None:
    """
    Specify the reload timeout.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the run is FAILED with a reason that
        names the scratch id, and no request was sent.
    :rtype: None
    """
    rig = make_rig(tmp_path, reload_after=10**6)
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert f"{BASE_ID}:tune" in record.error
    assert rig.provider.requests == []


def test_a_dirty_start_is_recorded_and_not_measured(tmp_path: Path) -> None:
    """
    Specify the foreign-use rule at run level.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the run is DIRTY, has no responses
        and sent no request.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=900)])
    record = run(rig)
    assert record.status is RunStatus.DIRTY
    assert record.responses == ()
    assert record.start.foreign_gpu_mb == 900
    assert rig.provider.requests == []


def test_a_provider_failure_is_recorded_not_raised(tmp_path: Path) -> None:
    """
    Specify that a failed request does not stop the program.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the record is FAILED with the reason
        and is in the file.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    rig.provider.error = ProviderUnavailable("server down")
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert "server down" in record.error
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert [r.status for r in rows] == [RunStatus.FAILED]


def test_the_run_and_its_readings_are_stored(tmp_path: Path) -> None:
    """
    Specify the two result files.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means `runs.csv` has the run and
        `samples.csv` has readings tagged with its order.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    stored = read_samples(
        samples_path(rig.deps.runs_path), rig.deps.experiment
    )
    assert [r.planned.order for r in rows] == [1]
    assert stored
    assert {order for order, _ in stored} == {1}


def test_power_that_reads_zero_is_left_out_not_recorded_as_zero(
    tmp_path: Path,
) -> None:
    """
    Specify the `[N/A]` power case end to end.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means the run is OK, the temperature is
        there and power and energy are absent.
    :rtype: None
    """
    zero = make_reading(power=0.0, used=2000)
    rig = make_rig(
        tmp_path,
        readings=[LOW, zero],
        responses=("gen_tps", "power_w", "energy_j_per_token", "gpu_temp_c"),
    )
    record = run(rig)
    assert record.status is RunStatus.OK
    assert record.value("gpu_temp_c") == 60.0
    assert record.value("power_w") is None
    assert record.value("energy_j_per_token") is None


def test_computed_responses_come_from_the_header_and_the_setting(
    tmp_path: Path,
) -> None:
    """
    Specify the KV estimate and the extra context.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means 2048 tokens of f16 cache is 2 MiB and
        the free memory at the peak gives the extra tokens after a
        512 MiB reserve.
    :rtype: None
    """
    rig = make_rig(
        tmp_path,
        header=HEADER,
        responses=("gen_tps", "kv_cache_est_mb", "extra_ctx_tokens"),
    )
    record = run(rig)
    assert record.value("kv_cache_est_mb") == 2.0
    assert record.value("extra_ctx_tokens") == (8192 - 2000 - 512) * 1024


def test_computed_responses_are_left_out_without_a_header(
    tmp_path: Path,
) -> None:
    """
    Specify that nothing is imputed without the GGUF header.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means neither computed response is set.
    :rtype: None
    """
    rig = make_rig(
        tmp_path, responses=("gen_tps", "kv_cache_est_mb", "extra_ctx_tokens")
    )
    record = run(rig)
    assert record.value("kv_cache_est_mb") is None
    assert record.value("extra_ctx_tokens") is None


def test_load_time_is_the_first_warmup_first_text(tmp_path: Path) -> None:
    """
    Specify `load_s`.

    :param Path tmp_path: A scratch folder.
    :returns: None when a pass means it equals the first text time of the
        warmup (0.2 s with 0.1 s chunks) and is absent with no warmup.
    :rtype: None
    """
    with_warmup = run(make_rig(tmp_path, responses=("gen_tps", "load_s")))
    other = tmp_path / "other"
    other.mkdir()
    measurement = replace(make_experiment().measurement, warmup_requests=0)
    without = run(
        make_rig(
            other, responses=("gen_tps", "load_s"), measurement=measurement
        )
    )
    assert abs((with_warmup.value("load_s") or 0) - 0.2) < 1e-9
    assert without.value("load_s") is None
