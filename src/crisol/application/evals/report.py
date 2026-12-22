"""Rows of the eval report: one per model, preset, think switch and suite,
with the pass count, its 95 percent range and the change against the base.

Pure functions over `EvalResult`, so the numbers can be tested without rich
or files. A run is the rows that share a run id, a model, a preset, a think
switch and a suite: one `crisol bench eval` entry gives one run per suite.

The change against the base model compares two runs that may not share the
same items (for example one with `--limit`). It is the plain difference of
two rates, and `overlaps` says whether their ranges meet. It is not a test:
the paired comparison of `compare.py` is the one that can tell a real
difference.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from crisol.application.evals.compare import Rate, pass_rate
from crisol.application.evals.runner import TRUNCATED_PREFIX
from crisol.domain.evals import EvalResult, RunMode
from crisol.domain.models import PRESET_SEPARATOR

SMALL_RUN_ITEMS = 30
PERCENT = 100.0

RunKey = tuple[str, str, bool | None, str, str]
BaseKey = tuple[str, bool | None, str, str]


@dataclass(frozen=True, slots=True)
class EvalRun:
    """
    The results of one run.

    :ivar RunKey key: Model, preset, think switch, suite and run mode.
    :ivar tuple[EvalResult, ...] results: The run's results, in order.
    :ivar datetime at: The time of the run's last result.
    """

    key: RunKey
    results: tuple[EvalResult, ...]
    at: datetime


@dataclass(frozen=True, slots=True)
class EvalReportRow:
    """
    One line of the report.

    :ivar str model: The base model id.
    :ivar str preset: The preset name, empty for the base model.
    :ivar bool | None think: The thinking switch, None when unknown.
    :ivar str suite: The suite.
    :ivar Rate rate: The pass count, rate and 95 percent range.
    :ivar float | None mean_tokens: Mean completion tokens over the items
        that reported them, None when none did.
    :ivar str server_build: The llama.cpp build, empty when unknown.
    :ivar datetime at: When the run finished.
    :ivar float | None delta_points: The pass rate minus the base run's,
        in percentage points; None for a base row or without a base run.
    :ivar bool | None overlaps: Whether the range meets the base run's;
        None under the same conditions as `delta_points`.
    :ivar str mode: `quick`, `full`, or empty for rows of an older file.
    """

    model: str
    preset: str
    think: bool | None
    suite: str
    rate: Rate
    mean_tokens: float | None
    server_build: str
    at: datetime
    delta_points: float | None
    overlaps: bool | None
    mode: str = ""

    @property
    def small(self) -> bool:
        """
        Tell whether the run has too few items for a narrow range.

        :returns: True when the run has fewer than `SMALL_RUN_ITEMS`.
        :rtype: bool
        """
        return self.rate.n < SMALL_RUN_ITEMS


def build_eval_report(
    results: Sequence[EvalResult],
    models: Sequence[str] = (),
    suites: Sequence[str] = (),
    show_all: bool = False,
) -> tuple[EvalReportRow, ...]:
    """
    Build the report rows.

    A quick and a full run are different combinations, so one never hides
    the other. The base run of a preset run is the newest run of the base
    model, for the same suite, think switch and mode, that is not later
    than the preset run.

    :param Sequence[EvalResult] results: Every CSV row, in file order.
    :param Sequence[str] models: Keep only these base ids (or full ids);
        empty keeps all. Differences use the unfiltered runs.
    :param Sequence[str] suites: Keep only these suites; empty keeps all.
    :param bool show_all: List every run, not only the latest of each
        combination.
    :returns: The rows ordered by model, preset (base first), suite and
        think switch, oldest run first.
    :rtype: tuple[EvalReportRow, ...]
    """
    runs = split_runs(results)
    bases = base_runs(runs)
    picked = runs if show_all else latest_runs(runs)
    rows = [make_row(run, bases) for run in picked]
    wanted = [row for row in rows if keeps(row, models, suites)]
    return tuple(sorted(wanted, key=sort_key))


def margin_line(results: Sequence[EvalResult], total: int) -> str:
    """
    Say how much certainty a run gives: its size, its range, its cuts.

    :param Sequence[EvalResult] results: The results of one suite in one
        run, at least one.
    :param int total: Items the whole suite has.
    :returns: Text such as `ifeval sample: n=30 of 97, 95 percent range
        +-9 points, 2 truncated`; "sample" only when the run has fewer
        items than the suite, and `ifeval stopped early at n=12 of 97, ...`
        for rows of a run stopped by `--against`.
    :rtype: str
    """
    rate = pass_rate(results)
    half = round((rate.high - rate.low) / 2 * PERCENT)
    cut = sum(1 for r in results if r.detail.startswith(TRUNCATED_PREFIX))
    name = results[0].suite
    if results[0].mode == RunMode.QUICK_STOPPED:
        label = f"{name} stopped early at"
    elif rate.n < total:
        label = f"{name} sample:"
    else:
        label = f"{name}:"
    return (
        f"{label} n={rate.n} of {total}, 95 percent range +-{half} "
        f"points, {cut} truncated"
    )


def split_runs(results: Sequence[EvalResult]) -> list[EvalRun]:
    """
    Cut the rows into runs, by run id and combination.

    :param Sequence[EvalResult] results: Rows in file order.
    :returns: The runs, ordered by where each starts in the file.
    :rtype: list[EvalRun]
    """
    blocks: dict[tuple[str, RunKey], list[EvalResult]] = {}
    for result in results:
        blocks.setdefault((result.run_id, run_key(result)), []).append(result)
    return [
        EvalRun(key, tuple(block), max(r.at for r in block))
        for (_, key), block in blocks.items()
    ]


def run_key(result: EvalResult) -> RunKey:
    """
    Name the combination a result belongs to.

    :param EvalResult result: The result.
    :returns: Model, preset, think switch, suite and run mode.
    :rtype: RunKey
    """
    return (
        result.model,
        result.preset,
        result.think,
        result.suite,
        result.mode,
    )


def latest_runs(runs: Sequence[EvalRun]) -> list[EvalRun]:
    """
    Keep the newest run of each combination.

    :param Sequence[EvalRun] runs: Runs in file order.
    :returns: One run per combination.
    :rtype: list[EvalRun]
    """
    return list({run.key: run for run in runs}.values())


def base_runs(runs: Sequence[EvalRun]) -> dict[BaseKey, list[EvalRun]]:
    """
    Collect the base-model runs by model, think switch and suite.

    :param Sequence[EvalRun] runs: Runs in file order.
    :returns: The runs of each key, in file order.
    :rtype: dict[BaseKey, list[EvalRun]]
    """
    found: dict[BaseKey, list[EvalRun]] = {}
    for run in runs:
        model, preset, think, suite, mode = run.key
        if not preset:
            found.setdefault((model, think, suite, mode), []).append(run)
    return found


def make_row(
    run: EvalRun, bases: dict[BaseKey, list[EvalRun]]
) -> EvalReportRow:
    """
    Turn a run into a report row, with its difference to the base.

    :param EvalRun run: The run.
    :param dict[BaseKey, list[EvalRun]] bases: Base runs by key.
    :returns: The row.
    :rtype: EvalReportRow
    """
    model, preset, think, suite, mode = run.key
    rate = pass_rate(run.results)
    reference = find_base(run, bases)
    return EvalReportRow(
        model=model,
        preset=preset,
        think=think,
        suite=suite,
        rate=rate,
        mean_tokens=mean_tokens(run.results),
        server_build=last_build(run.results),
        at=run.at,
        delta_points=None
        if reference is None
        else (rate.rate - reference.rate) * PERCENT,
        overlaps=None if reference is None else ranges_meet(rate, reference),
        mode=mode,
    )


def find_base(
    run: EvalRun, bases: dict[BaseKey, list[EvalRun]]
) -> Rate | None:
    """
    Find the base run a preset run is compared with.

    :param EvalRun run: The preset run.
    :param dict[BaseKey, list[EvalRun]] bases: Base runs by key.
    :returns: The rate of the newest base run not later than `run`, or None
        for a base run or when there is none.
    :rtype: Rate | None
    """
    model, preset, think, suite, mode = run.key
    if not preset:
        return None
    earlier = [
        base
        for base in bases.get((model, think, suite, mode), [])
        if base.at <= run.at
    ]
    return pass_rate(earlier[-1].results) if earlier else None


def ranges_meet(a: Rate, b: Rate) -> bool:
    """
    Tell whether two 95 percent ranges have a point in common.

    :param Rate a: One rate.
    :param Rate b: The other rate.
    :returns: True when the ranges overlap, ends included.
    :rtype: bool
    """
    return a.low <= b.high and b.low <= a.high


def mean_tokens(results: Sequence[EvalResult]) -> float | None:
    """
    Average the completion tokens that are known.

    :param Sequence[EvalResult] results: The run.
    :returns: The mean, or None when no result reported tokens.
    :rtype: float | None
    """
    known = [
        r.completion_tokens for r in results if r.completion_tokens is not None
    ]
    return sum(known) / len(known) if known else None


def last_build(results: Sequence[EvalResult]) -> str:
    """
    Take the server build of the run.

    :param Sequence[EvalResult] results: The run.
    :returns: The last non-empty build, or empty when none is known.
    :rtype: str
    """
    builds = [r.server_build for r in results if r.server_build]
    return builds[-1] if builds else ""


def keeps(
    row: EvalReportRow, models: Sequence[str], suites: Sequence[str]
) -> bool:
    """
    Say whether the row passes the model and suite filters.

    :param EvalReportRow row: The row.
    :param Sequence[str] models: Base ids or full ids; empty keeps all.
    :param Sequence[str] suites: Suite names; empty keeps all.
    :returns: True when kept.
    :rtype: bool
    """
    if suites and row.suite not in suites:
        return False
    if not models:
        return True
    return row.model in models or full_id(row.model, row.preset) in models


def full_id(model: str, preset: str) -> str:
    """
    Write the id a user types for a model and preset.

    :param str model: The base model id.
    :param str preset: The preset name, empty for a base model.
    :returns: `model`, or `model:preset`.
    :rtype: str
    """
    return model + (PRESET_SEPARATOR + preset if preset else "")


def eval_ids(results: Sequence[EvalResult]) -> tuple[str, ...]:
    """
    List the ids that have rows, `model` or `model:preset`.

    :param Sequence[EvalResult] results: Every CSV row.
    :returns: Each id once, sorted.
    :rtype: tuple[str, ...]
    """
    return tuple(sorted({full_id(r.model, r.preset) for r in results}))


def find_run(
    results: Sequence[EvalResult], model_id: str, suite: str
) -> EvalRun | None:
    """
    Find the newest run of a model id on a suite.

    The newest is the last one in file order, whatever its think switch.
    Every run is complete: rows are appended only when a model finishes.

    :param Sequence[EvalResult] results: Every CSV row, in file order.
    :param str model_id: `model` or `model:preset`.
    :param str suite: The suite.
    :returns: The run, or None when the id has none on that suite.
    :rtype: EvalRun | None
    """
    matching = [
        run
        for run in split_runs(results)
        if full_id(run.key[0], run.key[1]) == model_id and run.key[3] == suite
    ]
    return matching[-1] if matching else None


def sort_key(row: EvalReportRow) -> tuple[str, str, str, str, datetime]:
    """
    Order rows by model, base first, suite, think switch, time.

    :param EvalReportRow row: The row.
    :returns: The sort key.
    :rtype: tuple[str, str, str, str, datetime]
    """
    think = {None: "", False: "0", True: "1"}[row.think]
    return row.model, row.preset, row.suite, think, row.at
