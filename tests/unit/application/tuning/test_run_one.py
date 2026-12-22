"""Tests for running one planned run.

The file is ordered constants, classes, then tests.
"""

import csv
from dataclasses import replace
from pathlib import Path

from crisol.application.tuning.run_one import (
    cache_types,
    foreign_baseline,
    run_one,
)
from crisol.application.tuning.samples import samples_path
from crisol.application.tuning.store import read_runs
from crisol.domain.chat import Role
from crisol.domain.errors import InvalidRequest, ProviderUnavailable
from crisol.domain.model_ids import ModelId
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    GpuReading,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from tests.unit.application.tuning.preset_fakes import (
    BASE_ID,
)
from tests.unit.application.tuning.runner_support import (
    HEADER,
    LOW,
    BuildsProvider,
    CountingRuntime,
    Rig,
    make_chunks,
    make_reading,
    make_rig,
)
from tests.unit.application.tuning.store_support import make_experiment

CORNER = PlannedRun(1, 1, 1, RunKind.CORNER, 1, (-1.0, -1.0))
BASELINE = PlannedRun(2, 1, 0, RunKind.BASELINE, 1, (0.0, 0.0))


class FallingSensor:
    """
    A sensor whose memory in use falls on every read, without end.

    :ivar int used: The memory the next read reports, in MiB.
    :ivar int reads: How many reads were made.
    """

    def __init__(self, used: int) -> None:
        """
        Build the sensor.

        :param int used: The memory the first read reports, in MiB.
        :returns: Nothing.
        :rtype: None
        """
        self.used = used
        self.reads = 0

    def read(self) -> GpuReading | None:
        """
        Report the memory and lower it by 100 MiB.

        :returns: A reading.
        :rtype: GpuReading | None
        """
        reading = make_reading(temp=40.0, used=self.used)
        self.used -= 100
        self.reads += 1
        return reading


class UnloadAwareSensor:
    """
    A sensor that reports a low use only once everything was unloaded.

    :ivar CountingRuntime runtime: The runtime whose unloads are counted.
    """

    def __init__(self, runtime: CountingRuntime) -> None:
        """
        Build the sensor.

        :param CountingRuntime runtime: The runtime to watch.
        :returns: Nothing.
        :rtype: None
        """
        self.runtime = runtime

    def read(self) -> GpuReading | None:
        """
        Report 8000 MiB before the unload and 500 MiB after it.

        :returns: A reading.
        :rtype: GpuReading | None
        """
        used = 500 if self.runtime.unloads else 8000
        return make_reading(temp=40.0, used=used)


def run(rig: Rig, planned: PlannedRun = CORNER) -> RunRecord:
    """
    Run one planned run on a rig.

    :param Rig rig: The rig.
    :param PlannedRun planned: The run.
    :returns: The record.
    :rtype: RunRecord
    """
    return run_one(rig.deps, planned)


def test_cache_types_read_the_equals_spelling() -> None:
    """
    The K and V types are read from `--flag=value` as from `--flag value`.

    :returns: None; a pass means both spellings give the same pair.
    :rtype: None
    """
    spaced = RunSetting(("--cache-type-k q8_0", "-ctv q4_0"))
    equals = RunSetting(("--cache-type-k=q8_0", "-ctv=q4_0"))
    assert cache_types(equals) == cache_types(spaced) == ("q8_0", "q4_0")


def test_cache_types_default_to_f16() -> None:
    """
    A setting without the flags reads as f16 for both caches.

    :returns: None; a pass means (f16, f16).
    :rtype: None
    """
    assert cache_types(RunSetting(("--x 1",))) == ("f16", "f16")


def test_an_ok_run_records_responses_build_and_start(tmp_path: Path) -> None:
    """
    Specify the normal run.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means status OK, the medians of the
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
    :returns: None; a pass means one warmup plus three measured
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
    :returns: None; a pass means the preset holds context 2048 and the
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
    :returns: None; a pass means the record has no flags and no
        context of its own.
    :rtype: None
    """
    record = run(make_rig(tmp_path), BASELINE)
    assert record.setting == RunSetting(())


def test_unloads_everything_before_the_run(tmp_path: Path) -> None:
    """
    Specify the clean slate.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the runtime was told to unload once.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig)
    assert rig.runtime.unloads == 1


def test_the_foreign_baseline_is_read_after_the_unload(
    tmp_path: Path,
) -> None:
    """
    Specify that the baseline is taken once nothing of ours is loaded.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a sensor that says 8000 MiB before the
        unload and 500 MiB after it gives a recorded foreign use of 500.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    sensor = UnloadAwareSensor(rig.runtime)
    rig.deps = replace(rig.deps, sensor=sensor)
    record = run(rig)
    assert record.start.foreign_gpu_mb == 500


def test_waits_for_the_server_to_pick_up_the_setting(tmp_path: Path) -> None:
    """
    Specify the reload wait of spike S1.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the check was asked three times with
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
    :returns: None; a pass means the run is FAILED with a reason that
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
    :returns: None; a pass means the run is DIRTY, has no responses
        and sent no request.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=900)])
    record = run(rig)
    assert record.status is RunStatus.DIRTY
    assert record.responses == ()
    assert record.start.foreign_gpu_mb == 900
    assert rig.provider.requests == []


def test_the_scratch_models_own_memory_does_not_make_a_run_dirty(
    tmp_path: Path,
) -> None:
    """
    Specify that the baseline is read before the scratch model loads.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means 100 MiB in use before the load and
        3600 MiB after it gives an OK run with 100 as the foreign use.
    :rtype: None
    """
    loaded = make_reading(temp=40.0, used=3600)
    rig = make_rig(tmp_path, readings=[LOW, LOW, loaded])
    record = run(rig)
    assert record.status is RunStatus.OK
    assert record.start.foreign_gpu_mb == 100


def test_a_provider_failure_is_recorded_not_raised(tmp_path: Path) -> None:
    """
    Specify that a failed request does not stop the program.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the record is FAILED with the reason
        and is in the file.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=100)])
    rig.provider.error = ProviderUnavailable("server down")
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert "server down" in record.error
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert [r.status for r in rows] == [RunStatus.FAILED]


def test_a_transient_failure_is_retried_once_and_recorded_once(
    tmp_path: Path,
) -> None:
    """
    Specify that a server that was briefly down gets a second try.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the first attempt failed, the second
        was measured, one OK row is stored with a note that it was
        retried, and the failed attempt is not a row.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=100)])
    rig.provider.error = ProviderUnavailable("server down")
    rig.provider.error_times = 1
    record = run(rig)
    assert record.status is RunStatus.OK
    assert record.error.startswith("retried once after")
    assert "server down" in record.error
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert [r.status for r in rows] == [RunStatus.OK]
    assert rig.runtime.unloads == 2


def test_a_transient_failure_that_repeats_stops_after_one_retry(
    tmp_path: Path,
) -> None:
    """
    Specify that the retry is only one.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means exactly two attempts were made and one
        FAILED row is stored.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=100)])
    rig.provider.error = ProviderUnavailable("server down")
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert rig.runtime.unloads == 2
    assert len(rig.provider.requests) == 2
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    assert [r.status for r in rows] == [RunStatus.FAILED]


def test_a_refused_request_is_not_retried(tmp_path: Path) -> None:
    """
    Specify that a failure that will not change is not tried again.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means one attempt and a FAILED row.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    rig.provider.error = InvalidRequest("too big")
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert rig.runtime.unloads == 1


def test_a_setting_that_never_takes_effect_is_not_retried(
    tmp_path: Path,
) -> None:
    """
    Specify that a reload timeout is a configuration problem.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means one attempt and a FAILED row.
    :rtype: None
    """
    rig = make_rig(tmp_path, reload_after=10_000)
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert rig.runtime.unloads == 1


def test_a_dirty_start_is_not_retried(tmp_path: Path) -> None:
    """
    Specify that a refusal of the safety checks is final.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means one attempt and a DIRTY row.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=900)])
    record = run(rig)
    assert record.status is RunStatus.DIRTY
    assert rig.runtime.unloads == 1


def test_the_run_and_its_readings_are_stored(tmp_path: Path) -> None:
    """
    Specify the two result files.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means `runs.csv` has the run and
        `samples.csv` has readings tagged with its order.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    run(rig)
    rows = read_runs(rig.deps.runs_path, rig.deps.experiment)
    with samples_path(rig.deps.runs_path).open(newline="") as handle:
        stored = list(csv.DictReader(handle))
    assert [r.planned.order for r in rows] == [1]
    assert stored
    assert {row["run_order"] for row in stored} == {"1"}


def test_unavailable_power_is_left_out_not_recorded_as_zero(
    tmp_path: Path,
) -> None:
    """
    Specify the `[N/A]` power case end to end.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the run is OK, the temperature is
        there and power and energy are absent.
    :rtype: None
    """
    zero = make_reading(power=None, used=2000)
    rig = make_rig(
        tmp_path,
        readings=[LOW, LOW, LOW, zero],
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
    :returns: None; a pass means 2048 tokens of f16 cache is 2 MiB and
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
    :returns: None; a pass means neither computed response is set.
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
    :returns: None; a pass means it equals the first text time of the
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
    assert "load_s" not in dict(without.responses)


def test_a_baseline_with_its_own_setting_uses_it(tmp_path: Path) -> None:
    """
    Specify that a given baseline replaces the model's own settings.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the record carries the baseline of
        the experiment.
    :rtype: None
    """
    own = RunSetting(("--flash-attn on",), 4096)
    record = run(make_rig(tmp_path, baseline=own), BASELINE)
    assert record.setting == own


def test_the_request_is_greedy_seeded_and_bounded(tmp_path: Path) -> None:
    """
    Specify the sampling of the measurement request.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means temperature 0, the experiment seed,
        the token limit of the measurement, the user role and the prompt
        cache off.
    :rtype: None
    """
    rig = make_rig(tmp_path, seed=1234)
    run(rig)
    request = rig.provider.requests[0]
    assert request.options.temperature == 0.0
    assert request.options.seed == 1234
    assert (
        request.options.max_tokens
        == rig.deps.experiment.measurement.max_tokens
    )
    assert request.messages[0].role is Role.USER
    assert request.cache_prompt is False


def test_the_reload_wait_gives_up_after_exactly_the_timeout(
    tmp_path: Path,
) -> None:
    """
    Specify the length of the reload wait.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a 60 s timeout polled every 0.5 s
        checks 121 times, sleeps 60 s in all (after the 0.5 s the baseline
        waited) and names the 60 s.
    :rtype: None
    """
    rig = make_rig(tmp_path, reload_after=10**6)
    rig.deps = replace(rig.deps, reload_timeout_s=60.0, reload_poll_s=0.5)
    record = run(rig)
    assert record.status is RunStatus.FAILED
    assert record.error.endswith("within 60 s")
    assert len(rig.checks) == 121
    assert rig.clock.now == 60.5


def test_a_setting_that_takes_effect_on_the_last_poll_is_accepted(
    tmp_path: Path,
) -> None:
    """
    Specify the edge of the reload timeout.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a check that turns true at the 121st
        call (at 60 s) succeeds and one that turns true at the 122nd
        fails.
    :rtype: None
    """
    in_time = make_rig(tmp_path / "a", reload_after=120)
    late = make_rig(tmp_path / "b", reload_after=121)
    for rig in (in_time, late):
        rig.deps = replace(rig.deps, reload_timeout_s=60.0, reload_poll_s=0.5)
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert run(in_time).status is RunStatus.OK
    assert run(late).status is RunStatus.FAILED


def test_every_reload_check_gets_the_setting_in_force(
    tmp_path: Path,
) -> None:
    """
    Specify what the reload check is asked about.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means each check names the scratch id and
        the setting of the record.
    :rtype: None
    """
    rig = make_rig(tmp_path, reload_after=2)
    record = run(rig)
    assert {setting for _, setting in rig.checks} == {record.setting}


def test_an_error_without_a_message_records_its_class_name(
    tmp_path: Path,
) -> None:
    """
    Specify the reason of a failure that has no text.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the record error is the class name,
        and a failed run has an unknown start that is not dirty.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[make_reading(temp=40.0, used=100)])
    rig.provider.error = ProviderUnavailable("")
    record = run(rig)
    assert record.error.startswith("ProviderUnavailable")
    assert record.start == StartState(None, None, None, False)


def test_the_duration_is_measured_from_the_start_of_the_run(
    tmp_path: Path,
) -> None:
    """
    Specify the duration on a clock that does not start at zero.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a run of under a second on a clock
        at 1000 s lasts exactly the time the clock moved.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    rig.clock.now = 1000.0
    rig.provider.step_s = 0.001
    record = run(rig)
    assert record.duration_s == rig.clock.now - 1000.0
    assert 0.0 < record.duration_s < 1.0


def test_the_first_server_build_is_recorded(tmp_path: Path) -> None:
    """
    Specify the build of a run whose requests report different builds.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the first request's build is kept,
        and `unknown` when no request reports one.
    :rtype: None
    """
    rig = make_rig(tmp_path / "a")
    (tmp_path / "a").mkdir()
    clock = rig.clock
    provider = BuildsProvider(
        clock, 0.1, make_chunks(), builds=["warmup", "b1", "b2"]
    )
    rig.deps = replace(rig.deps, provider=provider)
    assert run(rig).server_build == "b1"
    (tmp_path / "b").mkdir()
    silent = make_rig(tmp_path / "b")
    bare = [replace(c, server_fingerprint="") for c in make_chunks()]
    silent.provider.chunks = bare
    assert run(silent).server_build == "unknown"


def test_a_response_that_cannot_be_computed_is_absent(
    tmp_path: Path,
) -> None:
    """
    Specify that an unknown value is left out, not stored as None.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means an unknown cache type leaves
        `kv_cache_est_mb` out of the responses.
    :rtype: None
    """
    odd = RunSetting(("--cache-type-k odd",), 2048)
    rig = make_rig(
        tmp_path,
        header=HEADER,
        baseline=odd,
        responses=("gen_tps", "kv_cache_est_mb"),
    )
    record = run(rig, BASELINE)
    assert [name for name, _ in record.responses] == ["gen_tps"]


def test_the_kv_estimate_reads_the_v_type_from_the_v_flag(
    tmp_path: Path,
) -> None:
    """
    Specify the cache types read from the flags.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means 2048 tokens with only a V type of
        q8_0 is 1.53125 MiB, with only a K type of q8_0 is the same, and
        with neither is 2 MiB.
    :rtype: None
    """
    estimates = []
    for number, flags in enumerate(
        (("--cache-type-v q8_0",), ("--cache-type-k q8_0",), ())
    ):
        folder = tmp_path / str(number)
        folder.mkdir()
        rig = make_rig(
            folder,
            header=HEADER,
            baseline=RunSetting(flags, 2048),
            responses=("gen_tps", "kv_cache_est_mb"),
        )
        estimates.append(run(rig, BASELINE).value("kv_cache_est_mb"))
    assert estimates == [1.53125, 1.53125, 2.0]


def test_the_kv_estimate_uses_the_context_the_server_allocates(
    tmp_path: Path,
) -> None:
    """
    Specify that an unpadded context is rounded up to 256 first.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means 2896 tokens of f16 cache is the
        estimate of 3072 tokens, 3 MiB, not 2.8 MiB.
    :rtype: None
    """
    rig = make_rig(
        tmp_path,
        header=HEADER,
        baseline=RunSetting((), 2896),
        responses=("gen_tps", "kv_cache_est_mb"),
    )
    assert run(rig, BASELINE).value("kv_cache_est_mb") == 3.0


def test_a_missing_context_uses_the_padded_model_default(
    tmp_path: Path,
) -> None:
    """
    Specify that the model default context is rounded up like any other.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a default of 4000 tokens and no context
        in the setting give the estimate of 4096 tokens, 4 MiB of f16.
    :rtype: None
    """
    rig = make_rig(
        tmp_path,
        header=HEADER,
        baseline=RunSetting(()),
        responses=("gen_tps", "kv_cache_est_mb"),
    )
    rig.deps = replace(rig.deps, default_context=4000)
    assert run(rig, BASELINE).value("kv_cache_est_mb") == 4.0


def test_no_room_left_gives_zero_extra_context(tmp_path: Path) -> None:
    """
    Specify the extra context when the free memory is under the reserve.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means 292 MiB free, below the 512 MiB
        reserve, gives 0 extra tokens and not a negative or a floor.
    :rtype: None
    """
    full = make_reading(used=7900)
    rig = make_rig(
        tmp_path,
        header=HEADER,
        readings=[LOW, LOW, LOW, full],
        responses=("gen_tps", "extra_ctx_tokens"),
    )
    assert run(rig).value("extra_ctx_tokens") == 0.0


def test_extra_context_is_left_out_without_a_free_memory_reading(
    tmp_path: Path,
) -> None:
    """
    Specify that no memory reading means no extra-context value.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the run is OK and the response is
        absent when the sensor stops answering after the start state.
    :rtype: None
    """
    rig = make_rig(
        tmp_path,
        header=HEADER,
        readings=[LOW, LOW, LOW, None],
        responses=("gen_tps", "extra_ctx_tokens"),
    )
    record = run(rig)
    assert record.status is RunStatus.OK
    assert record.value("extra_ctx_tokens") is None


def test_the_baseline_waits_until_the_memory_stops_falling(
    tmp_path: Path,
) -> None:
    """
    Specify the baseline read after the previous model is unloaded.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means readings of 3000, 1500, 120 and 118
        MiB give 118 (the settled value), after four reads and three
        sleeps of the injected clock.
    :rtype: None
    """
    falling = [make_reading(temp=40.0, used=n) for n in (3000, 1500, 120, 118)]
    rig = make_rig(tmp_path)
    sensor = FakeGpuSensor(falling)
    rig.deps = replace(rig.deps, sensor=sensor)
    assert foreign_baseline(rig.deps) == 118
    assert sensor.reads == 4
    assert rig.clock.now == 1.5


def test_a_baseline_that_never_settles_gives_up_at_the_timeout(
    tmp_path: Path,
) -> None:
    """
    Specify that the wait for the memory to settle is bounded.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a memory that falls on every read is
        read 11 times over 5 s and the lowest value is returned.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    sensor = FallingSensor(5000)
    rig.deps = replace(rig.deps, sensor=sensor)
    assert foreign_baseline(rig.deps) == 4000
    assert sensor.reads == 11
    assert rig.clock.now == 5.0


def test_a_baseline_read_that_fails_while_settling_keeps_the_last(
    tmp_path: Path,
) -> None:
    """
    Specify that a lost reading ends the wait with what was seen.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means 900 MiB then no reading gives 900.
    :rtype: None
    """
    rig = make_rig(
        tmp_path, readings=[make_reading(temp=40.0, used=900), None]
    )
    assert foreign_baseline(rig.deps) == 900


def test_a_run_without_a_baseline_reading_is_not_dirty(
    tmp_path: Path,
) -> None:
    """
    Specify the run when the sensor gives nothing before the load.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a failed baseline read gives an OK
        run with an unknown foreign use.
    :rtype: None
    """
    rig = make_rig(tmp_path, readings=[None, LOW])
    record = run(rig)
    assert record.status is RunStatus.OK
    assert record.start.foreign_gpu_mb is None


def test_the_settle_timeout_counts_from_the_first_read(
    tmp_path: Path,
) -> None:
    """
    Specify the baseline wait on a clock that does not start at zero.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a clock at 1000 s and a memory that
        keeps falling end the wait at 1005 s, after 11 reads.
    :rtype: None
    """
    rig = make_rig(tmp_path)
    rig.clock.now = 1000.0
    sensor = FallingSensor(5000)
    rig.deps = replace(rig.deps, sensor=sensor)
    foreign_baseline(rig.deps)
    assert sensor.reads == 11
    assert rig.clock.now == 1005.0


def test_a_fall_of_exactly_the_tolerance_counts_as_settled(
    tmp_path: Path,
) -> None:
    """
    Specify the edge of the settle tolerance.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means a fall of 16 MiB stops the wait and
        a fall of 17 MiB does not.
    :rtype: None
    """
    edge = FakeGpuSensor([make_reading(used=1000), make_reading(used=984)])
    over = FakeGpuSensor(
        [
            make_reading(used=1000),
            make_reading(used=983),
            make_reading(used=983),
        ]
    )
    rig = make_rig(tmp_path)
    assert foreign_baseline(replace(rig.deps, sensor=edge)) == 984
    assert edge.reads == 2
    assert foreign_baseline(replace(rig.deps, sensor=over)) == 983
    assert over.reads == 3


def test_a_run_with_an_empty_gpu_sensor_has_no_gpu_responses(
    tmp_path: Path,
) -> None:
    """
    Specify one measurement on a machine whose sensor reads nothing (the
    CPU backend).

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means the run does not crash, it is OK, the
        speed is there and the GPU responses are None.
    :rtype: None
    """
    rig = make_rig(
        tmp_path,
        responses=("gen_tps", "vram_used_mb", "power_w", "gpu_temp_c"),
    )
    deps = replace(rig.deps, sensor=FakeGpuSensor(()))
    record = run_one(deps, CORNER)
    assert record.status is RunStatus.OK
    assert record.value("gen_tps") == 100.0
    for name in ("vram_used_mb", "power_w", "gpu_temp_c"):
        assert record.value(name) is None
