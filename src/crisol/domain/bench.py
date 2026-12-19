"""Benchmark entities: what is asked of a model and what is measured."""

from dataclasses import dataclass
from datetime import datetime

from crisol.domain.chat import Timings


@dataclass(frozen=True, slots=True)
class BenchCase:
    """
    One fixed prompt to run through a model.

    :ivar str name: A short label, not blank.
    :ivar str prompt: The text sent as the user message, not blank.
    :ivar int max_tokens: The longest reply allowed, at least 1.
    """

    name: str
    prompt: str
    max_tokens: int

    def __post_init__(self) -> None:
        """
        Validate the case.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.name.strip():
            raise ValueError("name must not be blank")
        if not self.prompt.strip():
            raise ValueError("prompt must not be blank")
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be at least 1")


@dataclass(frozen=True, slots=True)
class BenchResult:
    """
    What one case measured on one model.

    :ivar str model: The runtime model id, not blank.
    :ivar str case: The name of the `BenchCase`, not blank.
    :ivar Timings timings: The speeds the server reported. Fields the
        server omitted are None. Its `ttft` is llama-server's `prompt_ms`:
        the time spent processing the prompt. It is not the wall time to
        the first token and it leaves out the time to load the model; see
        `wall_ttft_s` and `load_s`.
    :ivar int | None vram_after_case_mb: One reading of the VRAM in use on
        the first GPU in MiB, taken right after the case, zero or greater,
        or None when no GPU was found. It is not a peak and it includes
        what the desktop and other programs use; subtract
        `vram_baseline_mb` to estimate the model's share.
    :ivar str flags_fingerprint: A short hash of the model's launch
        command, so results stay comparable after a flag change. Not
        blank.
    :ivar datetime at: When the case finished.
    :ivar bool | None think: The thinking switch used: True on, False
        off, None when left to the server default.
    :ivar int | None ctx: The context window of the entry in tokens, 1
        or greater, or None when unknown.
    :ivar str preset: The preset name, or empty for a base model.
    :ivar int | None vram_baseline_mb: One reading of the VRAM in use in
        MiB before the run, with no model loaded, zero or greater, or None
        when a model was already loaded or no GPU was found.
    :ivar str server_build: The llama.cpp build id, or empty when
        unknown.
    :ivar int repeats: How many measured requests the speeds summarize
        (their median), 1 or greater.
    :ivar float | None gen_spread_pct: (max - min) / median of the
        generation speed over the repeats, in percent, zero or greater.
        None when repeats is 1 or the speed is unknown. It is a range, so it
        is simple to read and shows one outlier at once.
    :ivar float | None prompt_spread_pct: The same for the prompt speed.
    :ivar float | None wall_ttft_s: Wall-clock seconds from sending the
        request to the first streamed chunk with text (reply or thinking),
        as the median over the repeats, zero or greater. Unlike
        `timings.ttft` it includes the network and the server's queueing.
        None when no repeat received text.
    :ivar float | None load_s: Approximate seconds to load the model, zero
        or greater: the wall time to the first chunk of the warmup request,
        taken only when no model was running before the run. It includes
        that request's own prompt processing. None when a model was
        already running, when that could not be told, or when nothing was
        measured.
    """

    model: str
    case: str
    timings: Timings
    vram_after_case_mb: int | None
    flags_fingerprint: str
    at: datetime
    think: bool | None = None
    ctx: int | None = None
    preset: str = ""
    vram_baseline_mb: int | None = None
    server_build: str = ""
    repeats: int = 1
    gen_spread_pct: float | None = None
    prompt_spread_pct: float | None = None
    wall_ttft_s: float | None = None
    load_s: float | None = None

    def __post_init__(self) -> None:
        """
        Validate the result.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.model.strip():
            raise ValueError("model must not be blank")
        if not self.case.strip():
            raise ValueError("case must not be blank")
        if self.vram_after_case_mb is not None and self.vram_after_case_mb < 0:
            raise ValueError("vram_after_case_mb must be 0 or greater")
        if not self.flags_fingerprint.strip():
            raise ValueError("flags_fingerprint must not be blank")
        if self.ctx is not None and self.ctx < 1:
            raise ValueError("ctx must be at least 1")
        if self.vram_baseline_mb is not None and self.vram_baseline_mb < 0:
            raise ValueError("vram_baseline_mb must be 0 or greater")
        self._check_repeats()
        self._check_wall_times()

    def _check_repeats(self) -> None:
        """
        Validate the repeat count and the spreads.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If one is out of range; the message names it.
        """
        if self.repeats < 1:
            raise ValueError("repeats must be at least 1")
        if self.gen_spread_pct is not None and self.gen_spread_pct < 0:
            raise ValueError("gen_spread_pct must be 0 or greater")
        if self.prompt_spread_pct is not None and self.prompt_spread_pct < 0:
            raise ValueError("prompt_spread_pct must be 0 or greater")

    def _check_wall_times(self) -> None:
        """
        Validate the two wall-clock times.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If one is negative; the message names it.
        """
        if self.wall_ttft_s is not None and self.wall_ttft_s < 0:
            raise ValueError("wall_ttft_s must be 0 or greater")
        if self.load_s is not None and self.load_s < 0:
            raise ValueError("load_s must be 0 or greater")
