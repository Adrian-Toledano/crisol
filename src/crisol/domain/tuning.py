"""Tuning entities: what an experiment file says (Phase 7, ADR-0035).

An `Experiment` names a model, a task, the factors to vary, the responses
to measure, ONE objective with limits, the design and a quality guard. All
types here are frozen and hold only plain values. The loader that builds
them from a file is `crisol.config.experiment_file`; the design, analysis
and runner pieces take them as input.
"""

from dataclasses import dataclass
from enum import StrEnum

from crisol.domain.evals import EVAL_SUITES

CONTEXT_KEY = "context_length"
BLOCK_MODES = ("replicate",)
GUARD_TESTS = ("sign",)


class FactorKind(StrEnum):
    """
    How a factor takes its two levels.

    :cvar NUMERIC: A number between `low` and `high`.
    :cvar CATEGORICAL: One of two named levels.
    """

    NUMERIC = "numeric"
    CATEGORICAL = "categorical"


class Scale(StrEnum):
    """
    How a numeric factor is coded between its low and high values.

    :cvar LINEAR: The center is the arithmetic midpoint.
    :cvar LOG: The center is the geometric midpoint.
    """

    LINEAR = "linear"
    LOG = "log"


class Goal(StrEnum):
    """
    The direction a response should move.

    :cvar MAXIMIZE: Higher is better.
    :cvar MINIMIZE: Lower is better.
    """

    MAXIMIZE = "maximize"
    MINIMIZE = "minimize"


class Comparator(StrEnum):
    """
    The side of a limit that is allowed.

    :cvar LE: The response must be at most the bound.
    :cvar GE: The response must be at least the bound.
    """

    LE = "<="
    GE = ">="


class DesignType(StrEnum):
    """
    The family of the two-level design.

    :cvar FULL: Every corner of the factor box.
    :cvar FRACTION: A half-fraction chosen by generators.
    """

    FULL = "full"
    FRACTION = "fraction"


class Source(StrEnum):
    """
    Where a response comes from.

    :cvar REQUEST: Timings the server reports for a request, or the
        client clock.
    :cvar SENSOR: The GPU sensor, read while the model generates.
    :cvar DERIVED: Computed from other measured values of the same run.
    :cvar COMPUTED: Computed from the model file and the settings, not
        measured.
    """

    REQUEST = "request"
    SENSOR = "sensor"
    DERIVED = "derived"
    COMPUTED = "computed"


class NoiseClass(StrEnum):
    """
    How noisy a response is expected to be, from the Phase 6 spikes.

    :cvar NONE: Deterministic (computed).
    :cvar LOW: Spread of about one percent.
    :cvar MEDIUM: Visible run-to-run spread.
    :cvar HIGH: Too noisy to rank small effects.
    """

    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Summary(StrEnum):
    """
    How many readings of one run become one number.

    :cvar MEDIAN: The median over the measured requests.
    :cvar MEAN: The mean of the decode-phase samples.
    :cvar MAX: The maximum of the decode-phase samples.
    :cvar NONE: There is one reading, or the value is computed.
    """

    MEDIAN = "median"
    MEAN = "mean"
    MAX = "max"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class Level:
    """
    One level of a categorical factor.

    :ivar str name: The label used in files and tables, not blank.
    :ivar tuple[str, ...] flags: The raw llama-server flag lines this
        level sets, such as `"--cache-type-k f16"`. Several lines are
        linked flags that always change together. None of them is blank.
    """

    name: str
    flags: tuple[str, ...]

    def __post_init__(self) -> None:
        """
        Validate the level.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the name or a flag line is blank. The
            message names the field.
        """
        if not self.name.strip():
            raise ValueError("name must not be blank")
        if any(not line.strip() for line in self.flags):
            raise ValueError("flags must not hold a blank line")


@dataclass(frozen=True, slots=True)
class Factor:
    """
    One setting to vary, with two levels.

    A numeric factor sets either one llama-server flag (`flag`) or the
    preset's context length (`key="context_length"`). A categorical
    factor carries its two levels, each with its own flag lines.

    :ivar str name: An identifier (letters, digits, underscore), used as a
        column name in the results.
    :ivar FactorKind kind: Numeric or categorical.
    :ivar float | None low: Numeric only: the low level, above zero when
        `scale` is `LOG`.
    :ivar float | None high: Numeric only: the high level, above `low`.
    :ivar Scale scale: Numeric only: how the center is computed.
    :ivar str | None flag: Numeric only: the flag that gets the value,
        starting with a dash. Exactly one of `flag` and `key` is set.
    :ivar str | None key: Numeric only: the preset key that gets the
        value; only `"context_length"` exists.
    :ivar bool integer: Numeric only: round the decoded value to an
        integer.
    :ivar tuple[Level, ...] levels: Categorical only: exactly two levels
        with different names; the first is coded -1 and the second +1.
    """

    name: str
    kind: FactorKind
    low: float | None = None
    high: float | None = None
    scale: Scale = Scale.LINEAR
    flag: str | None = None
    key: str | None = None
    integer: bool = True
    levels: tuple[Level, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the factor.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid for the kind. The
            message names the field.
        """
        if not self.name.isidentifier():
            raise ValueError("name must be an identifier")
        if self.kind is FactorKind.NUMERIC:
            self._check_numeric()
        else:
            self._check_categorical()

    def _check_numeric(self) -> None:
        """
        Validate the fields of a numeric factor.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a numeric field is missing or invalid.
        """
        if self.levels:
            raise ValueError("levels are for a categorical factor")
        if (self.flag is None) == (self.key is None):
            raise ValueError("flag or key: set exactly one")
        if self.flag is not None and not self.flag.startswith("-"):
            raise ValueError("flag must start with a dash")
        if self.key is not None and self.key != CONTEXT_KEY:
            raise ValueError(f"key must be {CONTEXT_KEY}")
        self._check_range()

    def _check_range(self) -> None:
        """
        Validate `low`, `high` and `scale` of a numeric factor.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a bound is missing, the range is empty or a
            log scale starts at or below zero.
        """
        if self.low is None:
            raise ValueError("low is required")
        if self.high is None or self.high <= self.low:
            raise ValueError("high must be above low")
        if self.scale is Scale.LOG and self.low <= 0:
            raise ValueError("low must be above zero on a log scale")

    def _check_categorical(self) -> None:
        """
        Validate the fields of a categorical factor.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If it does not have two distinct levels or
            carries numeric fields.
        """
        names = {level.name for level in self.levels}
        if len(self.levels) != 2 or len(names) != 2:
            raise ValueError("levels must be two with different names")
        numeric_fields = (self.low, self.high, self.flag, self.key)
        if any(value is not None for value in numeric_fields):
            raise ValueError("low, high, flag and key are numeric only")


@dataclass(frozen=True, slots=True)
class Limit:
    """
    A bound on a response that a candidate must respect.

    :ivar str response: The response name, not blank.
    :ivar Comparator comparator: Which side is allowed.
    :ivar float bound: The bound.
    """

    response: str
    comparator: Comparator
    bound: float

    def __post_init__(self) -> None:
        """
        Validate the limit.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the response name is blank.
        """
        if not self.response.strip():
            raise ValueError("response must not be blank")


@dataclass(frozen=True, slots=True)
class Objective:
    """
    What to optimize: one response, with limits on others.

    :ivar str response: The response to maximize or minimize, not blank.
    :ivar Goal goal: The direction.
    :ivar tuple[Limit, ...] limits: The limits a candidate must meet. May
        be empty.
    """

    response: str
    goal: Goal
    limits: tuple[Limit, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the objective.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the response name is blank.
        """
        if not self.response.strip():
            raise ValueError("response must not be blank")


@dataclass(frozen=True, slots=True)
class Design:
    """
    How the runs are laid out (the `design:` part of the file).

    :ivar DesignType type: Full or fraction.
    :ivar int center_points: Center runs added per design, zero or more.
    :ivar int replicates: Times each corner is run, one or more. One
        replicate is one block.
    :ivar str block: How blocks are cut; only `"replicate"`.
    :ivar tuple[str, ...] generators: For a fraction, the generator
        words such as `"D=ABC"`; empty means the standard fraction.
    """

    type: DesignType
    center_points: int = 2
    replicates: int = 2
    block: str = "replicate"
    generators: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the design.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a count is out of range or the block mode
            is unknown. The message names the field.
        """
        if self.center_points < 0:
            raise ValueError("center_points must be zero or more")
        if self.replicates < 1:
            raise ValueError("replicates must be at least 1")
        if self.block not in BLOCK_MODES:
            raise ValueError(f"block must be one of {BLOCK_MODES}")


@dataclass(frozen=True, slots=True)
class Measurement:
    """
    How one run is measured (the `measurement:` part of the file).

    :ivar str case: A case name of `config/bench/prompts.yaml`, not blank.
    :ivar int max_tokens: The longest reply, at least 1.
    :ivar int requests: Measured requests per run, at least 1.
    :ivar int warmup_requests: Requests discarded first, zero or more.
    :ivar float sample_every_s: Seconds between sensor reads, above 0.
    :ivar float cooldown_gpu_temp_c: Wait until the GPU is under this
        temperature, above 0.
    :ivar float cooldown_timeout_s: The longest cooldown wait in seconds,
        zero or more.
    :ivar int abort_if_foreign_gpu_mb_over: A run starts dirty when other
        programs hold more than this much GPU memory, zero or more.
    :ivar int block_minutes: The length of one sitting, at least 1.
    """

    case: str
    max_tokens: int = 512
    requests: int = 3
    warmup_requests: int = 1
    sample_every_s: float = 0.25
    cooldown_gpu_temp_c: float = 55.0
    cooldown_timeout_s: float = 120.0
    abort_if_foreign_gpu_mb_over: int = 300
    block_minutes: int = 20

    def __post_init__(self) -> None:
        """
        Validate the measurement.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is out of range. The message names
            the field.
        """
        if not self.case.strip():
            raise ValueError("case must not be blank")
        self._check_counts()
        self._check_waits()

    def _check_counts(self) -> None:
        """
        Validate the integer fields.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If an integer is below its floor.
        """
        if self.max_tokens < 1:
            raise ValueError("max_tokens must be at least 1")
        if self.requests < 1:
            raise ValueError("requests must be at least 1")
        if self.warmup_requests < 0:
            raise ValueError("warmup_requests must be zero or more")
        if self.abort_if_foreign_gpu_mb_over < 0:
            raise ValueError("abort_if_foreign_gpu_mb_over must be >= 0")
        if self.block_minutes < 1:
            raise ValueError("block_minutes must be at least 1")

    def _check_waits(self) -> None:
        """
        Validate the time and temperature fields.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is out of range.
        """
        if self.sample_every_s <= 0:
            raise ValueError("sample_every_s must be above 0")
        if self.cooldown_gpu_temp_c <= 0:
            raise ValueError("cooldown_gpu_temp_c must be above 0")
        if self.cooldown_timeout_s < 0:
            raise ValueError("cooldown_timeout_s must be zero or more")


@dataclass(frozen=True, slots=True)
class Guard:
    """
    The quality check a candidate must pass (the `guard:` part).

    :ivar str suite: The eval suite of `bench eval`; one of the names in
        `crisol.domain.evals.EVAL_SUITES`.
    :ivar str test: The paired test; only `"sign"`.
    :ivar int items: How many items per entry, at least 1. Fixed at 20 in
        V1.
    :ivar bool think: Whether the model thinks during the guard; False
        is the fast mode (`--no-think`).
    """

    suite: str
    test: str = "sign"
    items: int = 20
    think: bool = False

    def __post_init__(self) -> None:
        """
        Validate the guard.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the suite or test is unknown or the item
            count is below 1.
        """
        if self.suite not in EVAL_SUITES:
            raise ValueError(f"suite must be one of {EVAL_SUITES}")
        if self.test not in GUARD_TESTS:
            raise ValueError(f"test must be one of {GUARD_TESTS}")
        if self.items < 1:
            raise ValueError("items must be at least 1")


@dataclass(frozen=True, slots=True)
class RunSetting:
    """
    The server settings of one run, ready for a scratch preset.

    :ivar tuple[str, ...] flags: Raw flag lines, none blank. Later lines
        are appended after the base flags of the model.
    :ivar int | None context_length: The context window in tokens, or
        None to keep the model's own.
    """

    flags: tuple[str, ...]
    context_length: int | None = None

    def __post_init__(self) -> None:
        """
        Validate the setting.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a flag line is blank or the context is
            below 1.
        """
        if any(not line.strip() for line in self.flags):
            raise ValueError("flags must not hold a blank line")
        if self.context_length is not None and self.context_length < 1:
            raise ValueError("context_length must be at least 1")


@dataclass(frozen=True, slots=True)
class Response:
    """
    One output that can be measured or computed (a catalog entry).

    :ivar str name: An identifier, used as a column name.
    :ivar str label: A short text for tables, not blank.
    :ivar str unit: The unit, such as `"tok/s"`; may be empty.
    :ivar Goal goal: The usual direction when nothing else is said.
    :ivar Source source: Where the value comes from.
    :ivar NoiseClass noise: The expected noise.
    :ivar Summary summary: How readings of a run become one number.
    """

    name: str
    label: str
    unit: str
    goal: Goal
    source: Source
    noise: NoiseClass
    summary: Summary

    def __post_init__(self) -> None:
        """
        Validate the response.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the name is not an identifier or the label
            is blank.
        """
        if not self.name.isidentifier():
            raise ValueError("name must be an identifier")
        if not self.label.strip():
            raise ValueError("label must not be blank")


@dataclass(frozen=True, slots=True)
class Experiment:
    """
    A whole experiment file, validated.

    :ivar str name: The experiment name, not blank.
    :ivar str model: The model id, not blank.
    :ivar str task: What the model is tuned for (such as `"chat"`), not
        blank.
    :ivar int seed: The seed for the run-order randomization.
    :ivar tuple[Factor, ...] factors: One or more factors with different
        names.
    :ivar tuple[str, ...] responses: The names of the responses to
        record, one or more, without repeats. The objective and every
        limit refer to one of them.
    :ivar Objective objective: What to optimize.
    :ivar Design design: The layout of the runs.
    :ivar Measurement measurement: How a run is measured.
    :ivar Guard guard: The quality check.
    :ivar str file_hash: The SHA-256 hex digest of the file's contents;
        the first 8 characters name the results folder. Not blank.
    :ivar RunSetting | None baseline: The settings to compare against,
        or None for the model's current settings.
    """

    name: str
    model: str
    task: str
    seed: int
    factors: tuple[Factor, ...]
    responses: tuple[str, ...]
    objective: Objective
    design: Design
    measurement: Measurement
    guard: Guard
    file_hash: str
    baseline: RunSetting | None = None

    def __post_init__(self) -> None:
        """
        Validate the experiment.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a name is blank, the factors or responses
            are empty or repeat, or the objective or a limit refers to a
            response that is not listed.
        """
        for field in ("name", "model", "task", "file_hash"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} must not be blank")
        self._check_factors()
        self._check_responses()

    @property
    def factor_names(self) -> tuple[str, ...]:
        """
        The factor names in file order.

        :returns: The names; this order is the order of every coded tuple.
        :rtype: tuple[str, ...]
        """
        return tuple(factor.name for factor in self.factors)

    def _check_factors(self) -> None:
        """
        Validate the factor list.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If it is empty or a name repeats.
        """
        if not self.factors:
            raise ValueError("factors must not be empty")
        if len(set(self.factor_names)) != len(self.factors):
            raise ValueError("factors must have different names")

    def _check_responses(self) -> None:
        """
        Validate the responses and what refers to them.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the list is empty or repeats, or the
            objective or a limit names an unlisted response.
        """
        if not self.responses:
            raise ValueError("responses must not be empty")
        if len(set(self.responses)) != len(self.responses):
            raise ValueError("responses must not repeat")
        if self.objective.response not in self.responses:
            raise ValueError("objective response must be in responses")
        for limit in self.objective.limits:
            if limit.response not in self.responses:
                raise ValueError("limit response must be in responses")
