"""The tune tool bundle: the callables the `crisol tune` commands call.

The CLI pieces (plan, run and noise, report and choose, confirm and apply)
are written against `TuneTools`, with fake tools built by hand in their
tests. The service pieces implement the callables, and `bootstrap.py`
builds a `TuneTools` from them (Phase 7 integration). This module holds
only types and one helper; it has no behavior of its own.

Every tool takes the experiment file path first and raises `TuneError`
with a message a person can read when it cannot do its job (an invalid
file names the field).

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import NoReturn

from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    Choice,
    ConfirmVerdict,
    CurvatureTest,
    DesignPlan,
    FittedModel,
    MeasuredPoint,
    Repeatability,
    Residuals,
    RunRecord,
)


class TuneError(Exception):
    """
    A tune command cannot continue. The message is for the user.

    Services turn loader, store and preset errors into this one so the CLI
    catches a single type.
    """


class StopReason(StrEnum):
    """
    Why a block of runs ended.

    :cvar FINISHED: Every run of the block is done.
    :cvar INTERRUPTED: The user pressed Ctrl-C.
    :cvar TIME_BUDGET: The `--max-minutes` budget ran out.
    """

    FINISHED = "finished"
    INTERRUPTED = "interrupted"
    TIME_BUDGET = "time_budget"


@dataclass(frozen=True, slots=True)
class PlanReport:
    """
    What `tune plan` prints.

    :ivar str experiment: The experiment name.
    :ivar str model: The model id.
    :ivar DesignPlan plan: The generated design.
    :ivar int runs_done: Runs already recorded in the results folder.
    :ivar float minutes_estimate: The estimated total time in minutes.
    :ivar tuple[str, ...] invalid_corners: One plain-text line per corner
        that cannot be run (invalid pair or does not fit the card).
    :ivar tuple[str, ...] warnings: Known no-op factors and similar.
    :ivar str | None leftover_preset: The id of a scratch preset left by a
        crash, or None.
    :ivar Path results_dir: The folder that holds the results.
    """

    experiment: str
    model: str
    plan: DesignPlan
    runs_done: int
    minutes_estimate: float
    invalid_corners: tuple[str, ...]
    warnings: tuple[str, ...]
    leftover_preset: str | None
    results_dir: Path


@dataclass(frozen=True, slots=True)
class RunEstimate:
    """
    What the user is told before a run starts.

    :ivar int runs: How many runs will be executed, zero or more.
    :ivar float minutes: The estimated time in minutes, zero or more.
    :ivar int | None block: The block, or None when not block-based.
    :ivar tuple[str, ...] responses: The responses the experiment asked
        for, so a run line can say "unavailable" for one nobody measured.
        Empty when not known.
    """

    runs: int
    minutes: float
    block: int | None
    responses: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """
        Validate the estimate.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a number is negative. The message names the
            field.
        """
        if self.runs < 0:
            raise ValueError("runs must be zero or more")
        if self.minutes < 0:
            raise ValueError("minutes must be zero or more")


@dataclass(frozen=True, slots=True)
class BlockResult:
    """
    What a block run did.

    :ivar int block: The block that ran, 1 or more.
    :ivar tuple[RunRecord, ...] done: The runs recorded in this call.
    :ivar int remaining: Runs of the block still to do, zero or more.
    :ivar StopReason stopped_by: Why the call ended.
    :ivar RunRecord | None feasibility: The worst-corner run made first in
        this call, because it had no record yet; it is one of the
        design's own runs and is not in `done`. None when it was not
        needed.
    """

    block: int
    done: tuple[RunRecord, ...]
    remaining: int
    stopped_by: StopReason
    feasibility: RunRecord | None = None

    def __post_init__(self) -> None:
        """
        Validate the result.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If `remaining` is negative.
        """
        if self.remaining < 0:
            raise ValueError("remaining must be zero or more")


@dataclass(frozen=True, slots=True)
class NoiseReport:
    """
    What `tune noise` prints.

    :ivar tuple[Repeatability, ...] repeatability: One entry per
        response.
    :ivar int runs: How many baseline runs were made.
    :ivar tuple[str, ...] responses: The responses the experiment asked
        for; one with no entry in `repeatability` is reported as
        unavailable. Empty when not known.
    """

    repeatability: tuple[Repeatability, ...]
    runs: int
    responses: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ResponseAnalysis:
    """
    The analysis of one response.

    :ivar FittedModel model: The fitted model, with its effects.
    :ivar CurvatureTest | None curvature: The curvature test, or None
        when the design has no center points.
    :ivar Residuals | None residuals: The residuals against run order, or
        None when there are too few runs.
    """

    model: FittedModel
    curvature: CurvatureTest | None
    residuals: Residuals | None


@dataclass(frozen=True, slots=True)
class AnalysisReport:
    """
    What `tune report` prints.

    :ivar str experiment: The experiment name.
    :ivar int | None resolution: The design resolution, or None for a full
        design.
    :ivar int runs_used: Usable runs in the fit.
    :ivar int runs_excluded: Failed and dirty runs left out.
    :ivar tuple[ResponseAnalysis, ...] analyses: One per response.
    :ivar tuple[str, ...] notes: Plain-text notes (approximate curvature,
        drift, short runs are hints).
    """

    experiment: str
    resolution: int | None
    runs_used: int
    runs_excluded: int
    analyses: tuple[ResponseAnalysis, ...]
    notes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ChooseReport:
    """
    What `tune choose` prints.

    :ivar str experiment: The experiment name.
    :ivar Choice choice: The conclusion.
    :ivar tuple[tuple[str, float], ...] baseline: (response, value) of the
        baseline, from measured runs.
    :ivar tuple[MeasuredPoint, ...] pareto: The non-dominated measured
        points, flagged "measured, not modeled".
    :ivar MeasuredPoint | None best_measured: The best measured point
        within the limits, or None.
    :ivar RunSetting | None setting: The settings of the chosen candidate
        decoded to flags and context, or None when nothing was chosen.
    :ivar tuple[str, ...] factor_names: The factor names, in the order of
        every coded point; empty when not given (points print unnamed).
    :ivar tuple[str, ...] responses: Every response the experiment asked
        for, measured or not, so one that nobody measured can be shown as
        unavailable; empty when not given.
    """

    experiment: str
    choice: Choice
    baseline: tuple[tuple[str, float], ...]
    pareto: tuple[MeasuredPoint, ...]
    best_measured: MeasuredPoint | None
    setting: RunSetting | None
    factor_names: tuple[str, ...] = ()
    responses: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class GuardOutcome:
    """
    The result of the quality guard.

    :ivar str suite: The eval suite used.
    :ivar int items: Items per entry.
    :ivar int better: Items the candidate got right and the baseline did
        not.
    :ivar int worse: Items the baseline got right and the candidate did
        not.
    :ivar float | None p_value: The sign test p-value for "worse", or None
        when there were no differences.
    :ivar bool loss: True when the test found a loss (veto).
    """

    suite: str
    items: int
    better: int
    worse: int
    p_value: float | None
    loss: bool


@dataclass(frozen=True, slots=True)
class ConfirmReport:
    """
    What `tune confirm` prints.

    :ivar ConfirmVerdict verdict: Whether the confirmation passed.
    :ivar tuple[RunRecord, ...] records: The confirmation runs (best and
        baseline).
    :ivar GuardOutcome | None guard: The quality guard result, or None
        when it was not reached.
    """

    verdict: ConfirmVerdict
    records: tuple[RunRecord, ...]
    guard: GuardOutcome | None


@dataclass(frozen=True, slots=True)
class ApplyPreview:
    """
    What `tune apply` shows before it asks.

    :ivar str preset_id: The preset id that would be written, such as
        `qwen3-1.7b-q8_0:fast`.
    :ivar RunSetting setting: The flags and context it would carry.
    :ivar tuple[str, ...] evidence: Plain-text lines: the confirmation
        numbers and the file hash that back it.
    """

    preset_id: str
    setting: RunSetting
    evidence: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """
    What `tune apply` did.

    :ivar str preset_id: The preset that was written.
    :ivar Path applied_csv: The `applied.csv` row's file.
    """

    preset_id: str
    applied_csv: Path


type ProgressFn = Callable[[RunRecord], None]
type PlanFn = Callable[[Path], PlanReport]
type EstimateRunFn = Callable[[Path, int | None], RunEstimate]
type RunBlockFn = Callable[
    [Path, int | None, float | None, ProgressFn], BlockResult
]
type EstimateFn = Callable[[Path], RunEstimate]
type RunNoiseFn = Callable[[Path, ProgressFn], NoiseReport]
type ReportFn = Callable[[Path], AnalysisReport]
type ChooseFn = Callable[[Path], ChooseReport]
type ConfirmFn = Callable[[Path, ProgressFn], ConfirmReport]
type ApplyPreviewFn = Callable[[Path, str], ApplyPreview]
type ApplyFn = Callable[[Path, str], ApplyResult]


@dataclass(frozen=True, slots=True)
class TuneTools:
    """
    Every callable the `crisol tune` commands use.

    Each takes the experiment file path first. A tool raises `TuneError`
    for any failure a person can act on.

    :ivar PlanFn plan: `tune plan`: validate and describe the design.
    :ivar EstimateRunFn estimate_run: Runs and minutes of one block
        (path, block or None for the next one with runs left).
    :ivar RunBlockFn run_block: `tune run`: (path, block or None,
        max minutes or None, progress callback) runs one block, resuming.
    :ivar EstimateFn estimate_noise: Runs and minutes of the noise run.
    :ivar RunNoiseFn run_noise: `tune noise`: (path, progress callback).
    :ivar ReportFn report: `tune report`: effects, curvature, residuals.
    :ivar ChooseFn choose: `tune choose`: the best point; writes nothing.
    :ivar EstimateFn estimate_confirm: Runs and minutes of the
        confirmation.
    :ivar ConfirmFn confirm: `tune confirm`: (path, progress callback).
    :ivar ApplyPreviewFn apply_preview: What `tune apply` would write
        (path, preset name); raises `TuneError` without a passing
        confirmation.
    :ivar ApplyFn apply: `tune apply`: (path, preset name) writes the
        preset and records the evidence; never overwrites.
    """

    plan: PlanFn
    estimate_run: EstimateRunFn
    run_block: RunBlockFn
    estimate_noise: EstimateFn
    run_noise: RunNoiseFn
    report: ReportFn
    choose: ChooseFn
    estimate_confirm: EstimateFn
    confirm: ConfirmFn
    apply_preview: ApplyPreviewFn
    apply: ApplyFn


def unavailable_tools() -> TuneTools:
    """
    Build a bundle in which every tool refuses to run.

    :returns: A bundle whose callables raise `TuneError` naming the tool.
        Tests and the first wiring replace the tools they need.
    :rtype: TuneTools
    """
    return TuneTools(
        plan=refuse("plan"),
        estimate_run=refuse("estimate_run"),
        run_block=refuse("run_block"),
        estimate_noise=refuse("estimate_noise"),
        run_noise=refuse("run_noise"),
        report=refuse("report"),
        choose=refuse("choose"),
        estimate_confirm=refuse("estimate_confirm"),
        confirm=refuse("confirm"),
        apply_preview=refuse("apply_preview"),
        apply=refuse("apply"),
    )


def refuse(name: str) -> Callable[..., NoReturn]:
    """
    Build a tool that always fails.

    :param str name: The tool name for the message.
    :returns: A callable that raises `TuneError`.
    :rtype: Callable[..., NoReturn]
    """

    def tool(*args: object) -> NoReturn:
        """
        Fail because the tool is not wired.

        :param object args: Ignored.
        :returns: Never returns.
        :rtype: NoReturn
        :raises TuneError: Always.
        """
        del args
        raise TuneError(f"{name} is not available in this build")

    return tool
