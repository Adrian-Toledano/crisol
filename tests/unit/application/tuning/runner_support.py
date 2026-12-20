"""Test helpers for the runner tests: a scripted provider, a fake clock and
sensor readings.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta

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
from crisol.domain.models import RunningModel
from crisol.domain.tuning_runs import GpuReading

MODEL = "qwen3-1.7b-q8_0:tune"
FINAL_TIMINGS = Timings(2000.0, 100.0, timedelta(milliseconds=50))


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
    """

    clock: FakeClock
    step_s: float = 0.1
    chunks: list[ChatChunk] = field(default_factory=list)
    requests: list[ChatRequest] = field(default_factory=list)
    error: ProviderError | None = None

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
        if self.error is not None:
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
