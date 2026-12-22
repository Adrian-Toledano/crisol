"""Tests for the perf CSV file.

The file is ordered constants, functions, then tests.
"""

import codecs
import csv
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crisol.application.csv_store import Rewrite
from crisol.application.perf.perf_csv import (
    COLUMNS,
    PerfCsvError,
    PerfRow,
    build_row,
    parse_cells,
    read_dicts,
    read_rows,
)
from crisol.application.perf.perf_csv import append_rows as append_with
from crisol.domain.perf import PerfSummary
from crisol.infrastructure.files.atomic_write import write_if_changed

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


def append_rows(
    path: Path,
    rows: list[PerfRow],
    rewrite: Rewrite = write_if_changed,
) -> None:
    """
    Append rows with the shared atomic writer, as the container wires it.

    :param Path path: The CSV file.
    :param list[PerfRow] rows: The rows.
    :param Rewrite rewrite: The migration writer.
    :returns: Nothing.
    :rtype: None
    """
    append_with(path, rows, rewrite)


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
    path.write_bytes(text.encode("utf-8"))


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


def older_text() -> str:
    """
    Build a file with an older header: the first 12 current columns.

    :returns: The text, with one data line.
    :rtype: str
    """
    older = COLUMNS[:12]
    line = [
        "2026-12-01T00:00:00+00:00",
        "old1234",
        "0.7.1",
        "m",
        "v0",
        "cli",
        "cli.help",
        "3",
        "1",
        "0.5",
        "0.6",
        "0.7",
    ]
    return ",".join(older) + "\r\n" + ",".join(line) + "\r\n"


def test_an_older_header_is_upgraded_and_rows_padded(
    tmp_path: Path,
) -> None:
    """
    Appending to an older file keeps its rows under the current header.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the header is current, the old row
        reads back with unknowns and the new row follows it.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(path, older_text())

    append_rows(path, [make_row("new")])

    cells = read_cells(path)
    assert tuple(cells[0]) == COLUMNS
    assert {len(line) for line in cells} == {len(COLUMNS)}
    old, new = read_rows(path)
    assert (old.git_sha, old.summary.median_s) == ("old1234", 0.6)
    assert old.summary.rss_peak_mb is None
    assert new.summary.probe == "new"


def test_a_current_file_is_not_rewritten(tmp_path: Path) -> None:
    """
    A file that already has the current header is only appended to.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the rewrite function is never called.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    append_rows(path, [make_row("a")])
    calls: list[Path] = []

    def spy(target: Path, _text: str) -> None:
        calls.append(target)

    append_rows(path, [make_row("b")], spy)

    assert calls == []
    assert len(read_rows(path)) == 2


def test_an_unknown_header_is_refused_and_left_alone(
    tmp_path: Path,
) -> None:
    """
    A header that is not an older version of ours is never rewritten.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means PerfCsvError names the file and the
        file content is unchanged.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    text = "something,else\r\n1,2\r\n"
    write_text(path, text)

    with pytest.raises(PerfCsvError, match=r"perf\.csv.*unknown header"):
        append_rows(path, [make_row()])

    assert path.read_bytes().decode("utf-8") == text


def test_a_reordered_or_non_prefix_header_is_refused(
    tmp_path: Path,
) -> None:
    """
    Headers made of our columns, but not a leading part, are refused.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means PerfCsvError is raised for the
        columns reordered and for a subset that is not a prefix, the file
        stays byte for byte and the rewrite is never called.
    :rtype: None
    """
    reordered = (COLUMNS[1], COLUMNS[0], *COLUMNS[2:])
    subset = ("git_sha", "timestamp")
    for header in (reordered, subset):
        path = tmp_path / f"{len(header)}.csv"
        text = ",".join(header) + "\r\n"
        write_text(path, text)
        calls: list[Path] = []

        def spy(target: Path, _text: str, seen: list[Path] = calls) -> None:
            seen.append(target)

        with pytest.raises(PerfCsvError, match="unknown header"):
            append_rows(path, [make_row()], spy)

        assert path.read_bytes().decode("utf-8") == text
        assert calls == []


def test_a_one_column_prefix_header_is_upgraded(tmp_path: Path) -> None:
    """
    The shortest leading part of the columns is still an older header.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the file gets the current header and
        the new row.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(path, f"{COLUMNS[0]}\r\n")

    append_rows(path, [make_row()])

    cells = read_cells(path)
    assert tuple(cells[0]) == COLUMNS
    assert len(cells) == 2


def test_a_failed_upgrade_leaves_the_old_file_and_appends_nothing(
    tmp_path: Path,
) -> None:
    """
    If the atomic replace fails, the old file stays as it was.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means OSError propagates and the file is
        byte for byte the old one.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    write_text(path, older_text())

    def fail(_target: Path, _text: str) -> None:
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        append_rows(path, [make_row()], fail)

    assert path.read_bytes().decode("utf-8") == older_text()


def test_append_to_an_empty_existing_file_writes_the_header(
    tmp_path: Path,
) -> None:
    """
    A zero-byte file is a new file: it gets the header, no migration.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the header is the first line and the
        row follows, with no error about an unknown header.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    path.touch()

    append_rows(path, [make_row("a")])

    cells = read_cells(path)
    assert tuple(cells[0]) == COLUMNS
    assert len(cells) == 2


def test_a_naive_timestamp_reads_as_aware_and_sorts_with_aware() -> None:
    """
    Naive (script) and aware (crisol perf) stamps can be compared.

    :returns: None; a pass means both rows are aware and max() works.
    :rtype: None
    """
    base = {
        "probe": "p",
        "group": "cli",
        "n": "3",
        "warmup": "0",
        "min_s": "1",
        "median_s": "1",
        "max_s": "1",
    }
    naive = build_row({**base, "timestamp": "2026-12-20T10:00:00"})
    aware = build_row({**base, "timestamp": NOW.isoformat()})
    stamps = [naive.timestamp, aware.timestamp]
    assert all(s is not None and s.tzinfo is not None for s in stamps)
    assert max(s for s in stamps if s is not None) is not None


def test_append_creates_every_missing_parent_folder(tmp_path: Path) -> None:
    """
    A path two folders deep under a missing folder is created.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the file exists after the append.
    :rtype: None
    """
    path = tmp_path / "one" / "two" / "perf.csv"

    append_rows(path, [make_row("a")])

    assert len(read_cells(path)) == 2


def test_an_empty_file_is_never_rewritten(tmp_path: Path) -> None:
    """
    A zero-byte file takes the new-file path, so no atomic rewrite runs.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the append works with a rewrite that
        fails if it is called.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    path.touch()

    def refuse(_target: Path, _text: str) -> object:
        raise AssertionError("rewrite must not run")

    append_rows(path, [make_row("a")], refuse)

    assert len(read_cells(path)) == 2


def test_a_row_without_a_timestamp_writes_an_empty_cell(
    tmp_path: Path,
) -> None:
    """
    An unknown timestamp is an empty cell, not text.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the timestamp cell is empty and reads
        back as None.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    row = PerfRow(summary=make_row().summary)

    append_rows(path, [row])

    cells = read_cells(path)
    assert cells[1][COLUMNS.index("timestamp")] == ""
    assert read_rows(path)[0].timestamp is None


def test_status_and_note_read_back_by_their_column_names(
    tmp_path: Path,
) -> None:
    """
    A status other than the default and the text columns survive a read.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means a partial status reads back as written.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    summary = replace(make_row().summary, status="partial", note="why")

    append_rows(path, [PerfRow(summary=summary)])

    (row,) = read_rows(path)
    assert (row.summary.status, row.summary.note) == ("partial", "why")


def test_empty_version_and_build_cells_read_as_empty_text(
    tmp_path: Path,
) -> None:
    """
    Empty optional text cells read as empty strings, not placeholders.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means both fields are empty strings.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    append_rows(path, [PerfRow(summary=make_row().summary)])

    (row,) = read_rows(path)

    assert row.crisol_version == ""
    assert row.llama_swap_build == ""


def test_a_build_that_raises_type_error_names_file_and_row(
    tmp_path: Path,
) -> None:
    """
    `parse_cells` turns a `TypeError` of the build into a `PerfCsvError`.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the exact message `<path>: row N: ...`
        and the original `TypeError` as the cause.
    :rtype: None
    """
    path = tmp_path / "perf.csv"

    def build(_cells: dict[str, str]) -> int:
        raise TypeError("not a number")

    with pytest.raises(PerfCsvError) as caught:
        parse_cells(path, 7, {}, build)
    assert str(caught.value) == f"{path}: row 7: not a number"
    assert isinstance(caught.value.__cause__, TypeError)


def test_a_missing_column_keeps_the_key_error_as_the_cause(
    tmp_path: Path,
) -> None:
    """
    A perf row without a required column reports the file, row and column.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the exact message and a `KeyError` cause.
    :rtype: None
    """
    path = tmp_path / "perf.csv"
    path.write_text("probe,group\ncli.help,cli\n")
    with pytest.raises(PerfCsvError) as caught:
        read_rows(path)
    assert str(caught.value).startswith(f"{path}: row 2: ")
    assert isinstance(caught.value.__cause__, KeyError)


def test_read_dicts_keeps_line_breaks_inside_a_quoted_cell(
    tmp_path: Path,
) -> None:
    """
    A cell with a Windows line break comes back as written.

    :param Path tmp_path: A temporary folder.
    :returns: Nothing; a pass means the carriage return survives.
    :rtype: None
    """
    path = tmp_path / "cells.csv"
    write_text(path, 'note,x\r\n"a\r\nb",1\r\n')
    assert read_dicts(path) == [(2, {"note": "a\r\nb", "x": "1"})]


def test_read_dicts_opens_the_file_as_utf8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The encoding is set explicitly, not left to the machine's locale.

    :param Path tmp_path: A temporary folder.
    :param pytest.MonkeyPatch monkeypatch: Spies on `Path.open`.
    :returns: Nothing; a pass means a UTF-8 codec was asked for by name.
    :rtype: None
    """
    path = tmp_path / "cells.csv"
    write_text(path, "note\ncaf\u00e9\n")
    seen: list[object] = []
    real_open = Path.open

    def spy(self: Path, *args: object, **kwargs: object) -> object:
        seen.append(kwargs.get("encoding"))
        return real_open(self, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(Path, "open", spy)
    assert read_dicts(path) == [(2, {"note": "caf\u00e9"})]
    assert [codecs.lookup(str(name)).name for name in seen] == ["utf-8"]
