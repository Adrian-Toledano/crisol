"""Append eval results to their own CSV file.

One row per scored item, in a file apart from `bench.csv` (plan Phase 6,
decision 9). The header is written when the file is new or empty, so runs
accumulate in one file. `read_eval_results` reads it back.

The schema version is the header itself, as in ADR-0032: `COLUMNS` is
version 1. A later version only appends columns, lists the old header in
`OLDER_HEADERS`, and appending to an old file first rewrites it atomically
with padded rows. A header that is not a known one raises `EvalCsvError`
and the file is never touched. Rows are only added, never changed.

Column order: `at`, `model`, `preset`, `think`, `suite`, `item_id`,
`passed`, `detail`, `completion_tokens`, `server_build`, then `run_id`, the
last one. A run is the rows that share a `run_id` (one `crisol bench eval`
entry), split by suite.

The file is ordered constants, classes, then functions.
"""

import csv
import io
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from crisol.domain.evals import EvalResult

COLUMNS = (
    "at",
    "model",
    "preset",
    "think",
    "suite",
    "item_id",
    "passed",
    "detail",
    "completion_tokens",
    "server_build",
    "run_id",
)
OLDER_HEADERS: tuple[tuple[str, ...], ...] = ()
BOOLEAN_TEXTS = ("true", "false")

Rewrite = Callable[[Path, str], object]
"""Replace a file with the text, atomically; raises OSError on failure."""


class EvalCsvError(Exception):
    """
    The eval CSV exists but a row cannot be read, or its header is not one
    this program knows. The message names the file.
    """


def append_eval_results(
    path: Path,
    results: Sequence[EvalResult],
    rewrite: Rewrite,
) -> None:
    """
    Add the results to the file, creating it and its folder if needed.

    A file with an older known header is migrated first, in one atomic
    step, so a failure leaves the old file untouched.

    :param Path path: The CSV file.
    :param Sequence[EvalResult] results: The rows to add.
    :param Rewrite rewrite: The atomic replace used for a migration (the
        container's `write_file`, so the temp-file logic lives in one
        place).
    :returns: Nothing.
    :rtype: None
    :raises EvalCsvError: If the header is not a known one.
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    if not is_new:
        migrate_header(path, rewrite)
    block = block_text(results, with_header=is_new)
    with path.open("a", newline="", encoding="utf-8") as handle:
        handle.write(block)


def block_text(results: Sequence[EvalResult], with_header: bool) -> str:
    """
    Write the rows to add as CSV text, built in memory.

    :param Sequence[EvalResult] results: The rows.
    :param bool with_header: Put the header line first.
    :returns: The text, so that it can go out in one write.
    :rtype: str
    """
    out = io.StringIO()
    writer = csv.writer(out)
    if with_header:
        writer.writerow(COLUMNS)
    for result in results:
        writer.writerow(to_row(result))
    return out.getvalue()


def check_header(path: Path) -> None:
    """
    Refuse a file whose header is not a known one, without writing.

    Called before a long run, so an unusable file is found before the
    first request and not after it.

    :param Path path: The CSV file; a missing or empty one is fine.
    :returns: Nothing.
    :rtype: None
    :raises EvalCsvError: If the header is not a known version.
    :raises OSError: If the file exists and cannot be read.
    """
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open(newline="", encoding="utf-8") as handle:
        header = tuple(next(csv.reader(handle), ()))
    if header != COLUMNS and header not in OLDER_HEADERS:
        raise EvalCsvError(f"{path}: unknown header {list(header)}")


def migrate_header(path: Path, rewrite: Rewrite) -> None:
    """
    Bring an older file to the current header, and refuse unknown ones.

    :param Path path: The existing, non-empty CSV file.
    :param Rewrite rewrite: The atomic replace.
    :returns: Nothing.
    :rtype: None
    :raises EvalCsvError: If the header is not a known version.
    :raises OSError: If the file cannot be read or replaced.
    """
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    header = tuple(rows[0]) if rows else ()
    if header == COLUMNS:
        return
    if header not in OLDER_HEADERS:
        raise EvalCsvError(f"{path}: unknown header {list(header)}")
    padding = [""] * (len(COLUMNS) - len(header))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for row in rows[1:]:
        writer.writerow([*row, *padding])
    rewrite(path, out.getvalue())


def to_row(result: EvalResult) -> list[str]:
    """
    Turn a result into cells, in the order of `COLUMNS`.

    :param EvalResult result: The result.
    :returns: The cells. Unknown values are empty strings.
    :rtype: list[str]
    """
    return [
        result.at.isoformat(),
        result.model,
        result.preset,
        "" if result.think is None else flag_text(result.think),
        result.suite,
        result.item_id,
        flag_text(result.passed),
        result.detail,
        ""
        if result.completion_tokens is None
        else str(result.completion_tokens),
        result.server_build,
        result.run_id,
    ]


def flag_text(value: bool) -> str:
    """
    Write a boolean cell.

    :param bool value: The flag.
    :returns: "true" or "false".
    :rtype: str
    """
    return str(value).lower()


def read_eval_results(path: Path) -> tuple[EvalResult, ...]:
    """
    Read every row of the file, in file order.

    :param Path path: The CSV file.
    :returns: The results; empty when the file does not exist.
    :rtype: tuple[EvalResult, ...]
    :raises EvalCsvError: If the header is not a known one, or a row is
        missing a column or has a value that cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    if not path.exists():
        return ()
    check_header(path)
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return tuple(
        parse_row(path, number, row) for number, row in enumerate(rows, 2)
    )


def parse_row(path: Path, number: int, row: dict[str, str]) -> EvalResult:
    """
    Turn one CSV row back into a result.

    :param Path path: The file, for the error message.
    :param int number: The line number of the row (the header is line 1).
    :param dict[str, str] row: The cells by column name.
    :returns: The result.
    :rtype: EvalResult
    :raises EvalCsvError: If a column is missing or a value is invalid.
    """
    try:
        tokens = row["completion_tokens"]
        think = row["think"]
        return EvalResult(
            item_id=row["item_id"],
            suite=row["suite"],
            passed=flag_value(row["passed"]),
            detail=row["detail"],
            model=row["model"],
            at=datetime.fromisoformat(row["at"]),
            preset=row["preset"],
            think=flag_value(think) if think else None,
            completion_tokens=int(tokens) if tokens else None,
            server_build=row["server_build"],
            run_id=row["run_id"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise EvalCsvError(f"{path}: row {number}: {error}") from error


def flag_value(text: str) -> bool:
    """
    Read a boolean cell.

    :param str text: The cell: "true" or "false".
    :returns: The flag.
    :rtype: bool
    :raises ValueError: If the text is anything else.
    """
    if text not in BOOLEAN_TEXTS:
        raise ValueError(f"expected true or false, not {text!r}")
    return text == "true"
