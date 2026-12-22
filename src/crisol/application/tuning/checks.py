"""Checks on a design before any run (Phase 7).

`check_design` finds the corners that cannot be run (settings that cannot
all be true at once), counts the runs and estimates the time. It uses only
what the settings say: a flag that is not in a setting is not judged.
"""

from dataclasses import dataclass

from crisol.application.cpu_flags import split_flag_line
from crisol.application.tuning.decode import decode_run
from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import DesignPlan, PlannedRun

BATCH_FLAGS = ("--batch-size", "-b")
UBATCH_FLAGS = ("--ubatch-size", "-ub")
FLASH_FLAGS = ("--flash-attn", "-fa")
V_CACHE_FLAGS = ("--cache-type-v", "-ctv")
FLASH_OFF = ("off", "0", "false")
UNQUANTIZED = ("f16", "bf16", "f32")
# A decode shorter than this misses part of the power rise (moving mean).
SHORT_DECODE_S = 10.0


@dataclass(frozen=True, slots=True)
class TimeModel:
    """
    A rough cost of one run, until the spikes measure it.

    :ivar float overhead_s: Seconds to apply the settings and reload.
    :ivar float tokens_per_s: The assumed generation speed.
    """

    overhead_s: float = 30.0
    tokens_per_s: float = 100.0


@dataclass(frozen=True, slots=True)
class DesignChecks:
    """
    What `tune plan` learns from the design alone.

    :ivar int runs: How many runs the plan has.
    :ivar float minutes: The estimated total time in minutes.
    :ivar tuple[float, ...] minutes_per_block: The estimate of each
        block, in block order.
    :ivar tuple[str, ...] invalid_corners: One line per corner that
        cannot be run.
    :ivar tuple[str, ...] warnings: Plain-text cautions.
    """

    runs: int
    minutes: float
    minutes_per_block: tuple[float, ...]
    invalid_corners: tuple[str, ...]
    warnings: tuple[str, ...]


def check_design(
    experiment: Experiment,
    plan: DesignPlan,
    timing: TimeModel = TimeModel(),
) -> DesignChecks:
    """
    Check a design.

    :param Experiment experiment: The experiment.
    :param DesignPlan plan: Its design.
    :param TimeModel timing: The cost of one run.
    :returns: The run count, the time estimate and the problems.
    :rtype: DesignChecks
    """
    per_block = tuple(
        estimate_minutes(experiment, count, timing)
        for count in block_sizes(plan)
    )
    return DesignChecks(
        runs=len(plan.runs),
        minutes=sum(per_block),
        minutes_per_block=per_block,
        invalid_corners=invalid_corners(experiment, plan),
        warnings=design_warnings(experiment, per_block, timing),
    )


def block_sizes(plan: DesignPlan) -> tuple[int, ...]:
    """
    Count the runs of each block.

    :param DesignPlan plan: The design.
    :returns: The counts for blocks 1 to `plan.blocks`.
    :rtype: tuple[int, ...]
    """
    blocks = [run.block for run in plan.runs]
    return tuple(blocks.count(b) for b in range(1, plan.blocks + 1))


def estimate_minutes(
    experiment: Experiment, runs: int, timing: TimeModel = TimeModel()
) -> float:
    """
    Estimate the time of some runs.

    :param Experiment experiment: The experiment (its measurement).
    :param int runs: How many runs.
    :param TimeModel timing: The cost of one run.
    :returns: Minutes; a run is its overhead plus every request (warmup
        included) at the assumed speed.
    :rtype: float
    """
    measurement = experiment.measurement
    requests = measurement.warmup_requests + measurement.requests
    generating = requests * measurement.max_tokens / timing.tokens_per_s
    return runs * (timing.overhead_s + generating) / 60


def invalid_corners(
    experiment: Experiment, plan: DesignPlan
) -> tuple[str, ...]:
    """
    List the runs of the plan that cannot be run.

    :param Experiment experiment: The experiment.
    :param DesignPlan plan: Its design.
    :returns: One line per distinct coded point, in plan order.
    :rtype: tuple[str, ...]
    """
    lines: list[str] = []
    seen: set[tuple[float, ...]] = set()
    for run in sorted(plan.runs, key=lambda r: r.order):
        if run.coded in seen:
            continue
        seen.add(run.coded)
        reasons = invalid_reasons(decode_run(experiment, run.coded))
        lines += [point_line(plan, run, reason) for reason in reasons]
    return tuple(lines)


def point_line(plan: DesignPlan, run: PlannedRun, reason: str) -> str:
    """
    Write the line for one invalid point.

    :param DesignPlan plan: The design (for the factor names).
    :param PlannedRun run: A run at the point.
    :param str reason: Why it cannot run.
    :returns: A line such as `corner 4 (a=+1, b=-1): reason`.
    :rtype: str
    """
    values = ", ".join(
        f"{name}={coded_text(value)}"
        for name, value in zip(plan.factor_names, run.coded, strict=True)
    )
    name = f"corner {run.std_order}" if run.std_order else "center point"
    return f"{name} ({values}): {reason}"


def coded_text(value: float) -> str:
    """
    Write a coded value.

    :param float value: The value.
    :returns: `+1`, `-1` or `0`.
    :rtype: str
    """
    return f"{value:+g}" if value else "0"


def invalid_reasons(setting: RunSetting) -> list[str]:
    """
    Find the settings that cannot all be true at once.

    :param RunSetting setting: The decoded setting.
    :returns: One sentence per problem, empty when none is seen.
    :rtype: list[str]
    """
    values = flag_values(setting)
    reasons: list[str] = []
    batch = number_of(values, BATCH_FLAGS)
    ubatch = number_of(values, UBATCH_FLAGS)
    if batch is not None and ubatch is not None and ubatch > batch:
        reasons.append(f"ubatch {ubatch} is above batch {batch}")
    cache = first_of(values, V_CACHE_FLAGS)
    flash = first_of(values, FLASH_FLAGS)
    quantized = cache is not None and cache not in UNQUANTIZED
    if quantized and flash in FLASH_OFF:
        reasons.append(
            f"a quantized V cache ({cache}) needs flash attention, "
            "which is off"
        )
    return reasons


def flag_values(setting: RunSetting) -> dict[str, str]:
    """
    Read `flag value` and `flag=value` lines into a mapping.

    The last line wins.

    :param RunSetting setting: The setting.
    :returns: Flag name to its value; a flag without a value maps to an
        empty string.
    :rtype: dict[str, str]
    """
    values: dict[str, str] = {}
    for line in setting.flags:
        name, value = split_flag_line(line)
        values[name] = value
    return values


def first_of(values: dict[str, str], names: tuple[str, ...]) -> str | None:
    """
    Find the value of a flag under any of its spellings.

    :param dict[str, str] values: The flags.
    :param tuple[str, ...] names: The spellings.
    :returns: The value, or None when the flag is absent.
    :rtype: str | None
    """
    for name in names:
        if name in values:
            return values[name]
    return None


def number_of(values: dict[str, str], names: tuple[str, ...]) -> int | None:
    """
    Find an integer flag value.

    :param dict[str, str] values: The flags.
    :param tuple[str, ...] names: The spellings.
    :returns: The number, or None when absent or not an integer.
    :rtype: int | None
    """
    text = first_of(values, names)
    return int(text) if text is not None and text.isdigit() else None


def design_warnings(
    experiment: Experiment,
    per_block: tuple[float, ...],
    timing: TimeModel,
) -> tuple[str, ...]:
    """
    Write the cautions about the layout.

    :param Experiment experiment: The experiment.
    :param tuple[float, ...] per_block: The minutes of each block.
    :param TimeModel timing: The assumed speed, for the energy caution.
    :returns: The warnings.
    :rtype: tuple[str, ...]
    """
    sitting = experiment.measurement.block_minutes
    warnings = [
        f"block {number} takes about {minutes:.0f} min, "
        f"over the {sitting} min sitting"
        for number, minutes in enumerate(per_block, start=1)
        if minutes > sitting
    ]
    if experiment.design.center_points == 0:
        warnings.append("no center points: curvature cannot be tested")
    warnings += energy_warnings(experiment, timing)
    return tuple(warnings)


def energy_warnings(experiment: Experiment, timing: TimeModel) -> list[str]:
    """
    Warn when requests are short enough for energy to read low.

    The power reading is a moving mean over about 2.4 s, so a short
    decode misses part of the power rise (phase-7b-checks.md, section 3).

    :param Experiment experiment: The experiment.
    :param TimeModel timing: The assumed speed.
    :returns: One line, or none when energy is not a response or the
        decode is expected to last 10 s or more.
    :rtype: list[str]
    """
    if "energy_j_per_token" not in experiment.responses:
        return []
    seconds = experiment.measurement.max_tokens / timing.tokens_per_s
    if seconds >= SHORT_DECODE_S:
        return []
    return [
        f"max_tokens {experiment.measurement.max_tokens} lasts about "
        f"{seconds:.1f} s at {timing.tokens_per_s:g} tokens/s, under "
        f"{SHORT_DECODE_S:g} s: energy per token reads low for short "
        "requests"
    ]
