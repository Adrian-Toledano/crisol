"""Tests for the perf CSV file.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import UTC, datetime
from pathlib import Path

from crisol.application.perf.perf_csv import (
    COLUMNS,
    PerfRow,
    append_rows,
)
from crisol.domain.perf import PerfSummary

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def make_row(probe: str = "cli.help", sha: str = "abc1234") -> PerfRow:
    """
    Build a row with every column known.

    :param str probe: The probe name.
    :param str sha: The git commit.
    :returns: The row.
    :rtype: PerfRow
    """
    summary = PerfSummary(
        probe=probe,
        group="cli",
        n=5,
        warmup=1,
        min_s=0.5,
        median_s=0.75,
        max_s=1.0,
        rss_peak_mb=42.5,
        vram_mb=1024,
        status="ok",
        note="a note, with a comma",
    )
    return PerfRow(
        summary=summary,
        timestamp=NOW,
        git_sha=sha,
        crisol_version="0.8.0",
        machine="cpu; 32 GiB; gpu; 570",
        llama_swap_build="v1",
    )


def read_cells(path: Path) -> list[list[str]]:
    """
    Read the raw cells of a CSV file.

    :param Path path: The file.
    :returns: The rows, header first.
    :rtype: list[list[str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def test_append_to_a_new_file_writes_header_then_rows(
    tmp_path: Path,
) -> None:
    """
    A new file gets the header once, then one line per row.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the header is the first line and the
        rows follow in order.
    :rtype: None
    """
    path = tmp_path / "perf" / "perf.csv"

    append_rows(path, [make_row("a"), make_row("b")])

    cells = read_cells(path)
    assert tuple(cells[0]) == COLUMNS
    assert [line[COLUMNS.index("probe")] for line in cells[1:]] == ["a", "b"]


def test_append_twice_keeps_one_header_and_all_rows(tmp_path: Path) -> None:
    """
    A second append adds rows and no second header.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means three data lines and one header.
    :rtype: None
    """
    path = tmp_path / "perf.csv"

    append_rows(path, [make_row("a")])
    append_rows(path, [make_row("b"), make_row("c")])

    assert len(read_cells(path)) == 4


def test_row_cells_follow_the_columns(tmp_path: Path) -> None:
    """
    Each value lands under its column, unknown numbers as empty cells.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means named cells hold the row values and
        a missing measurement is an empty string.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    bare = PerfSummary("cli.help", "cli", 3, 0, 1.0, 1.0, 1.0)
    row = PerfRow(bare, NOW, "def5678", "0.8.0", "m", "v1")

    append_rows(path, [make_row(), row])

    header, full, partial = read_cells(path)
    named = dict(zip(header, full, strict=True))
    assert named["git_sha"] == "abc1234"
    assert named["median_s"] == "0.75"
    assert named["note"] == "a note, with a comma"
    assert named["timestamp"] == NOW.isoformat()
    sparse = dict(zip(header, partial, strict=True))
    assert sparse["rss_peak_mb"] == ""
    assert sparse["vram_mb"] == ""
