"""A rig for the confirm service tests: a provider that follows the preset.

The provider answers by the scratch preset on the pretend `models.yaml`:
a preset with flags is the best point, one without flags is the baseline.
The best point is faster, and its eval answers can be made wrong. Every
call is logged, so a test can see the order of the steps.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from crisol.application.tuning import confirm_service
from crisol.application.tuning.tune_parts import TuneParts
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    Message,
    Role,
    Timings,
)
from crisol.domain.errors import ProviderError
from crisol.domain.evals import EvalItem
from crisol.domain.model_ids import ModelId
from crisol.domain.tuning import Guard, RunSetting
from crisol.domain.tuning_runs import (
    Candidate,
    Choice,
    ChoiceOutcome,
    Prediction,
)
from tests.unit.application.tuning.preset_fakes import Disk
from tests.unit.application.tuning.runner_support import (
    CountingRuntime,
    Rig,
    ScriptedProvider,
)
from tests.unit.application.tuning.tune_tools_support import (
    make_parts_over_rig,
)

BASELINE_TPS = 100.0
BEST_TPS = 130.0
GUARD_COUNT = 8
EVAL_ITEMS = tuple(
    EvalItem(f"g{n}", "gsm8k", "2 plus 2?", final_number=4)
    for n in range(GUARD_COUNT)
)
BEST_POINT = (1.0, 1.0)
WIDE = (0.0, 1_000_000.0)
SCRATCH_PRESET = "tune"


@dataclass
class Trace:
    """
    What the rig saw, in order.

    :ivar list[tuple[str, object]] events: `unload`, `reload`, `stream` and
        `chat` events, each with a detail.
    :ivar list[bool | None] thinks: The `think` option of each eval chat.
    :ivar list[tuple[str, int]] item_calls: The arguments of each
        guard-items request.
    :ivar bool wrong_on_best: Whether the best point answers wrongly.
    :ivar ProviderError | None chat_error: Raised by every eval chat.
    """

    events: list[tuple[str, object]] = field(default_factory=list)
    thinks: list[bool | None] = field(default_factory=list)
    item_calls: list[tuple[str, int]] = field(default_factory=list)
    wrong_on_best: bool = False
    chat_error: ProviderError | None = None


def preset_of(disk: Disk) -> RunSetting:
    """
    Read the scratch preset on the pretend disk.

    :param Disk disk: The disk.
    :returns: Its flags and context; empty when there is no preset.
    :rtype: RunSetting
    """
    for spec in disk.specs:
        for preset in spec.presets:
            if preset.name == SCRATCH_PRESET:
                return RunSetting(preset.flags, preset.context_length)
    return RunSetting(())


@dataclass
class FollowingProvider(ScriptedProvider):
    """
    A scripted provider that logs its calls and follows the scratch preset.

    :ivar Disk | None disk: The pretend `models.yaml`.
    :ivar Trace trace: Where the calls are logged.
    """

    disk: Disk | None = None
    trace: Trace = field(default_factory=Trace)

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Log the call, then stream.

        :param ChatRequest request: The request.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        self.trace.events.append(("stream", self.preset()))
        return super().stream_chat(request)

    def _stream(self) -> Iterator[ChatChunk]:
        """
        Stream the chunks with the speed of the current preset.

        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        """
        speed = BEST_TPS if self.preset().flags else BASELINE_TPS
        timings = Timings(2000.0, speed, timedelta(milliseconds=50))
        for chunk in super()._stream():
            yield replace(chunk, timings=timings) if chunk.done else chunk

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Log the call and answer right or wrong by the preset.

        :param ChatRequest request: The request.
        :returns: The reply.
        :rtype: ChatResult
        :raises ProviderError: If the trace says so.
        """
        self.trace.events.append(("chat", self.preset()))
        self.trace.thinks.append(request.options.think)
        if self.trace.chat_error is not None:
            raise self.trace.chat_error
        wrong = self.trace.wrong_on_best and bool(self.preset().flags)
        reply = Message(Role.ASSISTANT, "5" if wrong else "4")
        return ChatResult(reply, request.model, None, None, "stop")

    def preset(self) -> RunSetting:
        """
        Read the scratch preset now.

        :returns: Its flags and context.
        :rtype: RunSetting
        """
        assert self.disk is not None
        return preset_of(self.disk)


class LoggingRuntime(CountingRuntime):
    """
    A counting runtime that logs every unload.
    """

    trace: Trace

    def unload_all(self) -> None:
        """
        Log and count the call.

        :returns: Nothing.
        :rtype: None
        """
        self.trace.events.append(("unload", None))
        super().unload_all()


@dataclass
class Harness:
    """
    The confirm service wired to the rig.

    :ivar TuneParts parts: The parts.
    :ivar Rig rig: The run rig.
    :ivar Trace trace: What the rig saw.
    :ivar Path path: The experiment file path.
    """

    parts: TuneParts
    rig: Rig
    trace: Trace
    path: Path


def best_choice(noise_bar: float | None = 1.0) -> Choice:
    """
    Build a choice that proposes the best point.

    :param float | None noise_bar: The noise bar of the choice.
    :returns: The choice; its predictions are wide.
    :rtype: Choice
    """
    predictions = (
        Prediction("gen_tps", BEST_TPS, *WIDE),
        Prediction("vram_used_mb", 2000.0, *WIDE),
    )
    candidate = Candidate(BEST_POINT, predictions, False, 2)
    return Choice(ChoiceOutcome.BEST, candidate, 30.0, noise_bar, ())


def make_harness(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    choice: Choice | None = None,
    guard: Guard | None = None,
) -> Harness:
    """
    Wire the parts over the rig, with `tune choose` fixed to a choice.

    :param Path tmp_path: The results root.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Choice | None choice: What `tune choose` concludes; the best
        point by default.
    :param Guard | None guard: The experiment's guard.
    :returns: The harness.
    :rtype: Harness
    """
    trace = Trace()
    wanted = guard or Guard("gsm8k", items=GUARD_COUNT)
    parts, rig, path = make_parts_over_rig(tmp_path, guard=wanted)

    def reloaded(model_id: ModelId, setting: RunSetting) -> bool:
        trace.events.append(
            ("reload", (setting, preset_of(rig.disk), str(model_id)))
        )
        return True

    runtime = LoggingRuntime()
    runtime.trace = trace
    provider = FollowingProvider(
        rig.clock, 0.1, rig.provider.chunks, disk=rig.disk, trace=trace
    )
    rig.provider = provider
    rig.deps = replace(
        rig.deps, provider=provider, runtime=runtime, reloaded=reloaded
    )

    def items(suite: str, count: int) -> tuple[EvalItem, ...]:
        trace.item_calls.append((suite, count))
        return EVAL_ITEMS[:count]

    chosen = SimpleNamespace(choice=choice or best_choice())
    monkeypatch.setattr(
        confirm_service, "choose_experiment", lambda _s, _p: chosen
    )
    return Harness(replace(parts, guard_items=items), rig, trace, path)
