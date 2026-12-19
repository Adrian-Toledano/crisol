"""Tests for the bench runner, on fakes and small stubs.

The runner never asserts on generated text, only on what it measures and
on what it leaves behind (the GPU is released).

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Iterator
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


def make_runner(
    provider: TimedProvider | None = None,
    runtime: FakeRuntime | None = None,
    hardware: FakeHardware | None = None,
    models: list[ConfiguredModel] | None = None,
    think: bool | None = None,
) -> BenchRunner:
    """
    Build a runner over fakes.

    :param TimedProvider | None provider: The provider, or a default.
    :param FakeRuntime | None runtime: The runtime, or one with MODEL up.
    :param FakeHardware | None hardware: The detector, or one GPU.
    :param list[ConfiguredModel] | None models: The config, or one model
        with a cmd.
    :param bool | None think: The thinking switch, None for the default.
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
        think=think,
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
    assert provider.requests == [
        ChatRequest(
            MODEL,
            (Message(Role.USER, "Hi."),),
            GenerationOptions(max_tokens=32),
        ),
        ChatRequest(
            MODEL,
            (Message(Role.USER, "Long text."),),
            GenerationOptions(max_tokens=64),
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


def test_vram_is_read_from_the_first_gpu_only() -> None:
    """
    With two GPUs of different use, the reading is gpus[0], in MiB.

    :returns: Nothing. Passes when peak_vram_mb is the first GPU's value.
    :rtype: None
    """
    second = GpuInfo(1, "gpu", 8192, 7000, None, ())
    hardware = FakeHardware(HardwareProfile((GPU, second), 0))
    results = make_runner(hardware=hardware).run(MODEL, CASES)
    assert [result.peak_vram_mb for result in results] == [5000, 5000]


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
