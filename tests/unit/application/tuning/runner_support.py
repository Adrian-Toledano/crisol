"""Test helpers for the runner tests: a scripted provider, a fake clock and
sensor readings.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from crisol.application.tuning.run_one import RunDeps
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
from crisol.domain.errors import ProviderError
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_ids import ModelId
from crisol.domain.models import RunningModel
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import GpuReading
from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from tests.unit.application.tuning.preset_fakes import (
    BASE_CONTEXT,
    BASE_ID,
    Disk,
    make_disk,
    make_tools,
)
from tests.unit.application.tuning.store_support import make_experiment

MODEL = "qwen3-1.7b-q8_0:tune"
FINAL_TIMINGS = Timings(2000.0, 100.0, timedelta(milliseconds=50))
LOW = GpuReading(100.0, 40.0, 1800, 7000, 90, 40, (), 100, 8192)
LOADED = GpuReading(100.0, 60.0, 1800, 7000, 90, 40, (), 2000, 8192)
HEADER = GgufHeader("qwen3", 2, 4, (2, 2), 64, 64, 4096, 1000)


def make_request() -> ChatRequest:
    """
    Build a one-message request.

    :returns: The request.
    :rtype: ChatRequest
    """
    return ChatRequest(
        MODEL,
        (Message(Role.USER, "hello"),),
        GenerationOptions(max_tokens=16),
    )


def make_reading(
    power: float | None = 100.0,
    temp: float = 60.0,
    used: int = 2000,
    reasons: tuple[str, ...] = (),
    clock: int = 1800,
) -> GpuReading:
    """
    Build a sensor reading with sensible defaults.

    :param float | None power: Watts, None when unavailable.
    :param float temp: Degrees C.
    :param int used: MiB in use.
    :param tuple[str, ...] reasons: Active throttle reasons.
    :param int clock: SM clock in MHz.
    :returns: The reading; the card has 8192 MiB.
    :rtype: GpuReading
    """
    return GpuReading(power, temp, clock, 7000, 90, 40, reasons, used, 8192)


@dataclass
class FakeClock:
    """
    A clock that moves only when told.

    :ivar float now: The current value in seconds.
    """

    now: float = 0.0

    def __call__(self) -> float:
        """
        Read the clock.

        :returns: The current value.
        :rtype: float
        """
        return self.now

    def sleep(self, seconds: float) -> None:
        """
        Move the clock forward, as a sleep would.

        :param float seconds: How far.
        :returns: Nothing.
        :rtype: None
        """
        self.now += seconds


@dataclass
class ScriptedProvider:
    """
    An `LLMProvider` that streams scripted chunks and moves a clock.

    :ivar FakeClock clock: Advanced `step_s` before each chunk.
    :ivar float step_s: Seconds between chunks.
    :ivar list[ChatChunk] chunks: What the stream yields.
    :ivar list[ChatRequest] requests: Every request received.
    :ivar ProviderError | None error: Raised by `stream_chat` when set.
    :ivar int | None error_times: How many requests raise `error`; None
        for every request.
    """

    clock: FakeClock
    step_s: float = 0.1
    chunks: list[ChatChunk] = field(default_factory=list)
    requests: list[ChatRequest] = field(default_factory=list)
    error: ProviderError | None = None
    error_times: int | None = None

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Not used by the runner.

        :param ChatRequest request: Ignored.
        :returns: Never returns.
        :rtype: ChatResult
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Stream the scripted chunks, advancing the clock between them.

        :param ChatRequest request: Recorded.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        :raises ProviderError: If `error` is set.
        """
        self.requests.append(request)
        if self.error is not None and self.error_times != 0:
            if self.error_times is not None:
                self.error_times -= 1
            raise self.error
        return self._stream()

    def _stream(self) -> Iterator[ChatChunk]:
        """
        Yield each chunk after one step of the clock.

        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        for chunk in self.chunks:
            self.clock.sleep(self.step_s)
            yield chunk


def make_chunks(texts: int = 5) -> list[ChatChunk]:
    """
    Build an empty first chunk, some text chunks and a final one.

    :param int texts: How many text chunks.
    :returns: The chunks; the last carries timings, usage and a build id.
    :rtype: list[ChatChunk]
    """
    body = [ChatChunk("x", False) for _ in range(texts)]
    last = ChatChunk(
        "",
        True,
        usage=Usage(10, texts),
        timings=FINAL_TIMINGS,
        server_fingerprint="b13119",
    )
    return [ChatChunk("", False), *body, last]


@dataclass
class BuildsProvider(ScriptedProvider):
    """
    A scripted provider whose final chunks name a different build each time.

    :ivar list[str] builds: The build ids for the 1st, 2nd, ... request;
        the last one repeats when they run out.
    """

    builds: list[str] = field(default_factory=list)

    def _stream(self) -> Iterator[ChatChunk]:
        """
        Stream the chunks with the build of this request on the last one.

        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        position = min(len(self.requests) - 1, len(self.builds) - 1)
        build = self.builds[position]
        for chunk in super()._stream():
            if chunk.done:
                yield replace(chunk, server_fingerprint=build)
            else:
                yield chunk


@dataclass
class CountingRuntime:
    """
    A `ModelRuntime` that counts how often everything was unloaded.

    :ivar int unloads: Calls to `unload_all`.
    :ivar list[str] served: The ids `available` returns.
    """

    unloads: int = 0
    served: list[str] = field(default_factory=list)

    def is_reachable(self) -> bool:
        """
        Say the engine is up.

        :returns: True.
        :rtype: bool
        """
        return True

    def available(self) -> list[str]:
        """
        List the served ids.

        :returns: A copy of `served`.
        :rtype: list[str]
        """
        return list(self.served)

    def running(self) -> list[RunningModel]:
        """
        List nothing as loaded.

        :returns: An empty list.
        :rtype: list[RunningModel]
        """
        return []

    def unload(self, model_id: str) -> None:
        """
        Do nothing.

        :param str model_id: Ignored.
        :returns: Nothing.
        :rtype: None
        """

    def unload_all(self) -> None:
        """
        Count the call.

        :returns: Nothing.
        :rtype: None
        """
        self.unloads += 1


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
        sensor=FakeGpuSensor(readings or [LOW, LOW, LOW, LOADED]),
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
