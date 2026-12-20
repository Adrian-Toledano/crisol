"""Fakes and a builder of `PerfParts` for the perf tool tests.

Nothing here starts a process, reads a GPU, waits or touches the user's
files: every part is a fake and every file lives under a given folder.

The file is ordered constants, classes, then functions.
"""

import cProfile
import os
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from crisol.application.perf.cli_probes import CommandResult
from crisol.application.perf.perf_parts import (
    BenchSetup,
    PerfFacts,
    PerfFiles,
    PerfParts,
)
from crisol.application.perf.profile import OutputResult
from crisol.application.perf.stack_probes import GpuGuard, StackTools
from crisol.domain.bench import BenchCase
from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult, Timings
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import ConfiguredModel, ModelRole, ModelSpec
from crisol.infrastructure.fakes import (
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from crisol.infrastructure.files.atomic_write import write_if_changed

SMALL = "small-model"
BIG = "big-model"
GEN_TPS = 40.0
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)
SPEED = Timings(500.0, GEN_TPS, timedelta(milliseconds=120))
FOREIGN_MB = 400
IMPORT_LINES = (
    "import time: self [us] | cumulative | imported package\n"
    "import time:       100 |        100 |   alpha\n"
    "import time:       900 |       1500 | crisol.slow_module\n"
)


class TickClock:
    """
    A clock that moves by one second each time it is read.

    :ivar float now: The current time.
    """

    def __init__(self) -> None:
        """
        Start at zero.

        :returns: Nothing.
        :rtype: None
        """
        self.now = 0.0

    def __call__(self) -> float:
        """
        Read the clock and move it on.

        :returns: The time before the move.
        :rtype: float
        """
        self.now += 1.0
        return self.now


class SpeedProvider(FakeLLMProvider):
    """
    A fake provider whose streams end with a scripted generation speed.

    :ivar list[str] models: The model of every request, in order.
    """

    def __init__(self, known_models: Sequence[str]) -> None:
        """
        Build the provider.

        :param Sequence[str] known_models: The model ids it answers for.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(known_models=known_models)
        self.models: list[str] = []

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Record the model and answer the whole reply.

        :param ChatRequest request: The request.
        :returns: The scripted reply.
        :rtype: ChatResult
        """
        self.models.append(request.model)
        return super().chat(request)

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Stream the reply and put the speed on the final chunk.

        :param ChatRequest request: The request.
        :returns: The chunks, the last one with the timings.
        :rtype: Iterator[ChatChunk]
        """
        self.models.append(request.model)
        for chunk in super().stream_chat(request):
            yield replace(chunk, timings=SPEED) if chunk.done else chunk


class ScriptedHardware:
    """
    A detector that reads the VRAM in use from a list, then repeats the
    last value.

    :ivar int reads: How many times it was read.
    """

    def __init__(self, used: Sequence[int], processes: int = 0) -> None:
        """
        Build the detector.

        :param Sequence[int] used: The VRAM in use at each read, MiB.
        :param int processes: How many foreign compute processes to list.
        :returns: Nothing.
        :rtype: None
        """
        self._used = list(used)
        self._processes = tuple(f"{n}:game" for n in range(processes))
        self.reads = 0

    def detect(self) -> HardwareProfile:
        """
        Report the next reading.

        :returns: A profile with one GPU.
        :rtype: HardwareProfile
        """
        position = min(self.reads, len(self._used) - 1)
        self.reads += 1
        gpu = GpuInfo(
            0, "Test GPU", 8188, self._used[position], "999.1", self._processes
        )
        return HardwareProfile((gpu,), 16000)


class ScriptedCommands:
    """
    A `CommandRunner` that answers from a function and records the calls.

    A command that asks for a profile dump (`-o <file>`) gets a real,
    tiny one, as `python -m cProfile` would write.

    :ivar list[tuple[str, ...]] calls: Every command line, in order.
    """

    def __init__(self, exit_code: int = 0, stderr: str = "") -> None:
        """
        Build the runner.

        :param int exit_code: The exit code of every command.
        :param str stderr: The standard error of every command.
        :returns: Nothing.
        :rtype: None
        """
        self._result = CommandResult(exit_code, stderr)
        self.calls: list[tuple[str, ...]] = []

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Record the command and answer.

        :param Sequence[str] args: The command line.
        :returns: The scripted result.
        :rtype: CommandResult
        """
        self.calls.append(tuple(args))
        write_dump_if_asked(args)
        if "importtime" in args:
            return CommandResult(self._result.returncode, IMPORT_LINES)
        return self._result


class ScriptedOutputs:
    """
    An `OutputRunner` that returns a canned output and records the calls.

    :ivar list[tuple[str, ...]] calls: Every command line, in order.
    """

    def __init__(self, stdout: str = "", exit_code: int = 0) -> None:
        """
        Build the runner.

        :param str stdout: What every command printed.
        :param int exit_code: The exit code of every command.
        :returns: Nothing.
        :rtype: None
        """
        self._result = OutputResult(exit_code, stdout)
        self.calls: list[tuple[str, ...]] = []

    def run(self, command: Sequence[str]) -> OutputResult:
        """
        Record the command and answer.

        :param Sequence[str] command: The command line.
        :returns: The canned output.
        :rtype: OutputResult
        """
        self.calls.append(tuple(command))
        return self._result


class RecordingGuard:
    """
    A `StateGuard` that counts its calls.

    :ivar list[str] events: `save` and `restore`, in order.
    """

    def __init__(self) -> None:
        """
        Start with nothing recorded.

        :returns: Nothing.
        :rtype: None
        """
        self.events: list[str] = []

    def save(self) -> None:
        """
        Record a save.

        :returns: Nothing.
        :rtype: None
        """
        self.events.append("save")

    def restore(self) -> None:
        """
        Record a restore.

        :returns: Nothing.
        :rtype: None
        """
        self.events.append("restore")


@dataclass(slots=True)
class Rig:
    """
    The parts and the fakes behind them, so a test can look inside.

    :ivar PerfParts parts: The parts.
    :ivar ScriptedCommands commands: The command runner.
    :ivar ScriptedOutputs outputs: The output runner.
    :ivar SpeedProvider provider: The provider.
    :ivar FakeRuntime runtime: The runtime.
    :ivar RecordingGuard guard: The state guard.
    :ivar list[tuple[tuple[str, ...], dict[str, str]]] entries: Every
        in-process run, with its environment values.
    :ivar list[Sequence[str]] peaks: Every command whose peak was asked.
    """

    parts: PerfParts
    commands: ScriptedCommands
    outputs: ScriptedOutputs
    provider: SpeedProvider
    runtime: FakeRuntime
    guard: RecordingGuard
    entries: list[tuple[tuple[str, ...], dict[str, str]]]
    peaks: list[Sequence[str]]


def write_dump_if_asked(args: Sequence[str]) -> None:
    """
    Write a profile dump when the command line has `-o <file>`.

    :param Sequence[str] args: The command line.
    :returns: Nothing.
    :rtype: None
    """
    if "-o" not in args:
        return
    target = args[args.index("-o") + 1]
    if target == os.devnull:
        return
    profiler = cProfile.Profile()
    profiler.runcall(sum, range(10))
    profiler.dump_stats(target)


def spec(alias: str) -> ModelSpec:
    """
    Describe a chat model.

    :param str alias: The alias, also the runtime id.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(alias, alias, frozenset({ModelRole.CHAT}), 4096)


def make_rig(
    folder: Path,
    *,
    used: Sequence[int] = (FOREIGN_MB,),
    models: Sequence[str] = (SMALL, BIG),
    port_taken: bool = False,
    peak_kb: int = 51200,
    reachable: bool = True,
) -> Rig:
    """
    Build parts made only of fakes, with every file under a folder.

    :param Path folder: Where the files live.
    :param Sequence[int] used: The VRAM readings, MiB.
    :param Sequence[str] models: The registry's model ids; the first is
        the default.
    :param bool port_taken: What the Open WebUI port check answers.
    :param int peak_kb: The peak memory every child reports, KiB.
    :param bool reachable: False plays an engine that is down.
    :returns: The rig.
    :rtype: Rig
    """
    clock = TickClock()
    runtime = FakeRuntime(available=models, reachable=reachable)
    provider = SpeedProvider(models)
    hardware = ScriptedHardware(used)
    stack = StackTools(runtime, provider, hardware, clock, lambda _: None)
    commands = ScriptedCommands()
    outputs = ScriptedOutputs()
    guard = RecordingGuard()
    entries: list[tuple[tuple[str, ...], dict[str, str]]] = []
    peaks: list[Sequence[str]] = []

    def entry(argv: Sequence[str], env: Mapping[str, str]) -> None:
        entries.append((tuple(argv), dict(env)))
        sum(range(100))

    def peak(command: Sequence[str]) -> int:
        peaks.append(command)
        return peak_kb

    cases = [BenchCase("short", "Say hi.", 8)]
    bench = BenchSetup(
        FakeModelConfigSource([ConfiguredModel(m, None) for m in models]),
        lambda: cases,
        None,
    )
    facts = PerfFacts(
        lambda: NOW,
        lambda: "abc1234",
        "0.0.1",
        lambda: "test machine",
        lambda: "v1-test",
    )
    files = PerfFiles(
        folder / "perf" / "perf.csv",
        folder / "perf" / "profile.csv",
        folder / "docs" / "perf-baseline.md",
        folder / "fixtures",
        write_if_changed,
    )
    parts = PerfParts(
        commands=commands,
        outputs=outputs,
        stack=stack,
        guard=GpuGuard(max_foreign_mb=1000, settle_s=0.0),
        bench=bench,
        registry=InMemoryRegistry([spec(m) for m in models]),
        default_model=models[0],
        state_guard=guard,
        port_taken=lambda: port_taken,
        peak_kb=peak,
        gpu_blocker=lambda: None,
        python="python-for-tests",
        crisol_script="/venv/bin/crisol",
        entry=entry,
        facts=facts,
        files=files,
    )
    return Rig(
        parts, commands, outputs, provider, runtime, guard, entries, peaks
    )
