"""Remove the rows of one run from the eval CSV.

The CSV is otherwise append-only (see `results_csv`); this is the one
deliberate way to take a run out, so nobody edits the file by hand. The
other rows are kept as the exact text they had, and the file is replaced in
one atomic step.

The file is ordered constants, then functions.
"""

import csv
import io
from pathlib import Path

from crisol.application.csv_store import Rewrite
from crisol.application.evals.results_csv import (
    COLUMNS,
    EvalCsvError,
    check_header,
)

RUN_ID_COLUMN = COLUMNS.index("run_id")


def remove_run(path: Path, run_id: str, rewrite: Rewrite) -> int:
    """
    Delete every row whose `run_id` is the given one.

    Nothing is written when no row matches. Rows that stay keep their
    exact text, line endings included.

    The file is read, then replaced: a row that another writer appends in
    between is lost. Do not remove a run while an eval writes the same
    file.

    :param Path path: The eval CSV.
    :param str run_id: The run to remove.
    :param Rewrite rewrite: The atomic replace (the container's
        `write_file`).
    :returns: The number of rows removed; 0 when the run is not there.
    :rtype: int
    :raises EvalCsvError: If the file does not exist, or its header is not
        a known one.
    :raises OSError: If the file cannot be read or replaced.
    """
    if not path.exists():
        raise EvalCsvError(f"{path}: no such eval CSV file")
    check_header(path)
    with path.open(newline="", encoding="utf-8") as handle:
        text = handle.read()
    kept, removed = split_rows(text, run_id)
    if removed:
        rewrite(path, kept)
    return removed


def split_rows(text: str, run_id: str) -> tuple[str, int]:
    """
    Drop the rows of the run from the file text.

    :param str text: The whole file.
    :param str run_id: The run to drop.
    :returns: The text that stays, and the number of rows dropped.
    :rtype: tuple[str, int]
    """
    lines = io.StringIO(text, newline="").readlines()
    reader = csv.reader(lines)
    next(reader, None)
    header_end = reader.line_num
    kept = lines[:header_end]
    start = header_end
    removed = 0
    for row in reader:
        if len(row) > RUN_ID_COLUMN and row[RUN_ID_COLUMN] == run_id:
            removed += 1
        else:
            end = reader.line_num
            kept.extend(lines[start:end])
        start = reader.line_num
    return "".join(kept), removed
