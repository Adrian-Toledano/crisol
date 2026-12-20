"""Append performance rows to a CSV file.

One row per probe summary. The header is the schema: it is written when
the file is new or empty, so many runs accumulate in one file and a
baseline is the set of rows with one `git_sha`.

The generic helpers (`append_cells`) take the columns as an argument, so
another file with the same convention (the profile CSV) reuses them.

The file is ordered constants, classes, then functions.
"""

import csv
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from crisol.domain.perf import PerfSummary

COLUMNS = (
    "timestamp",
    "git_sha",
    "crisol_version",
    "machine",
    "llama_swap_build",
    "group",
    "probe",
    "n",
    "warmup",
    "min_s",
    "median_s",
    "max_s",
    "rss_peak_mb",
    "vram_mb",
    "status",
    "note",
)


@dataclass(frozen=True, slots=True)
class PerfRow:
    """
    One line of `perf.csv`: a summary and where it was measured.

    :ivar PerfSummary summary: The result of one probe.
    :ivar datetime timestamp: When the probe finished.
    :ivar str git_sha: The commit measured, empty when unknown.
    :ivar str crisol_version: The package version, empty when unknown.
    :ivar str machine: One text with the cpu, ram, gpu and driver, empty
        when unknown.
    :ivar str llama_swap_build: The llama-swap build, empty when unknown.
    """

    summary: PerfSummary
    timestamp: datetime
    git_sha: str = ""
    crisol_version: str = ""
    machine: str = ""
    llama_swap_build: str = ""


def append_rows(path: Path, rows: Sequence[PerfRow]) -> None:
    """
    Add the rows to the file, creating it and its folder if needed.

    :param Path path: The CSV file.
    :param Sequence[PerfRow] rows: The rows to add.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    append_cells(path, COLUMNS, [to_cells(row) for row in rows])


def append_cells(
    path: Path,
    columns: Sequence[str],
    lines: Sequence[Sequence[str]],
) -> None:
    """
    Append lines of cells, writing the header when the file is new.

    :param Path path: The CSV file.
    :param Sequence[str] columns: The header, written for a new file.
    :param Sequence[Sequence[str]] lines: The cells of each line, in the
        order of `columns`.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(columns)
        writer.writerows(lines)


def to_cells(row: PerfRow) -> list[str]:
    """
    Turn a row into cells, in the order of `COLUMNS`.

    :param PerfRow row: The row.
    :returns: The cells. Unknown values are empty strings.
    :rtype: list[str]
    """
    summary = row.summary
    return [
        row.timestamp.isoformat(),
        row.git_sha,
        row.crisol_version,
        row.machine,
        row.llama_swap_build,
        summary.group,
        summary.probe,
        str(summary.n),
        str(summary.warmup),
        str(summary.min_s),
        str(summary.median_s),
        str(summary.max_s),
        cell(summary.rss_peak_mb),
        cell(summary.vram_mb),
        summary.status,
        summary.note,
    ]


def cell(value: float | int | None) -> str:
    """
    Write a number as text, or nothing when it is unknown.

    :param float | int | None value: The number.
    :returns: Its text, or an empty string for None.
    :rtype: str
    """
    return "" if value is None else str(value)
