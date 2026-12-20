"""Tests for the perf CSV file.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crisol.application.perf.perf_csv import (
    COLUMNS,
    PerfCsvError,
    PerfRow,
    append_rows,
    read_rows,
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


def write_text(path: Path, text: str) -> None:
    """
    Write a hand-made CSV file.

    :param Path path: The file.
    :param str text: Its whole content.
    :returns: Nothing.
    :rtype: None
    """
    path.write_text(text, encoding="utf-8")


def test_rows_read_back_equal_to_what_was_written(tmp_path: Path) -> None:
    """
    Writing then reading gives the same rows, in file order.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the round trip loses nothing, notes
        with commas included.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    rows = [make_row("a"), make_row("b", sha="def5678")]
    append_rows(path, rows)

    assert read_rows(path) == tuple(rows)


def test_a_missing_file_reads_as_no_rows(tmp_path: Path) -> None:
    """
    No file means no rows, not an error.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means an empty tuple.
    :rtype: None
    """
    assert read_rows(tmp_path / "none.csv") == ()


def test_missing_columns_read_as_unknown(tmp_path: Path) -> None:
    """
    A file without the optional columns still reads, with unknowns.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means text columns are empty, numbers and
        the timestamp are None and the status falls back to ok.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(
        path,
        "group,probe,n,warmup,min_s,median_s,max_s\r\n"
        "cli,cli.help,3,1,0.5,0.6,0.7\r\n",
    )

    (row,) = read_rows(path)

    assert row.summary.probe == "cli.help"
    assert row.summary.median_s == 0.6
    assert row.summary.rss_peak_mb is None
    assert row.summary.vram_mb is None
    assert row.summary.status == "ok"
    assert row.summary.note == ""
    assert row.timestamp is None
    assert (row.git_sha, row.machine) == ("", "")


def test_columns_are_found_by_name_not_position(tmp_path: Path) -> None:
    """
    A reordered header with an extra column reads the same values.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means values come from the named columns
        and the extra column is ignored.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(
        path,
        "extra,max_s,median_s,min_s,warmup,n,probe,group,git_sha\r\n"
        "x,3,2,1,0,4,cli.help,cli,abc\r\n",
    )

    (row,) = read_rows(path)

    assert (row.summary.min_s, row.summary.max_s) == (1.0, 3.0)
    assert row.summary.n == 4
    assert row.git_sha == "abc"


def test_a_missing_required_column_is_an_error(tmp_path: Path) -> None:
    """
    Without the median there is no summary, so the read fails by name.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means PerfCsvError names the file, the row
        and the column.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(
        path,
        "group,probe,n,warmup,min_s,max_s\r\ncli,cli.help,3,1,0.5,0.7\r\n",
    )

    with pytest.raises(PerfCsvError, match=r"perf\.csv.*row 2.*median_s"):
        read_rows(path)


def test_an_unreadable_value_is_an_error(tmp_path: Path) -> None:
    """
    A cell that is not a number fails with the row number.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means PerfCsvError names the row.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(
        path,
        "group,probe,n,warmup,min_s,median_s,max_s\r\n"
        "cli,cli.help,3,1,0.5,0.6,0.7\r\n"
        "cli,cli.help,3,1,0.5,fast,0.7\r\n",
    )

    with pytest.raises(PerfCsvError, match="row 3"):
        read_rows(path)
