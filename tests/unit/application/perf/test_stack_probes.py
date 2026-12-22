"""Tests for the stack probes (fakes and a scripted clock, no real time).

No test uses the GPU, a port or the user's stack. The file is ordered
constants, classes, functions, then tests.
"""

from collections.abc import Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from crisol.application.perf.report import SWAP_MARK, SWAP_SUFFIXES
from crisol.application.perf.resource_probes import SittingBaseline
from crisol.application.perf.stack_probes import (
    DEFAULT_RUNS,
    SWAP_PROBES,
    GpuGuard,
    StackRuns,
    StackTools,
    probe_load,
    probe_speeds,
    probe_swap,
    probe_unload,
)
from crisol.domain.bench import BenchResult
from crisol.domain.chat import ChatRequest, ChatResult, Role, Timings
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.infrastructure.fakes.llm_provider import FakeLLMProvider
from crisol.infrastructure.fakes.runtime import FakeRuntime

MODEL = "model-a"
ONE_RUN = StackRuns(runs=1, warmup=0)
THREE_RUNS = StackRuns(runs=3, warmup=1)


class Clock:
    """
    A clock that only moves when a test advances it.

    :ivar float now: The current time in seconds.
    :ivar list[float] sleeps: Every wait asked for, in order.
    """

    def __init__(self) -> None:
        """
        Start at zero.

        :returns: Nothing.
        :rtype: None
        """
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        """
        Read the clock.

        :returns: The current time.
        :rtype: float
        """
        return self.now

    def sleep(self, seconds: float) -> None:
        """
        Wait by moving the clock, without waiting for real.

        :param float seconds: How long to wait.
        :returns: Nothing.
        :rtype: None
        """
        self.sleeps.append(seconds)
        self.now += seconds


class TimedProvider(FakeLLMProvider):
    """
    A fake provider whose chat takes the scripted time on the clock.

    :ivar list[str] models: The model of every chat, in order.
    :ivar list[ChatRequest] requests: Every request, in order.
    """

    def __init__(
        self, clock: Clock, delays: Sequence[float], unavailable: bool = False
    ) -> None:
        """
        Build the provider.

        :param Clock clock: Moved by each chat.
        :param Sequence[float] delays: Seconds of each chat, in order; the
            last one repeats.
        :param bool unavailable: True plays a server that is down.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(
            known_models=("model-a", "model-b"), unavailable=unavailable
        )
        self._clock = clock
        self._delays = tuple(delays)
        self.models: list[str] = []
        self.requests: list[ChatRequest] = []

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Answer after the scripted time.

        :param ChatRequest request: The request.
        :returns: The scripted reply.
        :rtype: ChatResult
        """
        position = min(len(self.models), len(self._delays) - 1)
        self.models.append(request.model)
        self.requests.append(request)
        self._clock.now += self._delays[position]
        return super().chat(request)


class TimedRuntime(FakeRuntime):
    """
    A fake runtime that records its calls and takes time to unload.

    :ivar list[str] calls: The calls made, in order.
    """

    def __init__(self, clock: Clock, unload_s: float = 0.0) -> None:
        """
        Build the runtime.

        :param Clock clock: Moved by each unload.
        :param float unload_s: Seconds one unload takes.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(available=("model-a", "model-b"))
        self._clock = clock
        self._unload_s = unload_s
        self.calls: list[str] = []

    def unload(self, model_id: str) -> None:
        """
        Unload one model after the scripted time.

        :param str model_id: The id to unload.
        :returns: Nothing.
        :rtype: None
        """
        self.calls.append(f"unload {model_id}")
        self._clock.now += self._unload_s
        super().unload(model_id)

    def unload_all(self) -> None:
        """
        Record that everything was unloaded.

        :returns: Nothing.
        :rtype: None
        """
        self.calls.append("unload_all")
        super().unload_all()


class UsedMemory:
    """
    A hardware detector whose used VRAM follows a script.

    :ivar int reads: How many times the hardware was read.
    """

    def __init__(self, used_mb: Sequence[int]) -> None:
        """
        Store the script.

        :param Sequence[int] used_mb: VRAM in use at each read; the last
            repeats. Empty means no GPU was found.
        :returns: Nothing.
        :rtype: None
        """
        self._used = tuple(used_mb)
        self.reads = 0

    def detect(self) -> HardwareProfile:
        """
        Describe the machine at this read.

        :returns: A profile with one GPU, or none when the script is empty.
        :rtype: HardwareProfile
        """
        if not self._used:
            return HardwareProfile((), 0)
        used = self._used[min(self.reads, len(self._used) - 1)]
        self.reads += 1
        gpu = GpuInfo(0, "Fake GPU", 16000, used, None, ())
        return HardwareProfile((gpu,), 0)


class RecordingHardware:
    """
    A detector that notes what the runtime had done at each read.

    :ivar list[tuple[str, ...]] seen: The runtime calls made so far, one
        snapshot per read.
    """

    def __init__(self, runtime: TimedRuntime, gpus: Sequence[int]) -> None:
        """
        Store the runtime to watch and the VRAM of each GPU.

        :param TimedRuntime runtime: The runtime whose calls are noted.
        :param Sequence[int] gpus: VRAM in use on GPU 0, GPU 1 and so on.
        :returns: Nothing.
        :rtype: None
        """
        self._runtime = runtime
        self._gpus = tuple(gpus)
        self.seen: list[tuple[str, ...]] = []

    def detect(self) -> HardwareProfile:
        """
        Note the runtime calls and describe the GPUs.

        :returns: A profile with one GPU per scripted value.
        :rtype: HardwareProfile
        """
        self.seen.append(tuple(self._runtime.calls))
        gpus = tuple(
            GpuInfo(index, "Fake GPU", 16000, used, None, ())
            for index, used in enumerate(self._gpus)
        )
        return HardwareProfile(gpus, 0)


def build_tools(
    clock: Clock,
    delays: Sequence[float] = (1.0,),
    used_mb: Sequence[int] = (0,),
    unload_s: float = 0.0,
    unavailable: bool = False,
) -> tuple[StackTools, TimedProvider, TimedRuntime]:
    """
    Wire the probes to the fakes.

    :param Clock clock: The clock shared by every fake.
    :param Sequence[float] delays: Seconds of each chat.
    :param Sequence[int] used_mb: VRAM in use at each hardware read.
    :param float unload_s: Seconds one unload takes.
    :param bool unavailable: True plays a server that is down.
    :returns: The tools, the provider and the runtime.
    :rtype: tuple[StackTools, TimedProvider, TimedRuntime]
    """
    provider = TimedProvider(clock, delays, unavailable)
    runtime = TimedRuntime(clock, unload_s)
    tools = StackTools(
        runtime=runtime,
        provider=provider,
        hardware=UsedMemory(used_mb),
        clock=clock,
        sleep=clock.sleep,
    )
    return tools, provider, runtime


def guarded_tools(
    gpus: Sequence[int],
) -> tuple[StackTools, TimedProvider, TimedRuntime, RecordingHardware]:
    """
    Wire the probes to a recording detector with the given GPUs.

    :param Sequence[int] gpus: VRAM in use on each GPU.
    :returns: The tools, the provider, the runtime and the detector.
    :rtype: tuple[StackTools, TimedProvider, TimedRuntime,
        RecordingHardware]
    """
    clock = Clock()
    tools, provider, runtime = build_tools(clock)
    hardware = RecordingHardware(runtime, gpus)
    return replace(tools, hardware=hardware), provider, runtime, hardware


def test_load_is_the_time_of_the_first_chat_after_an_unload() -> None:
    """
    Check that a load run unloads everything, then times one chat.

    :returns: None. A pass means the sample is the chat time and the
        runtime was emptied first.
    :rtype: None
    """
    clock = Clock()
    tools, provider, runtime = build_tools(clock, delays=(4.0,))
    summary = probe_load(tools, MODEL, runs=ONE_RUN)
    assert summary.probe == "stack.load"
    assert summary.median_s == 4.0
    assert summary.status == "ok"
    assert runtime.calls[-1] == "unload_all"
    assert provider.models == [MODEL]


def test_load_discards_the_warmup_and_reports_the_range() -> None:
    """
    Check that the warmup run is left out and N, min and max are kept.

    :returns: None. A pass means the 99 s warmup is not in the range.
    :rtype: None
    """
    clock = Clock()
    tools, _, _ = build_tools(clock, delays=(99.0, 3.0, 2.0, 5.0))
    summary = probe_load(tools, MODEL, runs=THREE_RUNS)
    assert (summary.n, summary.warmup) == (3, 1)
    assert (summary.min_s, summary.median_s, summary.max_s) == (2.0, 3.0, 5.0)


def test_load_says_the_page_cache_was_warm() -> None:
    """
    Check that the note labels the figure as a warm page cache.

    :returns: None. A pass means the note carries the label.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock())
    summary = probe_load(tools, MODEL, runs=ONE_RUN)
    assert "warm page cache" in summary.note


def test_load_is_refused_when_other_programs_hold_gpu_memory() -> None:
    """
    Check that foreign GPU memory over the limit refuses the probe.

    :returns: None. A pass means status refused, a note with the MiB and no
        request sent.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock(), used_mb=(2000,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=0.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "refused"
    assert "2000" in summary.note
    assert provider.models == []


def test_the_limit_is_inclusive() -> None:
    """
    Check that memory exactly at the limit does not refuse.

    :returns: None. A pass means the probe runs at 300 MiB with limit 300.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock(), used_mb=(300,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=0.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "ok"


def test_a_short_wait_lets_foreign_memory_settle() -> None:
    """
    Check that the probe waits and runs when the memory drops in time.

    :returns: None. A pass means two waits of the poll time, then status ok.
    :rtype: None
    """
    clock = Clock()
    tools, _, _ = build_tools(clock, used_mb=(2000, 1000, 100))
    guard = GpuGuard(max_foreign_mb=300, settle_s=10.0, poll_s=2.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "ok"
    assert clock.sleeps == [2.0, 2.0]


def test_the_wait_ends_at_the_settle_time() -> None:
    """
    Check that memory that never settles refuses after the settle time.

    :returns: None. A pass means refused, and the waits add up to no more
        than the settle time.
    :rtype: None
    """
    clock = Clock()
    tools, _, _ = build_tools(clock, used_mb=(2000,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=5.0, poll_s=2.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "refused"
    assert sum(clock.sleeps) <= 5.0


def test_a_machine_without_a_gpu_is_not_refused() -> None:
    """
    Check that no GPU reading cannot refuse the probe.

    :returns: None. A pass means the probe runs and says it was not judged.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock(), used_mb=())
    summary = probe_load(tools, MODEL, runs=ONE_RUN)
    assert summary.status == "ok"
    assert "no GPU" in summary.note


def test_a_server_that_is_down_gives_a_failed_summary() -> None:
    """
    Check that a provider error becomes status failed with its message.

    :returns: None. A pass means no exception and a note with the cause.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock(), unavailable=True)
    summary = probe_load(tools, MODEL, runs=ONE_RUN)
    assert summary.status == "failed"
    assert str(ProviderUnavailable("the fake provider is unavailable")) in (
        summary.note
    )


def test_unload_times_only_the_unload_call() -> None:
    """
    Check that the model is loaded untimed and the unload is timed.

    :returns: None. A pass means the sample is the 0.5 s unload, not the
        4 s chat that loaded the model.
    :rtype: None
    """
    clock = Clock()
    tools, provider, runtime = build_tools(clock, delays=(4.0,), unload_s=0.5)
    summary = probe_unload(tools, MODEL, runs=ONE_RUN)
    assert summary.probe == "stack.unload"
    assert summary.median_s == 0.5
    assert provider.models == [MODEL]
    assert runtime.calls[-1] == f"unload {MODEL}"


def test_unload_repeats_with_a_warmup_and_a_load_each_run() -> None:
    """
    Check that every run, warmup included, loads the model first.

    :returns: None. A pass means 4 chats and 4 unloads for 3 runs plus 1
        warmup, and N is 3.
    :rtype: None
    """
    tools, provider, runtime = build_tools(Clock(), unload_s=0.5)
    summary = probe_unload(tools, MODEL, runs=THREE_RUNS)
    assert summary.n == 3
    assert len(provider.models) == 4
    assert runtime.calls.count(f"unload {MODEL}") == 4


def test_unload_is_refused_when_other_programs_hold_gpu_memory() -> None:
    """
    Check that the unload probe refuses like the load probe.

    :returns: None. A pass means status refused and no chat sent.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock(), used_mb=(2000,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=0.0)
    summary = probe_unload(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "refused"
    assert provider.models == []


def test_swap_records_the_first_and_the_second_call_apart() -> None:
    """
    Check that the swap gives two summaries, first call and second call.

    :returns: None. A pass means the first call after the swap is the slow
        one (4 s) and the second the fast one (0.5 s).
    :rtype: None
    """
    clock = Clock()
    delays = (1.0, 4.0, 0.5)
    tools, provider, _ = build_tools(clock, delays=delays)
    first, second = probe_swap(tools, "model-a", "model-b", runs=ONE_RUN)
    assert (first.probe, second.probe) == (
        "stack.swap.first",
        "stack.swap.second",
    )
    assert (first.median_s, second.median_s) == (4.0, 0.5)
    assert provider.models == ["model-a", "model-b", "model-b"]


def test_swap_loads_the_first_model_untimed_before_each_run() -> None:
    """
    Check that each run goes back to the first model before the swap.

    :returns: None. A pass means 3 runs plus 1 warmup send a chat to the
        first model before each swap, and N is 3.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock())
    first, second = probe_swap(tools, "model-a", "model-b", runs=THREE_RUNS)
    assert (first.n, second.n) == (3, 3)
    assert provider.models == ["model-a", "model-b", "model-b"] * 4


def test_swap_summaries_are_labelled_warm_page_cache() -> None:
    """
    Check that both swap summaries carry the page cache label.

    :returns: None. A pass means the label is in both notes.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock())
    first, second = probe_swap(tools, "model-a", "model-b", runs=ONE_RUN)
    assert "warm page cache" in first.note
    assert "warm page cache" in second.note


def test_swap_is_refused_when_other_programs_hold_gpu_memory() -> None:
    """
    Check that both swap summaries are refused and nothing is sent.

    :returns: None. A pass means two refused summaries and no chat.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock(), used_mb=(2000,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=0.0)
    summaries = probe_swap(tools, "model-a", "model-b", guard, ONE_RUN)
    assert [s.status for s in summaries] == ["refused", "refused"]
    assert provider.models == []


def bench_result(
    gen_tps: float | None = 50.0,
    wall_ttft_s: float | None = 0.25,
    repeats: int = 3,
    spread: float | None = 4.0,
) -> BenchResult:
    """
    Build a bench result with the speeds a test needs.

    :param float | None gen_tps: Generation speed in tokens per second.
    :param float | None wall_ttft_s: Wall seconds to the first text.
    :param int repeats: How many repeats the result summarizes.
    :param float | None spread: Spread of the generation speed in percent.
    :returns: The result.
    :rtype: BenchResult
    """
    return BenchResult(
        model=MODEL,
        case="short",
        timings=Timings(100.0, gen_tps, timedelta(milliseconds=30)),
        vram_after_case_mb=None,
        flags_fingerprint="abc",
        at=datetime(2026, 1, 1, tzinfo=UTC),
        repeats=repeats,
        gen_spread_pct=spread,
        wall_ttft_s=wall_ttft_s,
    )


def test_first_token_is_the_wall_time_of_the_bench_result() -> None:
    """
    Check that the first token summary reads wall_ttft_s, not prompt_ms.

    :returns: None. A pass means 0.25 s with N equal to the repeats.
    :rtype: None
    """
    first, _ = probe_speeds(bench_result())
    assert first.probe == "stack.first_token"
    assert (first.min_s, first.median_s, first.max_s) == (0.25, 0.25, 0.25)
    assert (first.n, first.status) == (3, "ok")


def test_tokens_per_second_is_read_back_as_seconds_per_token() -> None:
    """
    Check that 50 tokens/s becomes 0.02 s per token, with the speed noted.

    :returns: None. A pass means the median is 1/50 and the note has 50
        and the spread.
    :rtype: None
    """
    _, speed = probe_speeds(bench_result(gen_tps=50.0))
    assert speed.probe == "stack.tokens_per_s"
    assert speed.median_s == 1 / 50.0
    assert "50" in speed.note
    assert "4" in speed.note


def test_a_result_without_speeds_gives_partial_summaries() -> None:
    """
    Check that missing speeds give failed summaries with a reason.

    :returns: None. A pass means both are failed and say what is missing.
    :rtype: None
    """
    first, speed = probe_speeds(bench_result(None, None))
    assert (first.status, speed.status) == ("failed", "failed")
    assert "wall_ttft_s" in first.note
    assert "gen_tps" in speed.note


def test_a_zero_speed_is_not_divided() -> None:
    """
    Check that a generation speed of zero is reported as failed.

    :returns: None. A pass means no ZeroDivisionError and status failed.
    :rtype: None
    """
    _, speed = probe_speeds(bench_result(gen_tps=0.0))
    assert speed.status == "failed"


def test_swap_probe_names_are_the_ones_the_report_groups() -> None:
    """
    Check that the report would put the swap rows in the swap table.

    :returns: None. A pass means both names contain the report's swap
        mark and end with one of its suffixes, first then second.
    :rtype: None
    """
    names = [probe.name for probe in SWAP_PROBES]
    assert all(SWAP_MARK in name for name in names)
    first, second = names
    assert first.endswith(SWAP_SUFFIXES[0])
    assert second.endswith(SWAP_SUFFIXES[1])


def test_one_mib_over_the_limit_is_refused() -> None:
    """
    :returns: None. A pass means 301 MiB with limit 300 and no wait is
        refused, the note names 301 and no chat was sent.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock(), used_mb=(301,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=0.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "refused"
    assert "301" in summary.note
    assert provider.models == []


def test_the_wait_polls_until_the_settle_time_is_used_up() -> None:
    """
    :returns: None. A pass means with a settle time of 4 s and a poll of
        2 s memory that never drops is waited for twice (4 s in all) and
        then refused, not one poll early or late.
    :rtype: None
    """
    clock = Clock()
    tools, _, _ = build_tools(clock, used_mb=(2000,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=4.0, poll_s=2.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "refused"
    assert clock.sleeps == [2.0, 2.0]


def test_everything_is_unloaded_before_the_gpu_is_read() -> None:
    """
    :returns: None. A pass means the runtime had been emptied when the
        first VRAM reading was taken, so a model of ours is not blamed.
    :rtype: None
    """
    tools, _, _, hardware = guarded_tools((0,))
    probe_unload(tools, MODEL, runs=ONE_RUN)
    assert hardware.seen[0] == ("unload_all",)


def test_a_refused_probe_only_unloads_everything_once() -> None:
    """
    :returns: None. A pass means a refusal leaves exactly the one
        `unload_all` of the check in the runtime calls.
    :rtype: None
    """
    tools, _, runtime, _ = guarded_tools((2000,))
    guard = GpuGuard(settle_s=0.0)
    probe_unload(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert runtime.calls == ["unload_all"]


def test_only_the_first_gpu_is_judged() -> None:
    """
    :returns: None. A pass means a busy second GPU does not refuse the
        probe and a busy first one does.
    :rtype: None
    """
    guard = GpuGuard(settle_s=0.0)
    tools, _, _, _ = guarded_tools((0, 5000))
    assert probe_load(tools, MODEL, guard, ONE_RUN).status == "ok"
    tools, _, _, _ = guarded_tools((5000, 0))
    assert probe_load(tools, MODEL, guard, ONE_RUN).status == "refused"


def test_zero_runs_and_a_negative_warmup_are_refused() -> None:
    """
    :returns: None. A pass means ValueError naming runs, and another
        naming warmup, before anything is timed.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock())
    with pytest.raises(ValueError, match="runs"):
        probe_load(tools, MODEL, runs=StackRuns(runs=0, warmup=0))
    with pytest.raises(ValueError, match="warmup"):
        probe_load(tools, MODEL, runs=StackRuns(runs=1, warmup=-1))
    assert provider.models == []


def test_a_zero_wall_time_to_the_first_token_is_a_figure() -> None:
    """
    :returns: None. A pass means 0.0 s is kept as ok and is not taken
        for a missing value.
    :rtype: None
    """
    first, _ = probe_speeds(bench_result(wall_ttft_s=0.0))
    assert first.status == "ok"
    assert first.median_s == 0.0


def test_a_load_run_unloads_everything_inside_each_cycle() -> None:
    """
    :returns: None. A pass means one `unload_all` for the check plus one
        per run, warmup included: 1 + 4.
    :rtype: None
    """
    tools, _, runtime = build_tools(Clock())
    probe_load(tools, MODEL, runs=THREE_RUNS)
    assert runtime.calls.count("unload_all") == 5


def test_the_defaults_are_the_documented_ones() -> None:
    """
    :returns: None. A pass means 300 MiB, a 10 s wait polled every 2 s,
        and 3 runs after 1 warmup.
    :rtype: None
    """
    assert GpuGuard() == GpuGuard(300, 10.0, 2.0, 300, None)
    assert StackRuns(3, 1) == DEFAULT_RUNS


def sitting_guard(baseline: SittingBaseline) -> GpuGuard:
    """
    Build a guard with the 1000 MiB ceiling, no wait and a baseline.

    :param SittingBaseline baseline: The holder shared by the probes.
    :returns: The guard.
    :rtype: GpuGuard
    """
    return GpuGuard(max_foreign_mb=1000, settle_s=0.0, baseline=baseline)


def test_the_first_reading_becomes_the_sitting_baseline() -> None:
    """
    :returns: None. A pass means the first reading within the limit is
        recorded and a later reading does not replace it.
    :rtype: None
    """
    baseline = SittingBaseline()
    guard = sitting_guard(baseline)
    tools, _, _ = build_tools(Clock(), used_mb=(200, 250))
    probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert baseline.mb == 200


def test_a_refused_first_reading_is_not_the_baseline() -> None:
    """
    :returns: None. A pass means a reading over the limit leaves the
        baseline empty.
    :rtype: None
    """
    baseline = SittingBaseline()
    tools, _, _ = build_tools(Clock(), used_mb=(2000,))
    probe_load(tools, MODEL, guard=sitting_guard(baseline), runs=ONE_RUN)
    assert baseline.mb is None


def test_memory_grabbed_after_the_start_refuses_a_later_probe() -> None:
    """
    :returns: None. A pass means 600 MiB, under the 1000 ceiling but 400
        over a 200 baseline, refuses and the note gives 600, 200 and the
        500 limit.
    :rtype: None
    """
    baseline = SittingBaseline(200)
    tools, provider, _ = build_tools(Clock(), used_mb=(600,))
    summary = probe_load(
        tools, MODEL, guard=sitting_guard(baseline), runs=ONE_RUN
    )
    assert summary.status == "refused"
    for number in ("600", "200", "500"):
        assert number in summary.note
    assert provider.models == []


def test_the_baseline_limit_is_inclusive() -> None:
    """
    :returns: None. A pass means baseline plus margin (500) still runs.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock(), used_mb=(500,))
    summary = probe_load(
        tools,
        MODEL,
        guard=sitting_guard(SittingBaseline(200)),
        runs=ONE_RUN,
    )
    assert summary.status == "ok"


def test_the_absolute_ceiling_still_applies_to_a_high_baseline() -> None:
    """
    :returns: None. A pass means a 900 baseline never lifts the limit
        above 1000, so 1100 refuses.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock(), used_mb=(1100,))
    summary = probe_load(
        tools,
        MODEL,
        guard=sitting_guard(SittingBaseline(900)),
        runs=ONE_RUN,
    )
    assert summary.status == "refused"


def test_the_limit_is_the_smaller_of_ceiling_and_baseline_plus_margin() -> (
    None
):
    """
    :returns: None. A pass means 500 with a 200 baseline, 1000 with a high
        one and the plain ceiling without a reading.
    :rtype: None
    """
    low = sitting_guard(SittingBaseline(200))
    high = sitting_guard(SittingBaseline(900))
    assert low.limit_mb() == 500
    assert high.limit_mb() == 1000
    assert sitting_guard(SittingBaseline()).limit_mb() == 1000
    assert GpuGuard().limit_mb() == 300


def test_the_tiny_chat_asks_for_eight_tokens_at_temperature_zero() -> None:
    """
    :returns: None. A pass means the request that times a load is short
        and deterministic.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock())
    probe_load(tools, MODEL, runs=ONE_RUN)
    options = provider.requests[0].options
    assert options.max_tokens == 8
    assert options.temperature == 0.0


def test_the_speed_notes_name_the_figures_and_the_case() -> None:
    """
    :returns: None. A pass means the first token note says the repeats and
        the case, and the speed note says the speed, spread, repeats and
        case, each in its place.
    :rtype: None
    """
    first, speed = probe_speeds(bench_result())
    assert first.note == "median of 3 bench repeats, case short"
    assert speed.note == (
        "gen_tps 50, spread 4.0%, median of 3 bench repeats, case short"
    )


def test_a_result_without_speeds_says_exactly_what_is_missing() -> None:
    """
    :returns: None. A pass means each failed note is the one sentence
        that names the missing field.
    :rtype: None
    """
    first, speed = probe_speeds(bench_result(None, None))
    assert first.note == "the bench result has no wall_ttft_s"
    assert speed.note == "the bench result has no gen_tps"


def test_a_bench_figure_keeps_no_warmup() -> None:
    """
    :returns: None. A pass means the summaries of one bench result say no
        run was discarded.
    :rtype: None
    """
    first, speed = probe_speeds(bench_result())
    assert (first.warmup, speed.warmup) == (0, 0)


def test_the_refusals_of_bad_counts_say_what_to_change() -> None:
    """
    :returns: None. A pass means each error is the whole sentence.
    :rtype: None
    """
    tools, _, _ = build_tools(Clock())
    with pytest.raises(ValueError, match=r"^runs must be at least 1$"):
        probe_load(tools, MODEL, runs=StackRuns(runs=0, warmup=0))
    with pytest.raises(ValueError, match=r"^warmup must be zero or greater$"):
        probe_load(tools, MODEL, runs=StackRuns(runs=1, warmup=-1))


def test_the_wait_counts_from_the_moment_it_began() -> None:
    """
    :returns: None. A pass means a clock that already reads 100 s waits
        the same two polls as one that starts at zero, because only the
        time since the start counts.
    :rtype: None
    """
    clock = Clock()
    clock.now = 100.0
    tools, _, _ = build_tools(clock, used_mb=(2000,))
    guard = GpuGuard(max_foreign_mb=300, settle_s=5.0, poll_s=2.0)
    summary = probe_load(tools, MODEL, guard=guard, runs=ONE_RUN)
    assert summary.status == "refused"
    assert clock.sleeps == [2.0, 2.0]


def test_the_tiny_chat_is_a_user_message_with_the_prompt() -> None:
    """
    :returns: None. A pass means the request that times a load has one
        message, written by the user.
    :rtype: None
    """
    tools, provider, _ = build_tools(Clock())
    probe_load(tools, MODEL, runs=ONE_RUN)
    (message,) = provider.requests[0].messages
    assert message.role == Role.USER
