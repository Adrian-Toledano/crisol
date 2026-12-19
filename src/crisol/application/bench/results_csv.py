"""Append bench results to a CSV file.

One row per result. The header is written when the file is new or empty, so
many runs accumulate in one file and can be compared by fingerprint.
`read_results` reads the same file back.

The schema version is the header itself (no extra column): `LEGACY_COLUMNS`
is version 1, `V2_COLUMNS`, `V3_COLUMNS` and `V4_COLUMNS` are versions 2
to 4 (never released) and `COLUMNS` is the current one. Each only appends
columns.

The `ttft_s` column is llama-server's prompt processing time (`prompt_ms`),
not the wall time to the first token, and it leaves out the model load. Its
name is kept so older files stay valid. `wall_ttft_s` is the wall time from
the request to the first chunk with text, and `load_s` the approximate load
time (see `BenchResult`).

The VRAM reading after a case lives in `vram_after_case_mb`. The legacy
`peak_vram_mb` column is kept so old files stay valid, but new rows leave
it empty: the old name promised a peak and the value is one reading. The
reader takes the new column and falls back to the legacy one.

Readers look cells up by name,
so a missing column reads as unknown. Appending to an older file first
rewrites it with the current header and padded rows.

The file is ordered constants, classes, then functions.
"""

import csv
import io
import os
import tempfile
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path

from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings

LEGACY_COLUMNS = (
    "at",
    "model",
    "case",
    "prompt_tps",
    "gen_tps",
    "ttft_s",
    "peak_vram_mb",
    "flags_fingerprint",
)
V2_COLUMNS = (
    *LEGACY_COLUMNS,
    "think",
    "ctx",
    "preset",
    "vram_baseline_mb",
    "server_build",
)
V3_COLUMNS = (
    *V2_COLUMNS,
    "repeats",
    "gen_spread_pct",
    "prompt_spread_pct",
)
V4_COLUMNS = (*V3_COLUMNS, "vram_after_case_mb")
COLUMNS = (*V4_COLUMNS, "wall_ttft_s", "load_s")
OLDER_HEADERS = (LEGACY_COLUMNS, V2_COLUMNS, V3_COLUMNS, V4_COLUMNS)

Rewrite = Callable[[Path, str], object]
"""Replace a file with the text, atomically; raises OSError on failure."""


class BenchCsvError(Exception):
    """
    The bench CSV exists but a row cannot be read, or its header is not
    one this program knows. The message names the file.
    """


def append_results(
    path: Path,
    results: Sequence[BenchResult],
    rewrite: Rewrite | None = None,
) -> None:
    """
    Add the results to the file, creating it and its folder if needed.

    A file with the old header is migrated first: its rows are kept, the
    new columns are appended to the header and to every old row. The file
    is replaced in one step, so a failure leaves the old file untouched.

    :param Path path: The CSV file.
    :param Sequence[BenchResult] results: The rows to add.
    :param Rewrite | None rewrite: The atomic replace used for the
        migration; None uses a temp file and `os.replace`.
    :returns: Nothing.
    :rtype: None
    :raises BenchCsvError: If the header is not a known one.
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    if not is_new:
        migrate_header(path, rewrite or replace_file)
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if is_new:
            writer.writerow(COLUMNS)
        for result in results:
            writer.writerow(to_row(result))


def migrate_header(path: Path, rewrite: Rewrite) -> None:
    """
    Bring an older file to the current header, and refuse unknown ones.

    :param Path path: The existing, non-empty CSV file.
    :param Rewrite rewrite: The atomic replace.
    :returns: Nothing.
    :rtype: None
    :raises BenchCsvError: If the header is not a known version.
    :raises OSError: If the file cannot be read or replaced.
    """
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    header = tuple(rows[0]) if rows else ()
    if header == COLUMNS:
        return
    if header not in OLDER_HEADERS:
        raise BenchCsvError(f"{path}: unknown header {list(header)}")
    padding = [""] * (len(COLUMNS) - len(header))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for row in rows[1:]:
        writer.writerow([*row, *padding])
    rewrite(path, out.getvalue())


def replace_file(path: Path, text: str) -> None:
    """
    Replace the file with the text through a temp file beside it.

    :param Path path: The file to replace.
    :param str text: The new content.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If it fails; the old file is left as it was.
    """
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=".bench.")
    temp = Path(name)
    try:
        with os.fdopen(handle, "w", newline="", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        temp.chmod(path.stat().st_mode & 0o777)
        temp.replace(path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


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
        "",
        result.flags_fingerprint,
        "" if result.think is None else str(result.think).lower(),
        cell(result.ctx),
        result.preset,
        cell(result.vram_baseline_mb),
        result.server_build,
        str(result.repeats),
        cell(result.gen_spread_pct),
        cell(result.prompt_spread_pct),
        cell(result.vram_after_case_mb),
        cell(result.wall_ttft_s),
        cell(result.load_s),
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
        vram = row.get("vram_after_case_mb") or row["peak_vram_mb"]
        ctx = row.get("ctx") or ""
        baseline = row.get("vram_baseline_mb") or ""
        gen_spread = row.get("gen_spread_pct") or ""
        prompt_spread = row.get("prompt_spread_pct") or ""
        wall_ttft = row.get("wall_ttft_s") or ""
        load = row.get("load_s") or ""
        return BenchResult(
            model=row["model"],
            case=row["case"],
            timings=timings,
            vram_after_case_mb=int(vram) if vram else None,
            flags_fingerprint=row["flags_fingerprint"],
            at=datetime.fromisoformat(row["at"]),
            think=think_or_none(row.get("think") or ""),
            ctx=int(ctx) if ctx else None,
            preset=row.get("preset") or "",
            vram_baseline_mb=int(baseline) if baseline else None,
            server_build=row.get("server_build") or "",
            repeats=int(row.get("repeats") or 1),
            gen_spread_pct=number_or_none(gen_spread),
            prompt_spread_pct=number_or_none(prompt_spread),
            wall_ttft_s=number_or_none(wall_ttft),
            load_s=number_or_none(load),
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


def think_or_none(text: str) -> bool | None:
    """
    Read the thinking cell.

    :param str text: The cell: "true", "false" or empty.
    :returns: The switch, or None for an empty cell.
    :rtype: bool | None
    :raises ValueError: If the text is anything else.
    """
    if not text:
        return None
    if text not in ("true", "false"):
        raise ValueError(f"think must be true or false, not {text!r}")
    return text == "true"
