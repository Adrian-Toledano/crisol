"""Tests for the bench runner, on fakes and small stubs.

The runner never asserts on generated text, only on what it measures and
on what it leaves behind (the GPU is released).

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest

from crisol.application.bench.runner import (
    BenchRunner,
    fingerprint_of,
)
from crisol.domain.bench import BenchCase, BenchResult
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
    Timings,
    Usage,
)
from crisol.domain.errors import (
    ModelConfigError,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import ConfiguredModel, RunningModel
from crisol.domain.ports import HardwareDetector, ModelRuntime
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeModelConfigSource,
    FakeRuntime,
)

MODEL = "m1"
NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
TIMINGS = Timings(100.0, 20.0, timedelta(milliseconds=250))
CASES = (BenchCase("short", "Hi.", 32), BenchCase("long", "Long text.", 64))
LOADED = RunningModel(MODEL, "ready", None)
GPU = GpuInfo(0, "gpu", 8192, 5000, None, ())


class TimedProvider:
    """
    A provider that streams two chunks and ends with the given timings.

    :ivar list[ChatRequest] requests: The requests it received.
    """

    def __init__(
        self,
        timings: Timings | None,
        fail_from: int | None = None,
        fingerprint: str = "",
    ) -> None:
        """
        Build the provider.

        :param Timings | None timings: Timings of the final chunk.
        :param int | None fail_from: The zero-based call from which every
            call raises ProviderUnavailable. None means never.
        :param str fingerprint: The server fingerprint of the final chunk.
        :returns: Nothing.
        :rtype: None
        """
        self._timings = timings
        self._fail_from = fail_from
        self._fingerprint = fingerprint
        self._calls = 0
        self.requests: list[ChatRequest] = []

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Not used by the runner.

        :param ChatRequest request: Ignored.
        :returns: Never.
        :rtype: ChatResult
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and stream a fixed reply.

        :param ChatRequest request: The request.
        :returns: A text chunk, then the final chunk with the timings.
        :rtype: Iterator[ChatChunk]
        :raises ProviderUnavailable: If built with `fail_from` and the
            call is that one or a later one.
        """
        self._calls += 1
        if self._fail_from is not None and self._calls > self._fail_from:
            raise ProviderUnavailable("down")
        self.requests.append(request)
        return iter(
            [
                ChatChunk("x", False),
                ChatChunk(
                    "",
                    True,
                    Usage(1, 1),
                    self._timings,
                    server_fingerprint=self._fingerprint,
                ),
            ]
        )


class LoadAwareHardware:
    """
    A detector that reports VRAM in use only while a model is running.
    """

    def __init__(self, runtime: ModelRuntime) -> None:
        """
        Build the detector.

        :param ModelRuntime runtime: Whose running models decide the VRAM.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime

    def detect(self) -> HardwareProfile:
        """
        Report 5000 MiB used when a model runs, else 0.

        :returns: A one-GPU profile.
        :rtype: HardwareProfile
        """
        used = 5000 if self._runtime.running() else 0
        gpu = GpuInfo(0, "gpu", 8192, used, None, ())
        return HardwareProfile((gpu,), 0)


class CountingHardware:
    """
    A detector that notes how many requests were sent at each reading.

    :ivar list[int] sent_at_reading: The provider's request count at each
        `detect` call.
    """

    def __init__(self, provider: TimedProvider) -> None:
        """
        Build the detector.

        :param TimedProvider provider: Whose requests are counted.
        :returns: Nothing.
        :rtype: None
        """
        self._provider = provider
        self.sent_at_reading: list[int] = []

    def detect(self) -> HardwareProfile:
        """
        Note the request count and report one GPU.

        :returns: A one-GPU profile.
        :rtype: HardwareProfile
        """
        self.sent_at_reading.append(len(self._provider.requests))
        return HardwareProfile((GPU,), 0)


def make_runner(
    provider: TimedProvider | None = None,
    runtime: FakeRuntime | None = None,
    hardware: HardwareDetector | None = None,
    models: list[ConfiguredModel] | None = None,
    think: bool | None = None,
    repeats: int = 1,
    clock: Callable[[], datetime] | None = None,
) -> BenchRunner:
    """
    Build a runner over fakes.

    :param TimedProvider | None provider: The provider, or a default.
    :param FakeRuntime | None runtime: The runtime, or one with MODEL up.
    :param HardwareDetector | None hardware: The detector, or one GPU.
    :param list[ConfiguredModel] | None models: The config, or one model
        with a cmd.
    :param bool | None think: The thinking switch, None for the default.
    :param int repeats: Measured requests per case; 1 unless a test is
        about repeats.
    :param Callable[[], datetime] | None clock: The clock, or a fixed one.
    :returns: The runner, with a fixed clock unless one is given.
    :rtype: BenchRunner
    """
    runtime = runtime or FakeRuntime([MODEL], [LOADED])
    config = models or [ConfiguredModel(MODEL, None, "server --x 1")]
    return BenchRunner(
        provider or TimedProvider(TIMINGS),
        runtime,
        hardware or FakeHardware(HardwareProfile((GPU,), 0)),
        FakeModelConfigSource(config),
        clock or (lambda: NOW),
        think=think,
        repeats=repeats,
    )


def test_one_result_per_case_in_order() -> None:
    """
    The runner returns one result per case, named after it, for the
    model and stamped by the injected clock.

    :returns: Nothing. Passes when names, model and time match.
    :rtype: None
    """
    results = make_runner().run(MODEL, CASES)
    assert [result.case for result in results] == ["short", "long"]
    assert {result.model for result in results} == {MODEL}
    assert {result.at for result in results} == {NOW}


def test_each_case_is_sent_as_one_user_message_with_its_limit() -> None:
    """
    The request is exactly the model id, the prompt as the only user
    message, and the case limit as the only option.

    :returns: Nothing. Passes when both requests equal the expected ones.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    make_runner(provider).run(MODEL, CASES)
    warmup, *measured = provider.requests
    assert warmup == provider.requests[1]
    assert measured == [
        ChatRequest(
            MODEL,
            (Message(Role.USER, "Hi."),),
            GenerationOptions(max_tokens=32),
            cache_prompt=False,
        ),
        ChatRequest(
            MODEL,
            (Message(Role.USER, "Long text."),),
            GenerationOptions(max_tokens=64),
            cache_prompt=False,
        ),
    ]


def test_each_result_is_reported_as_soon_as_it_is_measured() -> None:
    """
    The callback gets every result, in order, before `run` returns.

    :returns: Nothing. Passes when the callback saw what `run` returned.
    :rtype: None
    """
    seen: list[BenchResult] = []
    results = make_runner().run(MODEL, CASES, seen.append)
    assert seen == results


def test_results_before_a_failure_are_still_reported() -> None:
    """
    When the second case fails, the first result already reached the
    callback, and the error still propagates.

    :returns: Nothing. Passes when one result was seen and the error rose.
    :rtype: None
    """
    seen: list[BenchResult] = []
    runner = make_runner(TimedProvider(TIMINGS, fail_from=2))
    with pytest.raises(ProviderUnavailable):
        runner.run(MODEL, CASES, seen.append)
    assert [result.case for result in seen] == ["short"]


def test_timings_come_from_the_final_chunk() -> None:
    """
    The result holds the timings the provider reported.

    :returns: Nothing. Passes when they equal the provider's.
    :rtype: None
    """
    results = make_runner().run(MODEL, CASES)
    assert all(result.timings == TIMINGS for result in results)


def test_missing_timings_become_empty_timings() -> None:
    """
    A server that reports no timings gives a result with all None.

    :returns: Nothing. Passes when the timings fields are None.
    :rtype: None
    """
    results = make_runner(TimedProvider(None)).run(MODEL, CASES)
    assert results[0].timings == Timings(None, None, None)


def test_vram_is_read_from_the_first_gpu_only() -> None:
    """
    With two GPUs of different use, the reading is gpus[0], in MiB.

    :returns: Nothing. Passes when vram_after_case_mb is the first GPU's value.
    :rtype: None
    """
    second = GpuInfo(1, "gpu", 8192, 7000, None, ())
    hardware = FakeHardware(HardwareProfile((GPU, second), 0))
    results = make_runner(hardware=hardware).run(MODEL, CASES)
    assert [result.vram_after_case_mb for result in results] == [5000, 5000]


def test_the_default_clock_gives_timezone_aware_utc_times() -> None:
    """
    Without an injected clock, `at` is a UTC time, not a naive one.

    :returns: Nothing. Passes when the offset is zero.
    :rtype: None
    """
    runner = BenchRunner(
        TimedProvider(TIMINGS),
        FakeRuntime([MODEL]),
        FakeHardware(HardwareProfile((GPU,), 0)),
        FakeModelConfigSource([ConfiguredModel(MODEL, None, "x")]),
    )
    result = runner.run(MODEL, CASES)[0]
    assert result.at.utcoffset() == timedelta(0)


def test_no_gpu_gives_no_vram() -> None:
    """
    A machine without a GPU gives None, not an error.

    :returns: Nothing. Passes when vram_after_case_mb is None.
    :rtype: None
    """
    runner = make_runner(hardware=FakeHardware(HardwareProfile((), 0)))
    assert runner.run(MODEL, CASES)[0].vram_after_case_mb is None


def test_vram_is_read_while_the_model_is_still_loaded() -> None:
    """
    VRAM is measured before the GPU is released.

    :returns: Nothing. Passes when the reading is the loaded one, not 0.
    :rtype: None
    """
    runtime = FakeRuntime([MODEL], [LOADED])
    runner = BenchRunner(
        TimedProvider(TIMINGS),
        runtime,
        LoadAwareHardware(runtime),
        FakeModelConfigSource([ConfiguredModel(MODEL, None, "x")]),
        lambda: NOW,
    )
    assert runner.run(MODEL, CASES)[-1].vram_after_case_mb == 5000


def test_the_gpu_is_released_when_the_run_ends() -> None:
    """
    unload_all is called after a successful run.

    :returns: Nothing. Passes when no model is running afterwards.
    :rtype: None
    """
    runtime = FakeRuntime([MODEL], [LOADED])
    make_runner(runtime=runtime).run(MODEL, CASES)
    assert runtime.running() == []


def test_the_gpu_is_released_when_the_run_fails() -> None:
    """
    unload_all is called even when the provider raises, and the error
    still reaches the caller.

    :returns: Nothing. Passes when the error propagates and none runs.
    :rtype: None
    """
    runtime = FakeRuntime([MODEL], [LOADED])
    runner = make_runner(TimedProvider(None, fail_from=0), runtime)
    with pytest.raises(ProviderUnavailable):
        runner.run(MODEL, CASES)
    assert runtime.running() == []


class BrokenUnload(FakeRuntime):
    """
    A runtime whose `unload_all` always fails.
    """

    def unload_all(self) -> None:
        """
        Fail like an engine that went away.

        :returns: Never.
        :rtype: None
        :raises ProviderError: Always.
        """
        raise ProviderError("unload failed")


def test_a_failed_unload_does_not_hide_the_run_error() -> None:
    """
    When a case fails and the unload fails too, the case error is the one
    that propagates, and the unload failure is noted on it.

    :returns: Nothing. Passes when ProviderUnavailable rises with a note.
    :rtype: None
    """
    runner = make_runner(
        TimedProvider(None, fail_from=0), BrokenUnload([MODEL])
    )
    with pytest.raises(ProviderUnavailable) as caught:
        runner.run(MODEL, CASES)
    assert any("unload failed" in note for note in caught.value.__notes__)


def test_a_failed_unload_after_a_good_run_propagates() -> None:
    """
    With no earlier error, the unload error reaches the caller.

    :returns: Nothing. Passes when ProviderError rises.
    :rtype: None
    """
    runner = make_runner(runtime=BrokenUnload([MODEL]))
    with pytest.raises(ProviderError, match="unload failed"):
        runner.run(MODEL, CASES)


def test_the_fingerprint_comes_from_the_models_cmd() -> None:
    """
    Every result carries the fingerprint of the configured cmd.

    :returns: Nothing. Passes when it equals `fingerprint_of(cmd)`.
    :rtype: None
    """
    results = make_runner().run(MODEL, CASES)
    expected = fingerprint_of("server --x 1")
    assert {result.flags_fingerprint for result in results} == {expected}


def test_a_model_without_a_cmd_has_the_unknown_fingerprint() -> None:
    """
    No cmd, or a model the config does not list, gives "unknown".

    :returns: Nothing. Passes when both cases give the marker.
    :rtype: None
    """
    no_cmd = make_runner(models=[ConfiguredModel(MODEL, None)])
    other = make_runner(models=[ConfiguredModel("other", None, "x")])
    for runner in (no_cmd, other):
        result = runner.run(MODEL, CASES)[0]
        assert result.flags_fingerprint == "unknown"


def test_an_unreadable_config_is_an_error() -> None:
    """
    A missing config is not hidden behind "unknown".

    :returns: Nothing. Passes when ModelConfigError is raised.
    :rtype: None
    """
    runner = BenchRunner(
        TimedProvider(TIMINGS),
        FakeRuntime([MODEL]),
        FakeHardware(HardwareProfile((), 0)),
        FakeModelConfigSource(readable=False),
        lambda: NOW,
    )
    with pytest.raises(ModelConfigError):
        runner.run(MODEL, CASES)


def test_fingerprint_is_a_pinned_sha256_prefix_of_the_normalized_cmd() -> None:
    """
    Whitespace and line breaks do not matter, and the value is the first
    12 hex digits of the SHA-256 of "a b c", so stored CSVs stay valid.

    :returns: Nothing. Passes when both spellings give the literal.
    :rtype: None
    """
    pinned = "0e9f64031fcb"
    assert fingerprint_of("a  b\n c") == pinned
    assert fingerprint_of("a b c") == pinned


def test_another_flag_changes_the_fingerprint() -> None:
    """
    A different command gives a different fingerprint.

    :returns: Nothing. Passes when the two values differ.
    :rtype: None
    """
    assert fingerprint_of("server --a 1") != fingerprint_of("server --a 2")


def test_every_request_turns_the_prompt_cache_off() -> None:
    """
    Warmup and each repeat ask the server not to reuse the cached prompt, so
    prompt eval is measured cold every time.

    :returns: Nothing. Passes when every request has `cache_prompt` False.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    make_runner(provider, repeats=3).run(MODEL, CASES)
    assert len(provider.requests) == 1 + 2 * 3
    assert {r.cache_prompt for r in provider.requests} == {False}


def test_the_thinking_switch_reaches_every_request() -> None:
    """
    A runner built with `think=False` sends it on each case, and the default
    leaves it unset.

    :returns: Nothing. Passes when every request has the expected value.
    :rtype: None
    """
    off, default = TimedProvider(TIMINGS), TimedProvider(TIMINGS)
    make_runner(off, think=False).run(MODEL, CASES)
    make_runner(default).run(MODEL, CASES)
    assert {r.options.think for r in off.requests} == {False}
    assert {r.options.think for r in default.requests} == {None}


def test_results_record_think_ctx_and_no_preset_for_a_base_model() -> None:
    """
    A base model id gives an empty preset, the ctx of its cmd, and the
    runner's think switch; baseline and build stay unknown.

    :returns: Nothing. Passes when the recorded fields match.
    :rtype: None
    """
    models = [ConfiguredModel(MODEL, None, "server -m x --ctx-size 8192")]
    result = make_runner(models=models, think=False).run(MODEL, CASES)[0]
    assert (result.think, result.ctx, result.preset) == (False, 8192, "")
    assert (result.vram_baseline_mb, result.server_build) == (None, "")


def test_results_record_the_preset_of_a_model_preset_id() -> None:
    """
    The id `model:preset` gives the preset name, and `-c` gives the ctx.

    :returns: Nothing. Passes when preset and ctx are read.
    :rtype: None
    """
    model_id = "m1:agent"
    models = [ConfiguredModel(model_id, None, "server -c 16384 --x 1")]
    runtime = FakeRuntime([model_id])
    runner = make_runner(runtime=runtime, models=models)
    result = runner.run(model_id, CASES)[0]
    assert (result.preset, result.ctx, result.think) == ("agent", 16384, None)


@pytest.mark.parametrize("cmd", [None, "server --x 1", "server -c abc"])
def test_an_unknown_ctx_is_none(cmd: str | None) -> None:
    """
    No cmd, no ctx flag or a non-numeric value gives ctx None.

    :param str | None cmd: The launch command to try, from the table.
    :returns: Nothing. Passes when ctx is None.
    :rtype: None
    """
    models = [ConfiguredModel(MODEL, None, cmd)]
    assert make_runner(models=models).run(MODEL, CASES)[0].ctx is None


@pytest.mark.parametrize(
    ("cmd", "expected"),
    [
        ("server --ctx-size=4096 --x 1", 4096),
        ("server -c4096 --x 1", 4096),
        ("server -c 2048 --ctx-size 8192", 8192),
        ("server --ctx-size 8192 -c 2048", 2048),
        ("server --ctx-size 8192 -c 0", None),
        ("server -c 1", 1),
        ("server -c 0", None),
        ("server --ctx-size 0", None),
        ("server --ctx-size=-5", None),
        ("server -c", None),
    ],
)
def test_ctx_is_read_like_llama_server_reads_it(
    cmd: str, expected: int | None
) -> None:
    """
    Both spellings of both flags work, the last one wins, and zero or a
    negative value means no known window.

    :param str cmd: The launch command to try, from the table.
    :param int | None expected: The ctx the result should hold.
    :returns: Nothing. Passes when the result holds the expected ctx.
    :rtype: None
    """
    models = [ConfiguredModel(MODEL, None, cmd)]
    result = make_runner(models=models).run(MODEL, CASES)[0]
    assert result.ctx == expected


def test_the_server_build_comes_from_the_final_chunk() -> None:
    """
    The result records the fingerprint the server sent, and no build when it
    sent none.

    :returns: Nothing. Passes when the build equals the fingerprint, and is
        empty for a provider without one.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS, fingerprint="b13119-d26407674")
    results = make_runner(provider).run(MODEL, CASES)
    assert all(r.server_build == "b13119-d26407674" for r in results)
    assert make_runner().run(MODEL, CASES)[0].server_build == ""


class ScriptedProvider(TimedProvider):
    """
    A provider whose n-th reply carries the n-th scripted timings.
    """

    def __init__(self, script: list[Timings]) -> None:
        """
        Build the provider.

        :param list[Timings] script: Timings per call, in call order.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(None)
        self._script = script

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and end with the next scripted timings.

        :param ChatRequest request: The request.
        :returns: A text chunk, then the final chunk.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        timings = self._script[len(self.requests) - 1]
        return iter(
            [ChatChunk("x", False), ChatChunk("", True, Usage(1, 1), timings)]
        )


def timings(prompt: float, gen: float, ttft: float) -> Timings:
    """
    Build timings from plain numbers.

    :param float prompt: Prompt speed.
    :param float gen: Generation speed.
    :param float ttft: Time to first token in seconds.
    :returns: The timings.
    :rtype: Timings
    """
    return Timings(prompt, gen, timedelta(seconds=ttft))


def test_one_warmup_request_precedes_the_measured_ones() -> None:
    """
    One discarded request per model is sent before any case, and it does
    not become a result.

    :returns: Nothing. Passes when the requests are warmup plus the cases
        times the repeats, and the results are one per case.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    results = make_runner(provider, repeats=3).run(MODEL, CASES)
    assert len(provider.requests) == 1 + 2 * 3
    assert len(results) == 2


def test_the_warmup_is_not_part_of_the_median() -> None:
    """
    A slow first reply (the warmup) does not influence the recorded values.

    :returns: Nothing. Passes when the median is of the three measured
        replies only.
    :rtype: None
    """
    script = [
        timings(1.0, 1.0, 9.0),
        timings(100.0, 20.0, 1.0),
        timings(300.0, 40.0, 3.0),
        timings(200.0, 30.0, 2.0),
    ]
    runner = make_runner(ScriptedProvider(script), repeats=3)
    result = runner.run(MODEL, CASES[:1])[0]
    assert result.timings == timings(200.0, 30.0, 2.0)


def test_the_result_holds_the_median_and_the_number_of_repeats() -> None:
    """
    With 5 repeats the recorded speeds are the middle values.

    :returns: Nothing. Passes when timings are medians and repeats is 5.
    :rtype: None
    """
    script = [timings(0.5, 0.5, 0.5)] + [
        timings(p, g, t)
        for p, g, t in [
            (5, 50, 5),
            (1, 10, 1),
            (4, 40, 4),
            (2, 20, 2),
            (3, 30, 3),
        ]
    ]
    runner = make_runner(ScriptedProvider(script), repeats=5)
    result = runner.run(MODEL, CASES[:1])[0]
    assert result.timings == timings(3.0, 30.0, 3.0)
    assert result.repeats == 5


def test_the_spread_is_range_over_median_in_percent() -> None:
    """
    Spread is (max - min) / median * 100, for generation and prompt speed.

    :returns: Nothing. Passes when both spreads are the computed values.
    :rtype: None
    """
    script = [
        timings(1.0, 1.0, 1.0),
        timings(90.0, 18.0, 1.0),
        timings(100.0, 20.0, 1.0),
        timings(110.0, 22.0, 1.0),
    ]
    runner = make_runner(ScriptedProvider(script), repeats=3)
    result = runner.run(MODEL, CASES[:1])[0]
    assert result.gen_spread_pct == pytest.approx(20.0)
    assert result.prompt_spread_pct == pytest.approx(20.0)


def test_one_repeat_has_no_spread() -> None:
    """
    A single measurement has a median but no spread.

    :returns: Nothing. Passes when repeats is 1 and spreads are None.
    :rtype: None
    """
    result = make_runner(repeats=1).run(MODEL, CASES)[0]
    assert result.repeats == 1
    assert (result.gen_spread_pct, result.prompt_spread_pct) == (None, None)


def test_missing_values_are_left_out_of_the_median() -> None:
    """
    A repeat without a reported speed is skipped for that speed; when none
    reported it, the value and its spread are unknown.

    :returns: Nothing. Passes when the median uses the known values and the
        all-unknown speed is None with no spread.
    :rtype: None
    """
    empty = Timings(None, None, None)
    script = [
        empty,
        Timings(None, 10.0, None),
        empty,
        Timings(None, 30.0, None),
    ]
    result = make_runner(ScriptedProvider(script), repeats=3).run(
        MODEL, CASES[:1]
    )[0]
    assert result.timings == Timings(None, 20.0, None)
    assert result.gen_spread_pct == pytest.approx(100.0)
    assert result.prompt_spread_pct is None


def test_a_failed_repeat_records_no_partial_result() -> None:
    """
    When the third repeat of the first case fails, nothing is reported for
    that case, the error propagates and the GPU is released.

    :returns: Nothing. Passes when no result was seen and no model runs.
    :rtype: None
    """
    seen: list[BenchResult] = []
    runtime = FakeRuntime([MODEL], [LOADED])
    runner = make_runner(
        TimedProvider(TIMINGS, fail_from=3), runtime, repeats=3
    )
    with pytest.raises(ProviderUnavailable):
        runner.run(MODEL, CASES, seen.append)
    assert seen == []
    assert runtime.running() == []


def test_a_failed_warmup_stops_the_run() -> None:
    """
    If the warmup fails, no case is measured and the error propagates.

    :returns: Nothing. Passes when the error rises on the first request.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS, fail_from=0)
    with pytest.raises(ProviderUnavailable):
        make_runner(provider).run(MODEL, CASES)
    assert provider.requests == []


def test_repeats_below_one_are_refused() -> None:
    """
    A runner cannot be built with no measured request.

    :returns: Nothing. Passes when ValueError names repeats.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^repeats must be at least 1$"):
        make_runner(repeats=0)


def test_no_cases_means_no_requests() -> None:
    """
    With nothing to measure, no warmup is sent.

    :returns: Nothing. Passes when the provider got no request.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    assert make_runner(provider).run(MODEL, ()) == []
    assert provider.requests == []


def test_the_baseline_is_read_once_before_the_warmup() -> None:
    """
    With nothing loaded, VRAM is read once before the first request and
    once after each case.

    :returns: Nothing. Passes when the readings happen at 0 requests, then
        after the warmup plus each case.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    hardware = CountingHardware(provider)
    runner = make_runner(provider, FakeRuntime([MODEL]), hardware)
    runner.run(MODEL, CASES)
    assert hardware.sent_at_reading == [0, 2, 3]


def test_every_result_of_a_run_carries_the_same_baseline() -> None:
    """
    The one baseline reading is stored on every result of the run.

    :returns: Nothing. Passes when both results hold the reading.
    :rtype: None
    """
    runner = make_runner(runtime=FakeRuntime([MODEL]))
    results = runner.run(MODEL, CASES)
    assert [r.vram_baseline_mb for r in results] == [5000, 5000]


def test_no_baseline_when_a_model_is_already_running() -> None:
    """
    A loaded model makes the reading meaningless, so it is left unknown,
    and nothing is unloaded to get one.

    :returns: Nothing. Passes when the baseline is None, only one
        reading per case was taken, and the model was not unloaded before
        the run.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    hardware = CountingHardware(provider)
    runtime = FakeRuntime([MODEL], [LOADED])
    results = make_runner(provider, runtime, hardware).run(MODEL, CASES)
    assert {r.vram_baseline_mb for r in results} == {None}
    assert hardware.sent_at_reading == [2, 3]


class BrokenRunning(FakeRuntime):
    """
    A runtime whose `running()` fails, as when the engine just went away.
    """

    def running(self) -> list[RunningModel]:
        """
        Fail like an unreachable engine.

        :returns: Nothing.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable("down")


def test_no_baseline_when_the_runtime_cannot_be_asked() -> None:
    """
    If `running()` fails, the baseline is unknown and the run goes on.

    :returns: Nothing. Passes when the baseline is None and both cases ran.
    :rtype: None
    """
    runner = make_runner(runtime=BrokenRunning([MODEL]))
    results = runner.run(MODEL, CASES)
    assert [r.vram_baseline_mb for r in results] == [None, None]


def test_no_gpu_gives_no_baseline() -> None:
    """
    A machine without a GPU has no baseline, not an error.

    :returns: Nothing. Passes when the baseline is None.
    :rtype: None
    """
    runner = make_runner(
        runtime=FakeRuntime([MODEL]),
        hardware=FakeHardware(HardwareProfile((), 0)),
    )
    assert runner.run(MODEL, CASES)[0].vram_baseline_mb is None


class StepClock:
    """
    A clock that only moves when told to.

    :ivar datetime now: The current time.
    """

    def __init__(self) -> None:
        """
        Start at `NOW`.

        :returns: Nothing.
        :rtype: None
        """
        self.now = NOW

    def __call__(self) -> datetime:
        """
        Read the clock.

        :returns: The current time.
        :rtype: datetime
        """
        return self.now

    def advance(self, seconds: float) -> None:
        """
        Move the clock forward.

        :param float seconds: How far.
        :returns: Nothing.
        :rtype: None
        """
        self.now += timedelta(seconds=seconds)


class SlowProvider(TimedProvider):
    """
    A provider whose n-th reply takes scripted time before each chunk.

    The chunks are an empty one, one with `first`, then the final one.
    """

    def __init__(
        self,
        clock: StepClock,
        delays: list[tuple[float, float]],
        first: ChatChunk | None = None,
    ) -> None:
        """
        Build the provider.

        :param StepClock clock: Advanced while the reply streams.
        :param list[tuple[float, float]] delays: Per call, the seconds
            before the empty chunk and then before the `first` chunk.
        :param ChatChunk | None first: The chunk after the empty one;
            None means one with the text "x".
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(TIMINGS)
        self._clock = clock
        self._delays = delays
        self._first = first or ChatChunk("x", False)

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and stream with the scripted delays.

        :param ChatRequest request: The request.
        :returns: An empty chunk, the first chunk, then the final one.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        before_empty, before_first = self._delays[len(self.requests) - 1]
        return self._stream(before_empty, before_first)

    def _stream(
        self, before_empty: float, before_first: float
    ) -> Iterator[ChatChunk]:
        """
        Yield the chunks, moving the clock before each of the first two.

        :param float before_empty: Seconds before the empty chunk.
        :param float before_first: Seconds before the first chunk.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        self._clock.advance(before_empty)
        yield ChatChunk("", False)
        self._clock.advance(before_first)
        yield self._first
        yield ChatChunk("", True, Usage(1, 1), TIMINGS)


def test_wall_ttft_is_the_median_time_to_the_first_content_chunk() -> None:
    """
    The wall time runs from sending the request to the first chunk with
    text, so an empty leading chunk does not stop it, and the result holds
    the median of the repeats, without the warmup.

    :returns: Nothing. Passes when the value is the median of the three
        measured replies (2, 4 and 3 seconds).
    :rtype: None
    """
    clock = StepClock()
    delays = [(9.0, 9.0), (0.5, 1.5), (1.0, 3.0), (1.0, 2.0)]
    runner = make_runner(SlowProvider(clock, delays), repeats=3, clock=clock)
    assert runner.run(MODEL, CASES[:1])[0].wall_ttft_s == 3.0


def test_a_clock_that_steps_back_gives_zero_not_an_error() -> None:
    """
    If the wall clock jumps back during a reply, the wait is clamped to
    zero instead of making `BenchResult` raise.

    :returns: Nothing. Passes when the run finishes with a wall time of 0.
    :rtype: None
    """
    clock = StepClock()
    provider = SlowProvider(clock, [(0.0, -5.0), (0.0, -5.0)])
    result = make_runner(provider, clock=clock).run(MODEL, CASES[:1])[0]
    assert result.wall_ttft_s == 0.0


def test_a_thinking_chunk_counts_as_the_first_content() -> None:
    """
    A chunk that only carries thinking text ends the wait: the user sees it
    arrive.

    :returns: Nothing. Passes when the time stops at the reasoning chunk.
    :rtype: None
    """
    clock = StepClock()
    thinking = ChatChunk("", False, reasoning="hmm")
    provider = SlowProvider(clock, [(1.0, 1.0), (0.5, 1.0)], thinking)
    result = make_runner(provider, clock=clock).run(MODEL, CASES[:1])[0]
    assert result.wall_ttft_s == 1.5


def test_wall_ttft_is_unknown_when_no_chunk_has_content() -> None:
    """
    A reply of only empty chunks leaves the wall time unknown.

    :returns: Nothing. Passes when the value is None.
    :rtype: None
    """
    clock = StepClock()
    empty = ChatChunk("", False)
    provider = SlowProvider(clock, [(1.0, 1.0), (1.0, 1.0)], empty)
    result = make_runner(provider, clock=clock).run(MODEL, CASES[:1])[0]
    assert result.wall_ttft_s is None


def test_load_time_is_the_warmup_wall_time_when_nothing_was_loaded() -> None:
    """
    With no model running before the run, the warmup caused the load, so
    its wall time to the first chunk is the load time, on every result.

    :returns: Nothing. Passes when both results hold the warmup's 8
        seconds, not the later replies' time.
    :rtype: None
    """
    clock = StepClock()
    delays = [(1.0, 7.0), (0.5, 0.5), (0.5, 0.5)]
    provider = SlowProvider(clock, delays)
    runner = make_runner(provider, FakeRuntime([MODEL]), clock=clock)
    results = runner.run(MODEL, CASES)
    assert [r.load_s for r in results] == [8.0, 8.0]


def test_no_load_time_when_a_model_was_already_running() -> None:
    """
    A loaded model means the warmup did not load anything, so the load time
    is unknown.

    :returns: Nothing. Passes when load_s is None.
    :rtype: None
    """
    clock = StepClock()
    provider = SlowProvider(clock, [(1.0, 7.0), (0.5, 0.5)])
    result = make_runner(provider, clock=clock).run(MODEL, CASES[:1])[0]
    assert result.load_s is None


def test_no_load_time_when_the_runtime_cannot_be_asked() -> None:
    """
    If it is unknown whether a model ran, the load time is unknown too.

    :returns: Nothing. Passes when load_s is None.
    :rtype: None
    """
    clock = StepClock()
    provider = SlowProvider(clock, [(1.0, 7.0), (0.5, 0.5)])
    runner = make_runner(provider, BrokenRunning([MODEL]), clock=clock)
    assert runner.run(MODEL, CASES[:1])[0].load_s is None


def test_load_time_does_not_need_a_gpu() -> None:
    """
    A machine without a GPU has no baseline, but the load time does not
    depend on one.

    :returns: Nothing. Passes when load_s is the warmup's time.
    :rtype: None
    """
    clock = StepClock()
    provider = SlowProvider(clock, [(1.0, 2.0), (0.5, 0.5)])
    hardware = FakeHardware(HardwareProfile((), 0))
    runner = make_runner(provider, FakeRuntime([MODEL]), hardware, clock=clock)
    assert runner.run(MODEL, CASES[:1])[0].load_s == 3.0


class InterruptingProvider(TimedProvider):
    """
    A provider that is interrupted by the user (Ctrl+C) on its first call.
    """

    def stream_chat(self, _request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Raise the interrupt.

        :param ChatRequest _request: Ignored.
        :returns: Never.
        :rtype: Iterator[ChatChunk]
        :raises KeyboardInterrupt: Always.
        """
        raise KeyboardInterrupt


def test_an_interrupt_still_releases_the_gpu_and_propagates() -> None:
    """
    Ctrl+C is not an `Exception`, but the GPU must be released all the
    same and the interrupt must reach the caller.

    :returns: Nothing. Passes when KeyboardInterrupt propagates and no
        model is running afterwards.
    :rtype: None
    """
    runtime = FakeRuntime([MODEL], [LOADED])
    runner = make_runner(InterruptingProvider(None), runtime)
    with pytest.raises(KeyboardInterrupt):
        runner.run(MODEL, CASES)
    assert runtime.running() == []


class CountingClock:
    """
    A clock that moves one second every time it is read.

    :ivar datetime now: The last time given.
    """

    def __init__(self) -> None:
        """
        Start at `NOW`.

        :returns: Nothing.
        :rtype: None
        """
        self.now = NOW

    def __call__(self) -> datetime:
        """
        Move one second and give the new time.

        :returns: The time.
        :rtype: datetime
        """
        self.now += timedelta(seconds=1)
        return self.now


class TwoTextProvider(TimedProvider):
    """
    A provider whose reply has two chunks with text before the final one.
    """

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and stream two text chunks, then the final one.

        :param ChatRequest request: The request.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        return iter(
            [
                ChatChunk("a", False),
                ChatChunk("b", False),
                ChatChunk("", True, Usage(1, 1), TIMINGS),
            ]
        )


def test_wall_ttft_stops_at_the_first_text_chunk() -> None:
    """
    With a clock that moves on every read, the wall time is one tick when
    the first text chunk stops it, and more if a later chunk did.

    :returns: Nothing. Passes when the wall time is exactly 1.0.
    :rtype: None
    """
    runner = make_runner(TwoTextProvider(TIMINGS), clock=CountingClock())
    assert runner.run(MODEL, CASES[:1])[0].wall_ttft_s == 1.0


def test_the_median_ignores_one_outlier() -> None:
    """
    The median of 10, 10 and 40 is 10: a mean (20) or a maximum would
    not be.

    :returns: Nothing. Passes when the generation speed is 10.
    :rtype: None
    """
    script = [
        timings(1.0, 1.0, 1.0),
        timings(10.0, 10.0, 1.0),
        timings(10.0, 10.0, 1.0),
        timings(40.0, 40.0, 1.0),
    ]
    runner = make_runner(ScriptedProvider(script), repeats=3)
    result = runner.run(MODEL, CASES[:1])[0]
    assert result.timings.gen_tps == 10.0
    assert result.timings.prompt_tps == 10.0


class BuildScriptProvider(TimedProvider):
    """
    A provider whose n-th reply carries the n-th server build.
    """

    def __init__(self, builds: list[str]) -> None:
        """
        Build the provider.

        :param list[str] builds: The fingerprint per call, in call order.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(TIMINGS)
        self._builds = builds

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and end with the next scripted build.

        :param ChatRequest request: The request.
        :returns: A text chunk, then the final chunk.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        build = self._builds[len(self.requests) - 1]
        return iter(
            [
                ChatChunk("x", False),
                ChatChunk(
                    "", True, Usage(1, 1), TIMINGS, server_fingerprint=build
                ),
            ]
        )


def test_the_server_build_of_the_last_repeat_is_recorded() -> None:
    """
    If the server was updated during a run, the build of the last measured
    request is the one stored, not the warmup's or the first repeat's.

    :returns: Nothing. Passes when the result holds the last build.
    :rtype: None
    """
    provider = BuildScriptProvider(["b1", "b2", "b3", "b4"])
    result = make_runner(provider, repeats=3).run(MODEL, CASES[:1])[0]
    assert result.server_build == "b4"


def test_a_model_without_a_cmd_still_has_its_preset() -> None:
    """
    The preset comes from the id, not from the cmd, so a model the config
    does not describe keeps it.

    :returns: Nothing. Passes when the preset is read and the fingerprint
        is unknown.
    :rtype: None
    """
    model_id = "m1:agent"
    runner = make_runner(
        runtime=FakeRuntime([model_id]), models=[ConfiguredModel("x", None)]
    )
    result = runner.run(model_id, CASES)[0]
    assert (result.preset, result.flags_fingerprint) == ("agent", "unknown")


class SilentProvider(TimedProvider):
    """
    A provider whose reply has no chunk at all.
    """

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Record the request and stream nothing.

        :param ChatRequest request: The request.
        :returns: An empty iterator.
        :rtype: Iterator[ChatChunk]
        """
        self.requests.append(request)
        return iter([])


def test_a_reply_with_no_chunks_leaves_every_measure_unknown() -> None:
    """
    No chunk means no timings, no build and no wall time, not an error.

    :returns: Nothing. Passes when each value is the unknown one.
    :rtype: None
    """
    result = make_runner(SilentProvider(None)).run(MODEL, CASES[:1])[0]
    assert result.timings == Timings(None, None, None)
    assert result.server_build == ""
    assert result.wall_ttft_s is None
