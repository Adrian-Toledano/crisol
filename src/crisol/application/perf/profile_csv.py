"""Append function profiles to `profile.csv`, next to `perf.csv`.

One row per function of a profiled command. It follows the convention of
`perf.csv`: the header is the schema, an older header (a leading part of
`COLUMNS`) is upgraded on append, readers look cells up by name and a
missing optional column reads as unknown. The generic helpers come from
`perf_csv`.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from crisol.application.csv_store import Rewrite
from crisol.application.perf.commit_rows import rows_of_commit
from crisol.application.perf.perf_csv import (
    PerfCsvError,
    append_cells,
    cell,
    number_or_none,
    parse_stamp,
    read_dicts,
)
from crisol.domain.perf import FunctionProfile

COLUMNS = (
    "timestamp",
    "git_sha",
    "crisol_version",
    "machine",
    "command",
    "module",
    "function",
    "line",
    "ncalls",
    "tottime",
    "cumtime",
    "overhead_factor",
)
REQUIRED_COLUMNS = (
    "command",
    "module",
    "function",
    "line",
    "ncalls",
    "tottime",
    "cumtime",
)
NEVER = datetime.min.replace(tzinfo=UTC)


@dataclass(frozen=True, slots=True)
class ProfileCsvRow:
    """
    One line of `profile.csv`: a function and where it was measured.

    :ivar FunctionProfile function: The function and its numbers.
    :ivar str command: The profiled command, such as `tune plan`.
    :ivar datetime | None timestamp: When the profile ended, None when
        unknown.
    :ivar str git_sha: The commit measured, empty when unknown.
    :ivar str crisol_version: The package version, empty when unknown.
    :ivar str machine: One text with the cpu and ram, empty when unknown.
    :ivar float | None overhead_factor: How many times the profiler slows
        the command, None when unknown.
    """

    function: FunctionProfile
    command: str
    timestamp: datetime | None = None
    git_sha: str = ""
    crisol_version: str = ""
    machine: str = ""
    overhead_factor: float | None = None


def append_profile(
    path: Path, rows: Sequence[ProfileCsvRow], rewrite: Rewrite
) -> None:
    """
    Add the rows to the file, creating it and its folder if needed.

    :param Path path: The CSV file.
    :param Sequence[ProfileCsvRow] rows: The rows to add.
    :param Rewrite rewrite: The atomic replace used to upgrade an older
        header.
    :returns: Nothing.
    :rtype: None
    :raises PerfCsvError: If the header is not a known one.
    :raises OSError: If the file cannot be written.
    """
    cells = [to_cells(row) for row in rows]
    append_cells(path, COLUMNS, cells, rewrite)


def to_cells(row: ProfileCsvRow) -> list[str]:
    """
    Turn a row into cells, in the order of `COLUMNS`.

    :param ProfileCsvRow row: The row.
    :returns: The cells; unknown values are empty strings.
    :rtype: list[str]
    """
    function = row.function
    stamp = "" if row.timestamp is None else row.timestamp.isoformat()
    return [
        stamp,
        row.git_sha,
        row.crisol_version,
        row.machine,
        row.command,
        function.module,
        function.function,
        str(function.line),
        str(function.ncalls),
        str(function.tottime),
        str(function.cumtime),
        cell(row.overhead_factor),
    ]


def read_profile_rows(path: Path) -> tuple[ProfileCsvRow, ...]:
    """
    Read every row of the file, in file order.

    :param Path path: The CSV file.
    :returns: The rows; empty when the file does not exist.
    :rtype: tuple[ProfileCsvRow, ...]
    :raises PerfCsvError: If a required column is missing or a value
        cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    return tuple(
        parse_row(path, number, cells) for number, cells in read_dicts(path)
    )


def parse_row(path: Path, number: int, cells: dict[str, str]) -> ProfileCsvRow:
    """
    Turn one CSV line back into a row.

    :param Path path: The file, for the error message.
    :param int number: The line number of the row.
    :param dict[str, str] cells: The cells by column name.
    :returns: The row.
    :rtype: ProfileCsvRow
    :raises PerfCsvError: If a required column is missing or a value is
        invalid.
    """
    try:
        return build_row(cells)
    except (KeyError, TypeError, ValueError) as error:
        raise PerfCsvError(f"{path}: row {number}: {error}") from error


def build_row(cells: dict[str, str]) -> ProfileCsvRow:
    """
    Build a row from cells, reading a missing optional column as unknown.

    :param dict[str, str] cells: The cells by column name.
    :returns: The row.
    :rtype: ProfileCsvRow
    :raises KeyError: If a required column is missing.
    :raises ValueError: If a value cannot be read or the record is
        invalid.
    """
    required = {name: cells[name] for name in REQUIRED_COLUMNS}
    stamp = cells.get("timestamp") or ""
    function = FunctionProfile(
        module=required["module"],
        function=required["function"],
        line=int(required["line"]),
        ncalls=int(required["ncalls"]),
        tottime=float(required["tottime"]),
        cumtime=float(required["cumtime"]),
    )
    return ProfileCsvRow(
        function=function,
        command=required["command"],
        timestamp=parse_stamp(stamp),
        git_sha=cells.get("git_sha") or "",
        crisol_version=cells.get("crisol_version") or "",
        machine=cells.get("machine") or "",
        overhead_factor=number_or_none(cells.get("overhead_factor") or ""),
    )


def select_run(
    rows: Sequence[ProfileCsvRow], sha: str | None
) -> tuple[ProfileCsvRow, ...]:
    """
    Pick the rows a report shows.

    :param Sequence[ProfileCsvRow] rows: Every row of the file.
    :param str | None sha: The commit to show, whole or its start, or
        None for every commit.
    :returns: The rows of that commit (a commit profiled twice shows only
        its latest run of each command), or of every commit, the rows of
        each command's latest timestamp, in file order.
    :rtype: tuple[ProfileCsvRow, ...]
    """
    if sha is not None:
        rows = rows_of_commit(rows, sha)
    latest: dict[str, datetime] = {}
    for row in rows:
        stamp = row.timestamp or NEVER
        latest[row.command] = max(latest.get(row.command, NEVER), stamp)
    return tuple(
        row for row in rows if (row.timestamp or NEVER) == latest[row.command]
    )
