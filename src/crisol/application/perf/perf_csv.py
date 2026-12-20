"""Append performance rows to a CSV file.

One row per probe summary. The header is the schema: it is written when
the file is new or empty, so many runs accumulate in one file and a
baseline is the set of rows with one `git_sha`.

Readers look cells up by name, so a missing column reads as unknown. Only
the columns a summary cannot exist without (`REQUIRED_COLUMNS`) are
errors when missing.

The generic helpers (`append_cells`, `read_dicts`) take the columns or
return cells by name, so another file with the same convention (the
profile CSV) reuses them.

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
REQUIRED_COLUMNS = (
    "group",
    "probe",
    "n",
    "warmup",
    "min_s",
    "median_s",
    "max_s",
)


class PerfCsvError(Exception):
    """
    The perf CSV exists but a row cannot be read. The message names the
    file, the row and the problem.
    """


@dataclass(frozen=True, slots=True)
class PerfRow:
    """
    One line of `perf.csv`: a summary and where it was measured.

    :ivar PerfSummary summary: The result of one probe.
    :ivar datetime | None timestamp: When the probe finished, None when
        unknown.
    :ivar str git_sha: The commit measured, empty when unknown.
    :ivar str crisol_version: The package version, empty when unknown.
    :ivar str machine: One text with the cpu, ram, gpu and driver, empty
        when unknown.
    :ivar str llama_swap_build: The llama-swap build, empty when unknown.
    """

    summary: PerfSummary
    timestamp: datetime | None = None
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
        "" if row.timestamp is None else row.timestamp.isoformat(),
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


def read_rows(path: Path) -> tuple[PerfRow, ...]:
    """
    Read every row of the file, in file order.

    :param Path path: The CSV file.
    :returns: The rows; empty when the file does not exist.
    :rtype: tuple[PerfRow, ...]
    :raises PerfCsvError: If a required column is missing or a value
        cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    return tuple(
        parse_row(path, number, cells) for number, cells in read_dicts(path)
    )


def read_dicts(path: Path) -> list[tuple[int, dict[str, str]]]:
    """
    Read the lines of a CSV file as cells by column name.

    :param Path path: The CSV file.
    :returns: Each data line as its line number (the header is line 1)
        and its cells; empty when the file does not exist.
    :rtype: list[tuple[int, dict[str, str]]]
    :raises OSError: If the file exists and cannot be read.
    """
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(enumerate(csv.DictReader(handle), 2))


def parse_row(path: Path, number: int, cells: dict[str, str]) -> PerfRow:
    """
    Turn one CSV line back into a row.

    :param Path path: The file, for the error message.
    :param int number: The line number of the row.
    :param dict[str, str] cells: The cells by column name.
    :returns: The row.
    :rtype: PerfRow
    :raises PerfCsvError: If a required column is missing or a value is
        invalid.
    """
    try:
        return build_row(cells)
    except (KeyError, TypeError, ValueError) as error:
        raise PerfCsvError(f"{path}: row {number}: {error}") from error


def build_row(cells: dict[str, str]) -> PerfRow:
    """
    Build a row from cells, reading a missing optional column as unknown.

    :param dict[str, str] cells: The cells by column name.
    :returns: The row.
    :rtype: PerfRow
    :raises KeyError: If a required column is missing; its name is the
        argument.
    :raises ValueError: If a value cannot be read or the summary is
        invalid.
    """
    required = {name: cells[name] for name in REQUIRED_COLUMNS}
    stamp = cells.get("timestamp") or ""
    summary = PerfSummary(
        probe=required["probe"],
        group=required["group"],
        n=int(required["n"]),
        warmup=int(required["warmup"]),
        min_s=float(required["min_s"]),
        median_s=float(required["median_s"]),
        max_s=float(required["max_s"]),
        rss_peak_mb=number_or_none(cells.get("rss_peak_mb") or ""),
        vram_mb=int_or_none(cells.get("vram_mb") or ""),
        status=cells.get("status") or "ok",
        note=cells.get("note") or "",
    )
    return PerfRow(
        summary=summary,
        timestamp=datetime.fromisoformat(stamp) if stamp else None,
        git_sha=cells.get("git_sha") or "",
        crisol_version=cells.get("crisol_version") or "",
        machine=cells.get("machine") or "",
        llama_swap_build=cells.get("llama_swap_build") or "",
    )


def number_or_none(text: str) -> float | None:
    """
    Read a number cell, where an empty cell means unknown.

    :param str text: The cell.
    :returns: The number, or None for an empty cell.
    :rtype: float | None
    :raises ValueError: If the text is not a number.
    """
    return float(text) if text else None


def int_or_none(text: str) -> int | None:
    """
    Read a whole-number cell, where an empty cell means unknown.

    :param str text: The cell.
    :returns: The number, or None for an empty cell.
    :rtype: int | None
    :raises ValueError: If the text is not a whole number.
    """
    return int(text) if text else None
