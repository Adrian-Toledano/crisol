"""The bench use case: run fixed prompts through one model and measure.

The runner talks to the engine only through ports. It always releases the
GPU at the end (plan section 7), so a bench never leaves a model loaded.

The file is ordered constants, classes, then functions.
"""

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from statistics import median

from crisol.domain.bench import BenchCase, BenchResult
from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
    Timings,
)
from crisol.domain.errors import ProviderError
from crisol.domain.models import PRESET_SEPARATOR, ConfiguredModel
from crisol.domain.ports import (
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRuntime,
)

UNKNOWN_FINGERPRINT = "unknown"
# Mirrors CONTEXT_FLAGS of infrastructure/registry/fields.py; the
# application layer cannot import it.
CTX_FLAGS = ("--ctx-size", "-c")
CTX_LONG_PREFIX = "--ctx-size="
CTX_SHORT_PREFIX = "-c"
DEFAULT_REPEATS = 3
PERCENT = 100.0


@dataclass(frozen=True, slots=True)
class Measure:
    """
    What one streamed reply reported at its end.

    :ivar Timings timings: The reported speeds, or empty ones.
    :ivar str server_build: The server fingerprint, or empty when unknown.
    :ivar float | None first_text_s: Wall seconds from sending the request
        to the first chunk with text (reply or thinking), or None when no
        chunk had text. The first chunk alone is not used: servers send an
        empty one first, before anything is generated.
    """

    timings: Timings
    server_build: str
    first_text_s: float | None = None


@dataclass(frozen=True, slots=True)
class Summary:
    """
    The median and spread of one speed over the repeats of a case.

    :ivar float | None median: The median of the known values, or None
        when no repeat reported it.
    :ivar float | None spread_pct: (max - min) / median in percent, or
        None with fewer than two known values or a zero median.
    """

    median: float | None
    spread_pct: float | None


@dataclass(frozen=True, slots=True)
class Entry:
    """
    What the runner knows about the model entry it measures.

    :ivar str fingerprint: The launch command fingerprint.
    :ivar int | None ctx: The context window, or None when unknown.
    :ivar str preset: The preset name, or empty for a base model.
    :ivar int | None vram_baseline_mb: VRAM in use before the run, with no
        model loaded, or None when unknown.
    :ivar bool was_idle: True when the runtime said no model was running
        before the run, so the warmup request caused the load.
    :ivar float | None load_s: Approximate load time in seconds (the
        warmup's wall time to its first text, prompt processing
        included), or None when not measurable.
    """

    fingerprint: str
    ctx: int | None
    preset: str
    vram_baseline_mb: int | None = None
    was_idle: bool = False
    load_s: float | None = None


class BenchRunner:
    """
    Runs `BenchCase`s through a model and collects `BenchResult`s.
    """

    def __init__(
        self,
        provider: LLMProvider,
        runtime: ModelRuntime,
        hardware: HardwareDetector,
        model_config: ModelConfigSource,
        clock: Callable[[], datetime] | None = None,
        think: bool | None = None,
        repeats: int = DEFAULT_REPEATS,
    ) -> None:
        """
        Build the runner.

        :param LLMProvider provider: Where the prompts are sent.
        :param ModelRuntime runtime: Released when the run ends.
        :param HardwareDetector hardware: Read for VRAM after each case.
        :param ModelConfigSource model_config: Gives the launch command to
            fingerprint.
        :param Callable[[], datetime] | None clock: Time source, for
            tests. None means the current UTC time.
        :param bool | None think: The thinking switch sent with every
            prompt. None leaves the server default.
        :param int repeats: Measured requests per case, at least 1. The
            result holds their median.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If repeats is below 1.
        """
        if repeats < 1:
            raise ValueError("repeats must be at least 1")
        self._repeats = repeats
        self._provider = provider
        self._runtime = runtime
        self._hardware = hardware
        self._model_config = model_config
        self._clock = clock or utc_now
        self._think = think

    def run(
        self,
        model_id: str,
        cases: Sequence[BenchCase],
        on_result: Callable[[BenchResult], None] | None = None,
    ) -> list[BenchResult]:
        """
        Run every case, then release the GPU, even when a case fails.

        Before the first request, VRAM is read once as the baseline, but
        only when no model is loaded (nothing is unloaded to get it). After
        each case it is read again; that reading is not a peak.

        One request, the first case's prompt, is sent first and discarded:
        the first run after a cold load is slower (spike S3). When no model
        was running, its wall time to the first text is kept as `load_s`,
        an approximation that includes that request's own prompt
        processing. Then each case runs `repeats` times. A request that
        fails at any point ends the run with its error and records nothing
        for that case.

        `timings.ttft` of a result is the server's prompt processing time;
        `wall_ttft_s` is the wall time to the first text, measured with
        the injected clock.

        :param str model_id: The runtime model id to measure.
        :param Sequence[BenchCase] cases: The prompts, run in order.
        :param Callable[[BenchResult], None] | None on_result: Called with
            each result as soon as it is measured, so a later failure does
            not lose the earlier results.
        :returns: One result per case, in order.
        :rtype: list[BenchResult]
        :raises ModelConfigError: If the model config cannot be read.
        :raises ProviderError: If the provider fails on a case, or if the
            GPU cannot be released after a good run.
        """
        idle = self._is_idle()
        entry = replace(
            self._entry(model_id),
            vram_baseline_mb=self._vram_used_mb() if idle else None,
            was_idle=idle,
        )
        try:
            results = self._run_cases(model_id, cases, entry, on_result)
        except BaseException as error:
            self._release_after(error)
            raise
        self._runtime.unload_all()
        return results

    def _release_after(self, error: BaseException) -> None:
        """
        Release the GPU while `error` propagates, without masking it.

        :param BaseException error: The error of the run. If the release
            fails too, that failure is added to it as a note.
        :returns: Nothing.
        :rtype: None
        """
        try:
            self._runtime.unload_all()
        except Exception as unload_error:
            error.add_note(f"unload_all also failed: {unload_error}")

    def _run_cases(
        self,
        model_id: str,
        cases: Sequence[BenchCase],
        entry: Entry,
        on_result: Callable[[BenchResult], None] | None,
    ) -> list[BenchResult]:
        """
        Run the cases in order, reporting each result when it is ready.

        :param str model_id: The runtime model id.
        :param Sequence[BenchCase] cases: The prompts.
        :param Entry entry: What is known of the model entry.
        :param Callable[[BenchResult], None] | None on_result: The
            callback, or None.
        :returns: One result per case.
        :rtype: list[BenchResult]
        :raises ProviderError: If the provider fails on a case.
        """
        results: list[BenchResult] = []
        if cases:
            warmup = self._measure(model_id, cases[0])
            if entry.was_idle:
                entry = replace(entry, load_s=warmup.first_text_s)
        for case in cases:
            result = self._run_case(model_id, case, entry)
            results.append(result)
            if on_result is not None:
                on_result(result)
        return results

    def _entry(self, model_id: str) -> Entry:
        """
        Gather the fingerprint, ctx and preset of the model entry.

        :param str model_id: The runtime model id.
        :returns: The entry. Fingerprint is `UNKNOWN_FINGERPRINT` and ctx
            is None when the config does not list the model or has no
            command for it.
        :rtype: Entry
        :raises ModelConfigError: If the config cannot be read.
        """
        _, _, preset = model_id.partition(PRESET_SEPARATOR)
        for model in self._model_config.models():
            if model.id == model_id and model.cmd is not None:
                return Entry(fingerprint_of(model.cmd), ctx_of(model), preset)
        return Entry(UNKNOWN_FINGERPRINT, None, preset)

    def _run_case(
        self, model_id: str, case: BenchCase, entry: Entry
    ) -> BenchResult:
        """
        Send one case `repeats` times, then read the VRAM while loaded.

        :param str model_id: The runtime model id.
        :param BenchCase case: The prompt to run.
        :param Entry entry: What is known of the model entry.
        :returns: The measurement.
        :rtype: BenchResult
        :raises ProviderError: If the provider fails.
        """
        measures = [
            self._measure(model_id, case) for _ in range(self._repeats)
        ]
        prompt = summarize([m.timings.prompt_tps for m in measures])
        gen = summarize([m.timings.gen_tps for m in measures])
        ttft = summarize([m.timings.ttft_seconds for m in measures])
        wall_ttft = summarize([m.first_text_s for m in measures])
        timings = Timings(
            prompt.median,
            gen.median,
            None if ttft.median is None else timedelta(seconds=ttft.median),
        )
        return BenchResult(
            model=model_id,
            case=case.name,
            timings=timings,
            vram_after_case_mb=self._vram_used_mb(),
            vram_baseline_mb=entry.vram_baseline_mb,
            flags_fingerprint=entry.fingerprint,
            at=self._clock(),
            think=self._think,
            ctx=entry.ctx,
            preset=entry.preset,
            server_build=measures[-1].server_build,
            repeats=self._repeats,
            gen_spread_pct=gen.spread_pct,
            prompt_spread_pct=prompt.spread_pct,
            wall_ttft_s=wall_ttft.median,
            load_s=entry.load_s,
        )

    def _measure(self, model_id: str, case: BenchCase) -> Measure:
        """
        Stream the reply, timing it, and read the end timings and build.

        The request turns the server's prompt cache off, so every run (the
        warmup and each repeat) processes the whole prompt.
        The clock starts before the first chunk is asked for. A clock that
        steps back during the reply gives 0.0, never a negative time.

        :param str model_id: The runtime model id.
        :param BenchCase case: The prompt to run.
        :returns: The reported timings (or empty ones), the server build
            and the wall time to the first text.
        :rtype: Measure
        :raises ProviderError: If the provider fails.
        """
        request = ChatRequest(
            model=model_id,
            messages=(Message(Role.USER, case.prompt),),
            options=GenerationOptions(
                max_tokens=case.max_tokens, think=self._think
            ),
            cache_prompt=False,
        )
        started = self._clock()
        first_text_s: float | None = None
        final: ChatChunk | None = None
        for chunk in self._provider.stream_chat(request):
            final = chunk
            if first_text_s is None and (chunk.delta or chunk.reasoning):
                elapsed = (self._clock() - started).total_seconds()
                first_text_s = max(0.0, elapsed)
        if final is None:
            return Measure(Timings(None, None, None), "", first_text_s)
        timings = final.timings or Timings(None, None, None)
        return Measure(timings, final.server_fingerprint, first_text_s)

    def _is_idle(self) -> bool:
        """
        Tell whether no model is loaded now.

        :returns: True when the runtime reports none running; False when
            one is, or when the engine cannot say.
        :rtype: bool
        """
        try:
            return not self._runtime.running()
        except ProviderError:
            return False

    def _vram_used_mb(self) -> int | None:
        """
        Read the VRAM in use on the first GPU, desktop share included.

        :returns: MiB in use, or None when no GPU was found.
        :rtype: int | None
        """
        gpus = self._hardware.detect().gpus
        return gpus[0].vram_used_mb if gpus else None


def utc_now() -> datetime:
    """
    Return the current time in UTC.

    :returns: The time, with a UTC offset.
    :rtype: datetime
    """
    return datetime.now(UTC)


def summarize(values: Sequence[float | None]) -> Summary:
    """
    Take the median and the spread of the known values.

    The spread is (max - min) / median in percent: the range shows a single
    outlier at once and needs no assumption about the distribution.

    :param Sequence[float | None] values: One value per repeat; None when
        the server did not report it.
    :returns: The summary; empty when nothing is known.
    :rtype: Summary
    """
    known = [value for value in values if value is not None]
    if not known:
        return Summary(None, None)
    middle = median(known)
    if len(known) < 2 or middle == 0:
        return Summary(middle, None)
    return Summary(middle, (max(known) - min(known)) / middle * PERCENT)


def ctx_of(model: ConfiguredModel) -> int | None:
    """
    Read the context window from a model's launch command.

    llama-server uses the last occurrence of the flag, so the last one
    wins here too. `--ctx-size N`, `--ctx-size=N`, `-c N` and `-cN` are
    read.

    :param ConfiguredModel model: The model; its cmd may be None.
    :returns: The value of the last ctx flag, or None when there is none or
        it is not a positive number (0 means "from the model").
    :rtype: int | None
    """
    words = (model.cmd or "").split()
    followers = [*words[1:], ""]
    texts = [
        text
        for word, follower in zip(words, followers, strict=True)
        if (text := ctx_text(word, follower)) is not None
    ]
    return positive_int(texts[-1]) if texts else None


def ctx_text(word: str, follower: str) -> str | None:
    """
    Take the value text of a ctx flag.

    :param str word: One word of the command.
    :param str follower: The next word, or an empty string at the end.
    :returns: The value text when the word is a ctx flag, else None.
    :rtype: str | None
    """
    if word in CTX_FLAGS:
        return follower
    if word.startswith(CTX_LONG_PREFIX):
        return word.removeprefix(CTX_LONG_PREFIX)
    attached = word.removeprefix(CTX_SHORT_PREFIX)
    if attached != word and attached.isdecimal():
        return attached
    return None


def positive_int(text: str) -> int | None:
    """
    Read a whole number above zero.

    :param str text: The text.
    :returns: The number, or None when the text is not one.
    :rtype: int | None
    """
    if text.isdecimal() and int(text) > 0:
        return int(text)
    return None


def fingerprint_of(cmd: str) -> str:
    """
    Hash a launch command, ignoring spacing and line breaks.

    :param str cmd: The expanded launch command.
    :returns: The first 12 hex digits of the SHA-256 of the command with
        its whitespace normalized.
    :rtype: str
    """
    normalized = " ".join(cmd.split())
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    length = 12
    return digest[:length]
