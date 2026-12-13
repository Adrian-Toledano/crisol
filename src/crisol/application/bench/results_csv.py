"""Append bench results to a CSV file.

One row per result. The header is written when the file is new or empty, so
many runs accumulate in one file and can be compared by fingerprint.

The file is ordered constants, then functions.
"""

import csv
from collections.abc import Sequence
from pathlib import Path

from crisol.domain.bench import BenchResult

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
    ttft = timings.ttft.total_seconds() if timings.ttft is not None else None
    return [
        result.at.isoformat(),
        result.model,
        result.case,
        cell(timings.prompt_tps),
        cell(timings.gen_tps),
        cell(ttft),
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
