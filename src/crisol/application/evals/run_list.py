"""One summary per run of the eval CSV, for listing and for confirming a
removal.

A run is the rows that share a `run_id`. Pure functions over `EvalResult`.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from crisol.domain.evals import EvalResult


@dataclass(frozen=True, slots=True)
class RunSummary:
    """
    What one run holds.

    :ivar str run_id: The run id.
    :ivar int rows: The number of rows.
    :ivar tuple[str, ...] models: The distinct model ids, sorted.
    :ivar tuple[str, ...] suites: The distinct suites, sorted.
    :ivar tuple[str, ...] modes: The distinct non-empty run modes, sorted.
    :ivar datetime at: The time of the run's last row.
    """

    run_id: str
    rows: int
    models: tuple[str, ...]
    suites: tuple[str, ...]
    modes: tuple[str, ...]
    at: datetime


def summarize_runs(results: Sequence[EvalResult]) -> tuple[RunSummary, ...]:
    """
    Group the results by run id.

    :param Sequence[EvalResult] results: The rows of the CSV, in order.
    :returns: One summary per run id, in the order the ids first appear.
    :rtype: tuple[RunSummary, ...]
    """
    groups: dict[str, list[EvalResult]] = {}
    for result in results:
        groups.setdefault(result.run_id, []).append(result)
    return tuple(summarize(run_id, rows) for run_id, rows in groups.items())


def summarize(run_id: str, rows: Sequence[EvalResult]) -> RunSummary:
    """
    Summarize the rows of one run.

    :param str run_id: The run id.
    :param Sequence[EvalResult] rows: The rows of that run, not empty.
    :returns: The summary.
    :rtype: RunSummary
    """
    return RunSummary(
        run_id=run_id,
        rows=len(rows),
        models=tuple(sorted({row.model for row in rows})),
        suites=tuple(sorted({row.suite for row in rows})),
        modes=tuple(sorted({row.mode for row in rows if row.mode})),
        at=max(row.at for row in rows),
    )
