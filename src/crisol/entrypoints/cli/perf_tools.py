"""Join the perf pieces into the tool bundles the `perf` commands call.

`bootstrap.py` builds the adapters and hands them over as `PerfParts`;
`assemble_perf_tools` turns them into the five bundles of the command
modules (`perf_run`, `perf_report`, `perf_compare`, `perf_profile`).
Every tool turns the problems of the lower layers into a
`PerfToolError`, so a command prints one line and not a traceback.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from crisol.application.perf.compare import (
    ABOVE,
    BELOW,
    NOT_COMPARABLE,
    Comparison,
)
from crisol.application.perf.perf_catalog import (
    estimate_minutes,
    select_probes,
)
from crisol.application.perf.perf_csv import PerfCsvError
from crisol.application.perf.perf_parts import PerfError, PerfParts
from crisol.application.perf.perf_probes import Pending, run_probe
from crisol.application.perf.perf_profiles import (
    profile_functions,
    profile_overhead,
    read_profile_rows_of,
    save_profile,
)
from crisol.application.perf.perf_store import (
    compare_summaries,
    read_summaries,
    save_summary,
    write_baseline_doc,
)
from crisol.config.settings import ConfigError
from crisol.domain.errors import ModelConfigError, ProviderError
from crisol.domain.perf import FunctionProfile
from crisol.entrypoints.cli.perf_compare import PerfCompareTools, ProbeChange
from crisol.entrypoints.cli.perf_profile import (
    PerfProfileReportTools,
    PerfProfileTools,
    ProfiledCommand,
)
from crisol.entrypoints.cli.perf_report import PerfReportTools
from crisol.entrypoints.cli.perf_run import PerfRunTools, PerfToolError

PROBLEMS = (
    PerfError,
    PerfCsvError,
    ConfigError,
    ModelConfigError,
    ProviderError,
    OSError,
)
CHANGED_VERDICTS = (ABOVE, BELOW)


@dataclass(frozen=True, slots=True)
class PerfTools:
    """
    The tool bundles of every `perf` command.

    :ivar PerfRunTools run: For `perf run`.
    :ivar PerfReportTools report: For `perf report`.
    :ivar PerfCompareTools compare: For `perf compare`.
    :ivar PerfProfileTools profile: For `perf profile`.
    :ivar PerfProfileReportTools profile_report: For
        `perf report --profile`.
    """

    run: PerfRunTools
    report: PerfReportTools
    compare: PerfCompareTools
    profile: PerfProfileTools
    profile_report: PerfProfileReportTools


def assemble_perf_tools(parts: PerfParts) -> PerfTools:
    """
    Build the bundles from the parts.

    :param PerfParts parts: The adapters and files.
    :returns: The tools; each raises `PerfToolError` for a problem a
        person can act on.
    :rtype: PerfTools
    """
    pending: Pending = {}
    run = PerfRunTools(
        select=guarded(select_probes),
        estimate_minutes=guarded(estimate_minutes),
        gpu_blocker=guarded(parts.gpu_blocker),
        run_probe=guarded(partial(run_probe, parts, pending)),
        save=guarded(partial(save_summary, parts)),
    )
    report = PerfReportTools(
        read=guarded(partial(read_summaries, parts)),
        write_doc=guarded(partial(write_baseline_doc, parts)),
    )
    compare = PerfCompareTools(
        compare=guarded(partial(compare_changes, parts))
    )
    profile = PerfProfileTools(
        run=guarded(partial(profile_one, parts)),
        overhead=guarded(partial(overhead_of, parts)),
        save=guarded(partial(save_profile, parts)),
    )
    profile_report = PerfProfileReportTools(
        read=guarded(partial(read_profile_rows_of, parts))
    )
    return PerfTools(run, report, compare, profile, profile_report)


def guarded[**P, R](call: Callable[P, R]) -> Callable[P, R]:
    """
    Turn the problems of a call into a `PerfToolError`.

    :param Callable[P, R] call: The tool.
    :returns: The same call; a perf, CSV, settings, provider or file
        error raised by it becomes a `PerfToolError` with its message.
    :rtype: Callable[P, R]
    """

    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return call(*args, **kwargs)
        except PROBLEMS as error:
            raise PerfToolError(str(error)) from error

    return wrapper


def compare_changes(
    parts: PerfParts, before: str, after: str
) -> tuple[ProbeChange, ...]:
    """
    Compare two commits in the shape the `compare` command prints.

    :param PerfParts parts: The adapters and files.
    :param str before: The first commit.
    :param str after: The second commit.
    :returns: One change per probe; `changed` only when the ranges do
        not overlap, `comparable` False when a side has no range.
    :rtype: tuple[ProbeChange, ...]
    """
    found = compare_summaries(parts, before, after)
    return tuple(to_change(item) for item in found)


def to_change(item: Comparison) -> ProbeChange:
    """
    Turn one comparison into the command's record.

    :param Comparison item: The comparison.
    :returns: The change.
    :rtype: ProbeChange
    """
    changed = item.verdict in CHANGED_VERDICTS
    comparable = item.verdict != NOT_COMPARABLE
    return ProbeChange(
        item.probe, item.group, item.a, item.b, changed, comparable
    )


def profile_one(
    parts: PerfParts, command: ProfiledCommand
) -> tuple[FunctionProfile, ...]:
    """
    Profile one command.

    :param PerfParts parts: The adapters and files.
    :param ProfiledCommand command: The command.
    :returns: Every function seen.
    :rtype: tuple[FunctionProfile, ...]
    """
    return profile_functions(
        parts, command.name, command.arguments, command.in_process
    )


def overhead_of(parts: PerfParts, command: ProfiledCommand) -> float | None:
    """
    Measure how much the profiler slows a command.

    :param PerfParts parts: The adapters and files.
    :param ProfiledCommand command: The command.
    :returns: The factor, or None when unknown.
    :rtype: float | None
    """
    return profile_overhead(
        parts, command.name, command.arguments, command.in_process
    )
