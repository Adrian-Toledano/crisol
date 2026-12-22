"""Tuning records: planned runs, run results, sensor samples and the
numbers the analysis produces (Phase 7, ADR-0035).

These are plain frozen values passed between the design, runner, store,
analysis and choose pieces. They hold no behavior beyond validation and
small lookups.
"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from crisol.domain.tuning import RunSetting


class RunKind(StrEnum):
    """
    What a planned run is for.

    :cvar CORNER: A corner of the factor box.
    :cvar CENTER: A center point.
    :cvar BASELINE: The unchanged settings, for comparison.
    :cvar BEST: The chosen point, run again to confirm it.
    """

    CORNER = "corner"
    CENTER = "center"
    BASELINE = "baseline"
    BEST = "best"


class RunStatus(StrEnum):
    """
    How a run ended.

    :cvar OK: Measured; the fit uses it.
    :cvar FAILED: The server or the request failed; kept, not fitted.
    :cvar DIRTY: Started with foreign GPU use or an unfinished cooldown;
        kept, not fitted.
    """

    OK = "ok"
    FAILED = "failed"
    DIRTY = "dirty"


class Phase(StrEnum):
    """
    Which part of a request a sensor sample belongs to.

    :cvar PREFILL: Before the first text arrived.
    :cvar DECODE: After the first text arrived.
    """

    PREFILL = "prefill"
    DECODE = "decode"


class ChoiceOutcome(StrEnum):
    """
    What the choose step concluded.

    :cvar BEST: A candidate beats the baseline by more than the noise.
    :cvar NO_GAIN: No distinguishable gain; keep the current setting.
    :cvar NONE_FEASIBLE: No candidate meets every limit.
    """

    BEST = "best"
    NO_GAIN = "no_gain"
    NONE_FEASIBLE = "none_feasible"


@dataclass(frozen=True, slots=True)
class GpuReading:
    """
    One read of the GPU's live state (the `GpuSensor` result).

    :ivar float | None power_w: Power draw in watts, zero or more; None
        when the GPU or driver does not report it.
    :ivar float temp_c: GPU temperature in degrees C, zero or more.
    :ivar int sm_clock_mhz: Graphics clock in MHz, zero or more.
    :ivar int mem_clock_mhz: Memory clock in MHz, zero or more.
    :ivar int util_gpu_pct: GPU utilization in percent, zero or more.
    :ivar int util_mem_pct: Memory utilization in percent, zero or more.
    :ivar tuple[str, ...] throttle_reasons: Names of the active clock
        event reasons, such as `"sw_power_cap"`; empty when none.
    :ivar int mem_used_mb: Memory in use in MiB, zero or more and at most
        `mem_total_mb`.
    :ivar int mem_total_mb: Total memory in MiB, zero or more.
    """

    power_w: float | None
    temp_c: float
    sm_clock_mhz: int
    mem_clock_mhz: int
    util_gpu_pct: int
    util_mem_pct: int
    throttle_reasons: tuple[str, ...]
    mem_used_mb: int
    mem_total_mb: int

    def __post_init__(self) -> None:
        """
        Validate the reading.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is negative or the memory in use is
            above the total. The message names the field.
        """
        numbers = (
            ("temp_c", self.temp_c),
            ("sm_clock_mhz", self.sm_clock_mhz),
            ("mem_clock_mhz", self.mem_clock_mhz),
            ("util_gpu_pct", self.util_gpu_pct),
            ("util_mem_pct", self.util_mem_pct),
            ("mem_used_mb", self.mem_used_mb),
            ("mem_total_mb", self.mem_total_mb),
        )
        for name, value in numbers:
            if value < 0:
                raise ValueError(f"{name} must be zero or more")
        if self.power_w is not None and self.power_w < 0:
            raise ValueError("power_w must be zero or more")
        if self.mem_used_mb > self.mem_total_mb:
            raise ValueError("mem_used_mb must not exceed mem_total_mb")


@dataclass(frozen=True, slots=True)
class SensorSample:
    """
    A GPU reading taken while a request streamed.

    :ivar float at_s: Seconds since the request started, zero or more.
    :ivar Phase phase: Prefill or decode.
    :ivar GpuReading reading: What the sensor returned.
    """

    at_s: float
    phase: Phase
    reading: GpuReading

    def __post_init__(self) -> None:
        """
        Validate the sample.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If `at_s` is negative.
        """
        if self.at_s < 0:
            raise ValueError("at_s must be zero or more")


@dataclass(frozen=True, slots=True)
class PlannedRun:
    """
    One run of the design, before it is measured.

    :ivar int order: The position in the whole experiment, 1 or more;
        this is the run order that residual plots use.
    :ivar int block: The block (sitting), 1 or more.
    :ivar int std_order: The row in the standard order of the corners,
        1 or more, or 0 for a center, baseline or best run.
    :ivar RunKind kind: What the run is for.
    :ivar int replicate: Which replicate it belongs to, 1 or more.
    :ivar tuple[float, ...] coded: One value per factor in the order of
        `Experiment.factors`: -1 low, +1 high, 0 the numeric center. A
        categorical center is -1 or +1 (the level that cycle gives). A
        baseline run is all zeros and carries no meaning in the fit.
    """

    order: int
    block: int
    std_order: int
    kind: RunKind
    replicate: int
    coded: tuple[float, ...]

    def __post_init__(self) -> None:
        """
        Validate the run.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a position is out of range or a coded
            value is outside [-1, 1]. The message names the field.
        """
        if self.order < 1:
            raise ValueError("order must be at least 1")
        if self.block < 1:
            raise ValueError("block must be at least 1")
        if self.std_order < 0:
            raise ValueError("std_order must be zero or more")
        if self.replicate < 1:
            raise ValueError("replicate must be at least 1")
        if not self.coded or any(abs(c) > 1 for c in self.coded):
            raise ValueError("coded must be non-empty, values in [-1, 1]")


@dataclass(frozen=True, slots=True)
class AliasGroup:
    """
    An effect of a fraction and the effects it is mixed with.

    :ivar str effect: The effect label, such as `"A"` or `"AB"`.
    :ivar tuple[str, ...] aliased_with: The other labels it cannot be told
        apart from; empty in a full design.
    """

    effect: str
    aliased_with: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DesignPlan:
    """
    The generated design: every run, in blocks, with its aliasing.

    :ivar tuple[str, ...] factor_names: The factor names; the order of
        every `PlannedRun.coded`.
    :ivar tuple[PlannedRun, ...] runs: All runs in execution order, one
        or more.
    :ivar int blocks: How many blocks there are, 1 or more.
    :ivar int | None resolution: The Roman-numeral resolution of a
        fraction as an integer (3, 4, 5), or None for a full design.
    :ivar tuple[AliasGroup, ...] aliases: One entry per effect, empty for
        a full design.
    """

    factor_names: tuple[str, ...]
    runs: tuple[PlannedRun, ...]
    blocks: int
    resolution: int | None
    aliases: tuple[AliasGroup, ...]

    def __post_init__(self) -> None:
        """
        Validate the plan.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If there are no runs or no blocks.
        """
        if not self.runs:
            raise ValueError("runs must not be empty")
        if self.blocks < 1:
            raise ValueError("blocks must be at least 1")


@dataclass(frozen=True, slots=True)
class StartState:
    """
    The GPU's state when a run started.

    :ivar float | None gpu_temp_c: Temperature in C, or None when no
        sensor answered.
    :ivar bool | None throttled: Whether a throttle reason was active, or
        None when unknown.
    :ivar int | None foreign_gpu_mb: GPU memory held by other programs in
        MiB, zero or more, or None when unknown.
    :ivar bool dirty: True when the start broke the limits of the
        measurement (foreign use over the limit); such a run is excluded
        from the fit.
    """

    gpu_temp_c: float | None
    throttled: bool | None
    foreign_gpu_mb: int | None
    dirty: bool

    def __post_init__(self) -> None:
        """
        Validate the state.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the foreign use is negative.
        """
        if self.foreign_gpu_mb is not None and self.foreign_gpu_mb < 0:
            raise ValueError("foreign_gpu_mb must be zero or more")


@dataclass(frozen=True, slots=True)
class RunRecord:
    """
    One measured run: the row of `runs.csv`.

    :ivar PlannedRun planned: The run that was planned.
    :ivar RunStatus status: How it ended.
    :ivar RunSetting setting: The settings that were applied.
    :ivar tuple[tuple[str, float], ...] responses: (name, value) pairs for
        the responses that were measured; a missing response is left out,
        never filled. Names do not repeat. Empty for a failed run.
    :ivar StartState start: The GPU state at the start.
    :ivar str server_build: The llama.cpp build id, or `"unknown"`; not
        blank.
    :ivar datetime started_at: When the run started.
    :ivar float duration_s: Wall time of the run in seconds, zero or more.
    :ivar str error: Why the run failed; required (not blank) when the
        status is FAILED. An OK run that needed a second attempt carries a
        note saying so; empty otherwise.
    """

    planned: PlannedRun
    status: RunStatus
    setting: RunSetting
    responses: tuple[tuple[str, float], ...]
    start: StartState
    server_build: str
    started_at: datetime
    duration_s: float
    error: str = ""

    def __post_init__(self) -> None:
        """
        Validate the record.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the build is blank, the duration negative,
            a response repeats or a failed run has no reason.
        """
        if not self.server_build.strip():
            raise ValueError("server_build must not be blank")
        if self.duration_s < 0:
            raise ValueError("duration_s must be zero or more")
        names = [name for name, _ in self.responses]
        if len(set(names)) != len(names):
            raise ValueError("responses must not repeat a name")
        if self.status is RunStatus.FAILED and not self.error.strip():
            raise ValueError("error must say why a failed run failed")

    @property
    def usable(self) -> bool:
        """
        Whether the fit may use this run.

        :returns: True only when the status is OK.
        :rtype: bool
        """
        return self.status is RunStatus.OK

    def value(self, response: str) -> float | None:
        """
        Look up one measured response.

        :param str response: The response name.
        :returns: The number, or None when the run has none for it.
        :rtype: float | None
        """
        for name, value in self.responses:
            if name == response:
                return value
        return None


@dataclass(frozen=True, slots=True)
class Coefficient:
    """
    One term of a fitted straight-line model.

    :ivar str term: `"intercept"`, `"block"`, a factor name or an
        interaction such as `"ctx*batch"`.
    :ivar float estimate: The coefficient in the response's units per
        coded unit (an effect is twice this).
    :ivar float | None std_error: Its standard error, or None when there
        is no pure error to judge by.
    :ivar float | None t_ratio: `estimate / std_error`, or None.
    :ivar bool kept: True when the term stays in the model (|t| of 2 or
        more, or a main effect of a kept interaction).
    :ivar tuple[str, ...] aliases: Labels this term is mixed with in a
        fraction; empty for a full design.
    """

    term: str
    estimate: float
    std_error: float | None
    t_ratio: float | None
    kept: bool
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class FittedModel:
    """
    The straight-line model of one response.

    :ivar str response: The response name.
    :ivar tuple[Coefficient, ...] coefficients: One per term.
    :ivar float | None pure_error_sd: The standard deviation of the
        replicates and center points, or None with no repeats.
    :ivar int pure_error_df: Degrees of freedom of the pure error, zero or
        more.
    :ivar int residual_df: Degrees of freedom of the residual, zero or
        more.
    :ivar int run_count: How many usable runs were fitted.
    :ivar float | None effect_bar: The smallest effect (in response units)
        that stands out of the noise, or None when there is no pure error.
    """

    response: str
    coefficients: tuple[Coefficient, ...]
    pure_error_sd: float | None
    pure_error_df: int
    residual_df: int
    run_count: int
    effect_bar: float | None


@dataclass(frozen=True, slots=True)
class CurvatureTest:
    """
    The centers against the corners, for one response.

    :ivar str response: The response name.
    :ivar float center_mean: Mean of the center runs.
    :ivar float corner_mean: Mean of the corner runs.
    :ivar float difference: `center_mean - corner_mean`.
    :ivar float | None t_ratio: The test statistic, or None when it
        cannot be computed.
    :ivar bool significant: True when curvature is detected.
    :ivar bool approximate: True when a categorical factor makes the test
        approximate.
    """

    response: str
    center_mean: float
    corner_mean: float
    difference: float
    t_ratio: float | None
    significant: bool
    approximate: bool


@dataclass(frozen=True, slots=True)
class Residuals:
    """
    The residuals of one response against run order.

    :ivar str response: The response name.
    :ivar tuple[tuple[int, float], ...] points: (run order, residual)
        pairs in run order.
    :ivar float slope: The slope of a straight line through the points.
    :ivar bool drift: True when the trend is larger than the noise (a sign
        of thermal drift).
    """

    response: str
    points: tuple[tuple[int, float], ...]
    slope: float
    drift: bool


@dataclass(frozen=True, slots=True)
class Repeatability:
    """
    How much one response varies when nothing changes.

    :ivar str response: The response name.
    :ivar int runs: How many baseline runs, 2 or more in real use.
    :ivar float mean: Their mean.
    :ivar float sd: Their sample standard deviation.
    :ivar float cv_pct: `sd / mean * 100`.
    :ivar float smallest_visible_effect: The smallest effect the design
        can see, in the response's units.
    """

    response: str
    runs: int
    mean: float
    sd: float
    cv_pct: float
    smallest_visible_effect: float


@dataclass(frozen=True, slots=True)
class Prediction:
    """
    A predicted response with its interval.

    :ivar str response: The response name.
    :ivar float value: The predicted value.
    :ivar float low: The lower end of the prediction interval, at most
        `value`.
    :ivar float high: The upper end, at least `value`.
    """

    response: str
    value: float
    low: float
    high: float

    def __post_init__(self) -> None:
        """
        Validate the prediction.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the interval does not hold the value.
        """
        if not self.low <= self.value <= self.high:
            raise ValueError("low <= value <= high must hold")


@dataclass(frozen=True, slots=True)
class Candidate:
    """
    A corner of the factor box that passed the validity checks.

    :ivar tuple[float, ...] coded: The coded point, one value per factor.
    :ivar tuple[Prediction, ...] predictions: One per response.
    :ivar bool tight: True when an interval crosses a limit.
    :ivar int changes: How many factors differ from the baseline, zero or
        more.
    """

    coded: tuple[float, ...]
    predictions: tuple[Prediction, ...]
    tight: bool
    changes: int


@dataclass(frozen=True, slots=True)
class Choice:
    """
    What the choose step concluded.

    :ivar ChoiceOutcome outcome: Best point, no gain or none feasible.
    :ivar Candidate | None candidate: The best candidate; required when
        the outcome is BEST, otherwise None.
    :ivar float | None gain: The predicted gain of the objective over the
        baseline, or None when there is no candidate.
    :ivar float | None noise_bar: The noise bar the gain was compared
        with, or None.
    :ivar tuple[str, ...] warnings: Curvature, edge of range or drift
        notes, in plain text.
    """

    outcome: ChoiceOutcome
    candidate: Candidate | None
    gain: float | None
    noise_bar: float | None
    warnings: tuple[str, ...]

    def __post_init__(self) -> None:
        """
        Validate the choice.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a BEST outcome has no candidate.
        """
        if self.outcome is ChoiceOutcome.BEST and self.candidate is None:
            raise ValueError("a BEST choice needs a candidate")


@dataclass(frozen=True, slots=True)
class MeasuredPoint:
    """
    A design point seen only through its measured runs.

    :ivar tuple[float, ...] coded: The coded point.
    :ivar tuple[tuple[str, float], ...] means: (response, mean) pairs.
    :ivar int runs: How many usable runs gave the means, 1 or more.
    :ivar bool within_limits: Whether the means meet every limit.
    """

    coded: tuple[float, ...]
    means: tuple[tuple[str, float], ...]
    runs: int
    within_limits: bool


@dataclass(frozen=True, slots=True)
class ConfirmVerdict:
    """
    Whether a confirmation run backs the chosen point.

    :ivar bool passed: True only when every check passed.
    :ivar tuple[str, ...] failures: One plain-text line per failed check;
        empty when `passed`.
    """

    passed: bool
    failures: tuple[str, ...]
