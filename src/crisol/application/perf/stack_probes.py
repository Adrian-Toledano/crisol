"""Time the model stack: load, unload, swap and the bench speeds.

The probes talk to the engine only through ports. A load is the first
chat request after everything was unloaded: llama-swap loads a model on
demand, so there is no separate load call. A probe that needs the GPU
refuses, with status `refused` and a note, when other programs hold GPU
memory (plan, Phase 10 DoD); a short wait lets that memory settle first.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.application.perf.resource_probes import (
    SITTING_MARGIN_MB,
    SittingBaseline,
    limit_text,
    record_baseline,
    sitting_limit_mb,
    vram_used_mb,
)
from crisol.application.perf.stats import empty_summary, summarize
from crisol.application.perf.timer import time_once
from crisol.domain.bench import BenchResult
from crisol.domain.chat import (
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
)
from crisol.domain.errors import ProviderError
from crisol.domain.perf import (
    PerfProbe,
    PerfSample,
    PerfSummary,
    ProbeGroup,
    ProbeStatus,
)
from crisol.domain.ports import HardwareDetector, LLMProvider, ModelRuntime

Clock = Callable[[], float]
Sleep = Callable[[float], None]
Cycle = Callable[[], tuple[PerfSample, ...]]

LOAD_PROBE = PerfProbe("stack.load", ProbeGroup.STACK, needs_gpu=True)
UNLOAD_PROBE = PerfProbe("stack.unload", ProbeGroup.STACK, needs_gpu=True)
FIRST_TOKEN_PROBE = PerfProbe(
    "stack.first_token", ProbeGroup.STACK, needs_gpu=True
)
SPEED_PROBE = PerfProbe("stack.tokens_per_s", ProbeGroup.STACK, needs_gpu=True)
SWAP_PROBES = (
    PerfProbe("stack.swap.first", ProbeGroup.STACK, needs_gpu=True),
    PerfProbe("stack.swap.second", ProbeGroup.STACK, needs_gpu=True),
)
TINY_PROMPT = "Reply with one word."
TINY_TOKENS = 8
WARM_CACHE_NOTE = "warm page cache"
NO_GPU_NOTE = "no GPU found, foreign GPU memory not judged"


@dataclass(frozen=True, slots=True)
class StackTools:
    """
    What the stack probes need.

    :ivar ModelRuntime runtime: The inference engine.
    :ivar LLMProvider provider: Answers the tiny chat request.
    :ivar HardwareDetector hardware: Reads the VRAM in use.
    :ivar Clock clock: A monotonic clock in seconds.
    :ivar Sleep sleep: Waits that many seconds.
    """

    runtime: ModelRuntime
    provider: LLMProvider
    hardware: HardwareDetector
    clock: Clock
    sleep: Sleep


@dataclass(frozen=True, slots=True)
class GpuGuard:
    """
    When a GPU probe refuses to run.

    :ivar int max_foreign_mb: Largest VRAM in MiB that other programs may
        hold. The default is the 300 MiB of the tuning limit
        (`abort_if_foreign_gpu_mb_over`).
    :ivar float settle_s: How long to wait for that memory to drop, in
        seconds, zero or greater.
    :ivar float poll_s: Seconds between two reads while waiting, above 0.
    :ivar int margin_mb: MiB other programs may take above the sitting
        baseline, zero or greater.
    :ivar SittingBaseline | None baseline: The holder of the first
        reading of the sitting, shared by its probes; None judges only
        by `max_foreign_mb`.
    """

    max_foreign_mb: int = 300
    settle_s: float = 10.0
    poll_s: float = 2.0
    margin_mb: int = SITTING_MARGIN_MB
    baseline: SittingBaseline | None = None

    def limit_mb(self) -> int:
        """
        Give the foreign memory a probe may see now.

        :returns: `max_foreign_mb`, or the baseline plus the margin when
            that is lower.
        :rtype: int
        """
        return sitting_limit_mb(
            self.max_foreign_mb, self.margin_mb, self.baseline
        )


@dataclass(frozen=True, slots=True)
class StackRuns:
    """
    How often a stack probe repeats.

    :ivar int runs: Measured runs, 1 or greater. The spike found a swap
        takes 1.5 to 4.5 s, so 3 is cheap.
    :ivar int warmup: Runs discarded first, zero or greater.
    """

    runs: int = 3
    warmup: int = 1


DEFAULT_GUARD = GpuGuard()
DEFAULT_RUNS = StackRuns()


def probe_load(
    tools: StackTools,
    model: str,
    guard: GpuGuard = DEFAULT_GUARD,
    runs: StackRuns = DEFAULT_RUNS,
) -> PerfSummary:
    """
    Time loading a model: one tiny chat request with nothing loaded.

    :param StackTools tools: The runtime, provider, hardware and clock.
    :param str model: The runtime model id to load.
    :param GpuGuard guard: When to refuse.
    :param StackRuns runs: How often to repeat.
    :returns: The summary of `stack.load`; status `refused` when other
        programs hold GPU memory, `failed` when the engine errors.
    :rtype: PerfSummary
    """

    def cycle() -> tuple[PerfSample, ...]:
        tools.runtime.unload_all()
        return (time_once(lambda: tiny_chat(tools, model), tools.clock),)

    return run_guarded(tools, (LOAD_PROBE,), guard, runs, cycle)[0]


def probe_unload(
    tools: StackTools,
    model: str,
    guard: GpuGuard = DEFAULT_GUARD,
    runs: StackRuns = DEFAULT_RUNS,
) -> PerfSummary:
    """
    Time unloading a model: each run loads it untimed, then times the unload.

    :param StackTools tools: The runtime, provider, hardware and clock.
    :param str model: The runtime model id to load and unload.
    :param GpuGuard guard: When to refuse.
    :param StackRuns runs: How often to repeat.
    :returns: The summary of `stack.unload`; status `refused` when other
        programs hold GPU memory, `failed` when the engine errors.
    :rtype: PerfSummary
    """

    def cycle() -> tuple[PerfSample, ...]:
        tiny_chat(tools, model)
        sample = time_once(lambda: tools.runtime.unload(model), tools.clock)
        return (sample,)

    return run_guarded(tools, (UNLOAD_PROBE,), guard, runs, cycle)[0]


def probe_swap(
    tools: StackTools,
    model_from: str,
    model_to: str,
    guard: GpuGuard = DEFAULT_GUARD,
    runs: StackRuns = DEFAULT_RUNS,
) -> tuple[PerfSummary, PerfSummary]:
    """
    Time a swap between two models, the first and second call apart.

    Each run sends an untimed chat to `model_from`, then times two chat
    requests to `model_to`: the first pays the swap, the second does not.

    :param StackTools tools: The runtime, provider, hardware and clock.
    :param str model_from: The model that is loaded before the swap.
    :param str model_to: The model swapped in.
    :param GpuGuard guard: When to refuse.
    :param StackRuns runs: How often to repeat.
    :returns: The summaries of `stack.swap.first` and `stack.swap.second`.
    :rtype: tuple[PerfSummary, PerfSummary]
    """

    def call() -> None:
        tiny_chat(tools, model_to)

    def cycle() -> tuple[PerfSample, ...]:
        tiny_chat(tools, model_from)
        first = time_once(call, tools.clock)
        return (first, time_once(call, tools.clock))

    first, second = run_guarded(tools, SWAP_PROBES, guard, runs, cycle)
    return (first, second)


def probe_speeds(result: BenchResult) -> tuple[PerfSummary, PerfSummary]:
    """
    Read the first token and the speed back from a bench runner result.

    Nothing is run here: the bench runner measured them, with its repeats.
    The first token is the wall time (`wall_ttft_s`), not the server's
    `prompt_ms`. The speed is stored as seconds per generated token
    (1 / `gen_tps`) because a summary holds seconds; the note keeps the
    tokens per second and the spread. Both are the median of the repeats,
    so min, median and max are equal and N is the number of repeats.

    :param BenchResult result: One case of a bench run.
    :returns: The summaries of `stack.first_token` and
        `stack.tokens_per_s`; `failed` with a note when the result lacks
        the figure.
    :rtype: tuple[PerfSummary, PerfSummary]
    """
    return (first_token_summary(result), speed_summary(result))


def first_token_summary(result: BenchResult) -> PerfSummary:
    """
    Summarize the wall time to the first token of a bench result.

    :param BenchResult result: One case of a bench run.
    :returns: The summary, or a failed one when `wall_ttft_s` is None.
    :rtype: PerfSummary
    """
    seconds = result.wall_ttft_s
    if seconds is None:
        return failed(FIRST_TOKEN_PROBE, "the bench result has no wall_ttft_s")
    note = f"median of {result.repeats} bench repeats, case {result.case}"
    return repeated(FIRST_TOKEN_PROBE, seconds, result.repeats, note)


def speed_summary(result: BenchResult) -> PerfSummary:
    """
    Summarize the generation speed of a bench result.

    :param BenchResult result: One case of a bench run.
    :returns: The summary in seconds per token, or a failed one when
        `gen_tps` is None or zero.
    :rtype: PerfSummary
    """
    speed = result.timings.gen_tps
    if not speed:
        return failed(SPEED_PROBE, "the bench result has no gen_tps")
    note = (
        f"gen_tps {speed:g}, spread {result.gen_spread_pct}%, median of "
        f"{result.repeats} bench repeats, case {result.case}"
    )
    return repeated(SPEED_PROBE, 1 / speed, result.repeats, note)


def repeated(
    probe: PerfProbe, seconds: float, repeats: int, note: str
) -> PerfSummary:
    """
    Summarize one median figure that stands for several repeats.

    :param PerfProbe probe: The probe.
    :param float seconds: The median figure.
    :param int repeats: How many repeats it summarizes.
    :param str note: Free text.
    :returns: The summary with n equal to `repeats`; min, median and max
        are equal, so a compare reads it as not comparable.
    :rtype: PerfSummary
    """
    samples = [PerfSample(seconds)] * repeats
    return summarize(probe, samples, 0, note=note)


def run_guarded(
    tools: StackTools,
    probes: tuple[PerfProbe, ...],
    guard: GpuGuard,
    runs: StackRuns,
    cycle: Cycle,
) -> tuple[PerfSummary, ...]:
    """
    Check the GPU, repeat the cycle and summarize one probe per sample.

    :param StackTools tools: The engine and clock.
    :param tuple[PerfProbe, ...] probes: One probe per sample of a cycle.
    :param GpuGuard guard: When to refuse.
    :param StackRuns runs: How often to repeat.
    :param Cycle cycle: Sets up untimed, then returns one sample per probe.
    :returns: One summary per probe.
    :rtype: tuple[PerfSummary, ...]
    """
    try:
        foreign = check_foreign_use(tools, guard)
        if isinstance(foreign, str):
            return tuple(refused(p, foreign) for p in probes)
        rows = collect(cycle, runs)
    except ProviderError as error:
        return tuple(failed(p, str(error)) for p in probes)
    note = WARM_CACHE_NOTE
    if foreign is None:
        note = f"{note}; {NO_GPU_NOTE}"
    return tuple(
        summarize(probe, [row[i] for row in rows], runs.warmup, note=note)
        for i, probe in enumerate(probes)
    )


def check_foreign_use(tools: StackTools, guard: GpuGuard) -> int | str | None:
    """
    Unload everything, wait for the VRAM to settle and judge it.

    :param StackTools tools: The engine, hardware and clock.
    :param GpuGuard guard: The limit and the wait.
    :returns: The refusal note when the use stays over the limit, the MiB
        in use when it is within it, or None when no GPU was found.
    :rtype: int | str | None
    :raises ProviderError: If the engine cannot be asked.
    """
    tools.runtime.unload_all()
    started = tools.clock()
    used = vram_used_mb(tools.hardware)
    limit = guard.limit_mb()
    while used is not None and used > limit:
        if tools.clock() - started + guard.poll_s > guard.settle_s:
            return refusal_note(used, guard)
        tools.sleep(guard.poll_s)
        used = vram_used_mb(tools.hardware)
    if used is not None:
        record_baseline(guard.baseline, used)
    return used


def refusal_note(used: int, guard: GpuGuard) -> str:
    """
    Say why the probe refused.

    :param int used: The VRAM in MiB that stayed in use.
    :param GpuGuard guard: The limit and the wait.
    :returns: The note.
    :rtype: str
    """
    return (
        f"other programs hold {used} MiB of GPU memory now "
        f"({limit_text(guard.limit_mb(), guard.baseline)}) after "
        f"waiting {guard.settle_s:g} s"
    )


def refused(probe: PerfProbe, note: str) -> PerfSummary:
    """
    Build the summary of a probe that did not run because of the GPU.

    :param PerfProbe probe: The probe.
    :param str note: Why it refused.
    :returns: A summary with status `refused` and no timing.
    :rtype: PerfSummary
    """
    return empty_summary(probe, ProbeStatus.REFUSED, note)


def failed(probe: PerfProbe, note: str) -> PerfSummary:
    """
    Build the summary of a probe whose engine call failed.

    :param PerfProbe probe: The probe.
    :param str note: The error message.
    :returns: A summary with status `failed` and no timing.
    :rtype: PerfSummary
    """
    return empty_summary(probe, ProbeStatus.FAILED, note)


def collect(cycle: Cycle, runs: StackRuns) -> list[tuple[PerfSample, ...]]:
    """
    Run the cycle for the warmup, discard it, then keep the measured runs.

    :param Cycle cycle: One setup and measurement.
    :param StackRuns runs: How often to repeat.
    :returns: The samples of each measured run.
    :rtype: list[tuple[PerfSample, ...]]
    :raises ValueError: If a count is invalid.
    """
    if runs.runs < 1:
        raise ValueError("runs must be at least 1")
    if runs.warmup < 0:
        raise ValueError("warmup must be zero or greater")
    for _ in range(runs.warmup):
        cycle()
    return [cycle() for _ in range(runs.runs)]


def tiny_chat(tools: StackTools, model: str) -> None:
    """
    Send one very short chat request and wait for the reply.

    :param StackTools tools: Holds the provider.
    :param str model: The runtime model id.
    :returns: Nothing.
    :rtype: None
    :raises ProviderError: If the engine cannot answer.
    """
    request = ChatRequest(
        model=model,
        messages=(Message(Role.USER, TINY_PROMPT),),
        options=GenerationOptions(temperature=0.0, max_tokens=TINY_TOKENS),
    )
    tools.provider.chat(request)
