"""
The shared plumbing of the append-only CSV result files.

One place holds the "append rows, header when the file is new or empty"
step and the header upgrade, so the guarantees (one write per append, an
unknown header is refused and the file kept) are made and tested once.

The file is ordered constants, then functions.
"""

import csv
import io
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

Rewrite = Callable[[Path, str], object]
"""Replace a file with the text, atomically; raises OSError on failure."""

Migrate = Callable[[Path], None]
"""Bring an existing, non-empty file to the current header."""


def is_missing_or_empty(path: Path) -> bool:
    """
    Tell whether the file holds no data yet.

    :param Path path: The file.
    :returns: True when it does not exist or has no bytes.
    :rtype: bool
    """
    return not path.exists() or path.stat().st_size == 0


def append_lines(
    path: Path,
    columns: Sequence[str],
    lines: Iterable[Sequence[object]],
    migrate: Migrate | None = None,
) -> None:
    """
    Append lines of cells in one write, with the header when the file is
    new or empty.

    The folder is created if needed. An existing file is passed to
    `migrate` first, before anything is added.

    :param Path path: The CSV file.
    :param Sequence[str] columns: The header, written for a new file.
    :param Iterable[Sequence[object]] lines: The cells of each line, in
        the order of `columns`.
    :param Migrate | None migrate: Called with the path of an existing,
        non-empty file; it may raise to refuse the file.
    :returns: Nothing.
    :rtype: None
    :raises OSError: If the file cannot be written.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = is_missing_or_empty(path)
    if not is_new and migrate is not None:
        migrate(path)
    out = io.StringIO()
    writer = csv.writer(out)
    if is_new:
        writer.writerow(columns)
    writer.writerows(lines)
    with path.open("a", newline="", encoding="utf-8") as handle:
        handle.write(out.getvalue())


def migrate_header(
    path: Path,
    columns: Sequence[str],
    is_older: Callable[[tuple[str, ...]], bool],
    rewrite: Rewrite,
    error: type[Exception],
) -> None:
    """
    Bring an older file to the current header, and refuse unknown ones.

    The rows are kept and padded with empty cells for the new columns.
    The file is replaced in one step, so a failure leaves it untouched.

    :param Path path: The existing, non-empty CSV file.
    :param Sequence[str] columns: The current header.
    :param Callable[[tuple[str, ...]], bool] is_older: Tells whether a
        header is an older version that can be upgraded.
    :param Rewrite rewrite: The atomic replace.
    :param type[Exception] error: Raised, with a message naming the file
        and the header, when the header is unknown.
    :returns: Nothing.
    :rtype: None
    :raises Exception: `error`, when the header is not a known version.
    :raises OSError: If the file cannot be read or replaced.
    """
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    header = tuple(rows[0]) if rows else ()
    if header == tuple(columns):
        return
    if not is_older(header):
        raise error(f"{path}: unknown header {list(header)}")
    padding = [""] * (len(columns) - len(header))
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(columns)
    for row in rows[1:]:
        writer.writerow([*row, *padding])
    rewrite(path, out.getvalue())
