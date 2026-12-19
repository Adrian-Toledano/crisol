"""Append bench results to a CSV file.

One row per result. The header is written when the file is new or empty, so
many runs accumulate in one file and can be compared by fingerprint.
`read_results` reads the same file back.

The file is ordered constants, classes, then functions.
"""

import csv
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path

from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings

COLUMNS = (
    "at",
    "model",
    "case",
    "prompt_tps",
    "gen_tps",
    "ttft_s",
    "peak_vram_mb",
    "flags_fingerprint",
)


class BenchCsvError(Exception):
    """
    The bench CSV exists but a row cannot be read. The message names the
    file and the row.
    """


def append_results(path: Path, results: Sequence[BenchResult]) -> None:
    """
    Add the results to the file, creating it and its folder if needed.

    :param Path path: The CSV file.
    :param Sequence[BenchResult] results: The rows to add.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(COLUMNS)
        for result in results:
            writer.writerow(to_row(result))


def to_row(result: BenchResult) -> list[str]:
    """
    Turn a result into cells, in the order of `COLUMNS`.

    :param BenchResult result: The result.
    :returns: The cells. Unknown values are empty strings.
    :rtype: list[str]
    """
    timings = result.timings
    return [
        result.at.isoformat(),
        result.model,
        result.case,
        cell(timings.prompt_tps),
        cell(timings.gen_tps),
        cell(timings.ttft_seconds),
        cell(result.peak_vram_mb),
        result.flags_fingerprint,
    ]


def cell(value: float | int | None) -> str:
    """
    Write a number as text, or nothing when it is unknown.

    :param float | int | None value: The number.
    :returns: Its text, or an empty string for None.
    :rtype: str
    """
    return "" if value is None else str(value)


def read_results(path: Path) -> tuple[BenchResult, ...]:
    """
    Read every row of the file, in file order.

    :param Path path: The CSV file.
    :returns: The results; empty when the file does not exist.
    :rtype: tuple[BenchResult, ...]
    :raises BenchCsvError: If a row is missing a column or has a value that
        cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    if not path.exists():
        return ()
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return tuple(
        parse_row(path, number, row) for number, row in enumerate(rows, 2)
    )


def parse_row(path: Path, number: int, row: dict[str, str]) -> BenchResult:
    """
    Turn one CSV row back into a result.

    :param Path path: The file, for the error message.
    :param int number: The line number of the row (the header is line 1).
    :param dict[str, str] row: The cells by column name.
    :returns: The result.
    :rtype: BenchResult
    :raises BenchCsvError: If a column is missing or a value is invalid.
    """
    try:
        timings = Timings(
            number_or_none(row["prompt_tps"]),
            number_or_none(row["gen_tps"]),
            seconds_or_none(row["ttft_s"]),
        )
        vram = row["peak_vram_mb"]
        return BenchResult(
            model=row["model"],
            case=row["case"],
            timings=timings,
            peak_vram_mb=int(vram) if vram else None,
            flags_fingerprint=row["flags_fingerprint"],
            at=datetime.fromisoformat(row["at"]),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise BenchCsvError(f"{path}: row {number}: {error}") from error


def number_or_none(text: str) -> float | None:
    """
    Read a number cell, where an empty cell means unknown.

    :param str text: The cell.
    :returns: The number, or None for an empty cell.
    :rtype: float | None
    :raises ValueError: If the text is not a number.
    """
    return float(text) if text else None


def seconds_or_none(text: str) -> timedelta | None:
    """
    Read a seconds cell as a duration.

    :param str text: The cell.
    :returns: The duration, or None for an empty cell.
    :rtype: timedelta | None
    :raises ValueError: If the text is not a number.
    """
    return timedelta(seconds=float(text)) if text else None
