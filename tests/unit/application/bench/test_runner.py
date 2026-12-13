"""Tests for the bench runner, on fakes and small stubs.

The runner never asserts on generated text, only on what it measures and
on what it leaves behind (the GPU is released).

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

from crisol.application.bench.runner import (
    UNKNOWN_FINGERPRINT,
    BenchRunner,
    fingerprint_of,
)
from crisol.domain.bench import BenchCase, BenchResult
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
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
from crisol.domain.ports import ModelRuntime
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
        self, timings: Timings | None, fail_from: int | None = None
    ) -> None:
        """
        Build the provider.

        :param Timings | None timings: Timings of the final chunk.
        :param int | None fail_from: The zero-based call from which every
            call raises ProviderUnavailable. None means never.
        :returns: Nothing.
        :rtype: None
        """
        self._timings = timings
        self._fail_from = fail_from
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
                ChatChunk("", True, Usage(1, 1), self._timings),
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


def make_runner(
    provider: TimedProvider | None = None,
    runtime: FakeRuntime | None = None,
    hardware: FakeHardware | None = None,
    models: list[ConfiguredModel] | None = None,
) -> BenchRunner:
    """
    Build a runner over fakes.

    :param TimedProvider | None provider: The provider, or a default.
    :param FakeRuntime | None runtime: The runtime, or one with MODEL up.
    :param FakeHardware | None hardware: The detector, or one GPU.
    :param list[ConfiguredModel] | None models: The config, or one model
        with a cmd.
    :returns: The runner, with a fixed clock.
    :rtype: BenchRunner
    """
    runtime = runtime or FakeRuntime([MODEL], [LOADED])
    config = models or [ConfiguredModel(MODEL, None, "server --x 1")]
    return BenchRunner(
        provider or TimedProvider(TIMINGS),
        runtime,
        hardware or FakeHardware(HardwareProfile((GPU,), 0)),
        FakeModelConfigSource(config),
        lambda: NOW,
    )


def test_one_result_per_case_in_order() -> None:
    """
    The runner returns one result per case, named after it.

    :returns: Nothing. Passes when the case names match the input order.
    :rtype: None
    """
    results = make_runner().run(MODEL, CASES)
    assert [result.case for result in results] == ["short", "long"]
    assert {result.model for result in results} == {MODEL}


def test_each_case_is_sent_as_a_user_message_with_its_limit() -> None:
    """
    The request carries the prompt as the only message and the case limit.

    :returns: Nothing. Passes when both requests match their cases.
    :rtype: None
    """
    provider = TimedProvider(TIMINGS)
    make_runner(provider).run(MODEL, CASES)
    sent = [
        (r.model, r.messages[0].content, r.options.max_tokens)
        for r in provider.requests
    ]
    assert sent == [(MODEL, "Hi.", 32), (MODEL, "Long text.", 64)]
    assert all(len(r.messages) == 1 for r in provider.requests)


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
    runner = make_runner(TimedProvider(TIMINGS, fail_from=1))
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


def test_the_clock_stamps_each_result() -> None:
    """
    `at` comes from the injected clock.

    :returns: Nothing. Passes when it equals the fixed time.
    :rtype: None
    """
    assert make_runner().run(MODEL, CASES)[0].at == NOW


def test_peak_vram_is_the_first_gpu_used_memory() -> None:
    """
    VRAM is read from gpus[0], in MiB.

    :returns: Nothing. Passes when it equals the GPU's vram_used_mb.
    :rtype: None
    """
    assert make_runner().run(MODEL, CASES)[0].peak_vram_mb == 5000


def test_no_gpu_gives_no_vram() -> None:
    """
    A machine without a GPU gives None, not an error.

    :returns: Nothing. Passes when peak_vram_mb is None.
    :rtype: None
    """
    runner = make_runner(hardware=FakeHardware(HardwareProfile((), 0)))
    assert runner.run(MODEL, CASES)[0].peak_vram_mb is None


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
    assert runner.run(MODEL, CASES)[-1].peak_vram_mb == 5000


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
        assert result.flags_fingerprint == UNKNOWN_FINGERPRINT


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


def test_fingerprint_changes_with_the_command_not_with_spacing() -> None:
    """
    Another flag changes the fingerprint; only whitespace does not.

    :returns: Nothing. Passes when the three comparisons hold.
    :rtype: None
    """
    base = fingerprint_of("server --a 1\n--b 2")
    assert base == fingerprint_of("server  --a 1 --b 2\n")
    assert base != fingerprint_of("server --a 1 --b 3")
    assert len(base) == 12
