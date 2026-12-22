"""Tests for `profile.csv`.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import UTC, datetime
from pathlib import Path

import pytest

from crisol.application.perf.perf_csv import PerfCsvError
from crisol.application.perf.perf_parts import PerfError
from crisol.application.perf.profile_csv import (
    COLUMNS,
    ProfileCsvRow,
    append_profile,
    read_profile_rows,
    select_run,
)
from crisol.domain.perf import FunctionProfile
from crisol.infrastructure.files.atomic_write import write_if_changed

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)


def make_row(
    command: str = "tune plan",
    function: str = "run",
    sha: str = "abc1234",
    stamp: datetime | None = NOW,
) -> ProfileCsvRow:
    """
    Build a row with every column known.

    :param str command: The profiled command.
    :param str function: The function name.
    :param str sha: The git commit.
    :param datetime | None stamp: When it ran.
    :returns: The row.
    :rtype: ProfileCsvRow
    """
    return ProfileCsvRow(
        function=FunctionProfile("m, x", function, 7, 3, 0.25, 0.5),
        command=command,
        timestamp=stamp,
        git_sha=sha,
        crisol_version="0.8.0",
        machine="cpu; 32 GiB",
        overhead_factor=1.45,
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


def test_new_file_gets_header_then_rows(tmp_path: Path) -> None:
    """
    A new file gets the header once, then one line per row.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the header equals the columns and two
        data lines follow in order.
    :rtype: None
    """
    path = tmp_path / "sub" / "profile.csv"
    append_profile(
        path,
        [make_row(function="a"), make_row(function="b")],
        write_if_changed,
    )
    cells = read_cells(path)
    assert tuple(cells[0]) == COLUMNS
    assert [line[COLUMNS.index("function")] for line in cells[1:]] == [
        "a",
        "b",
    ]


def test_second_append_keeps_one_header(tmp_path: Path) -> None:
    """
    A second append adds lines and no second header.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means three lines, one of them the header.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    append_profile(path, [make_row()], write_if_changed)
    append_profile(path, [make_row()], write_if_changed)
    assert len(read_cells(path)) == 3


def test_round_trip_keeps_every_field(tmp_path: Path) -> None:
    """
    Writing then reading gives the same rows, commas in text included.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the rows are equal.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    rows = [make_row(), make_row(stamp=None, sha="")]
    append_profile(path, rows, write_if_changed)
    assert read_profile_rows(path) == tuple(rows)


def test_missing_file_reads_as_empty(tmp_path: Path) -> None:
    """
    No file means no rows.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means an empty tuple.
    :rtype: None
    """
    assert read_profile_rows(tmp_path / "none.csv") == ()


def test_unknown_overhead_is_an_empty_cell(tmp_path: Path) -> None:
    """
    A row without an overhead factor writes an empty cell and reads None.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the cell is empty and the read is None.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    row = ProfileCsvRow(FunctionProfile("m", "f", 1, 1, 0.0, 0.0), "c")
    append_profile(path, [row], write_if_changed)
    header, line = read_cells(path)
    assert line[header.index("overhead_factor")] == ""
    assert read_profile_rows(path)[0].overhead_factor is None


def test_older_header_is_upgraded_on_append(tmp_path: Path) -> None:
    """
    A file with only the first columns is padded and keeps its rows.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the header is current and both rows read.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    old = COLUMNS[:5]
    path.write_text(",".join(old) + "\n" + ",".join(["x"] * 5) + "\n")
    append_profile(path, [make_row()], write_if_changed)
    assert tuple(read_cells(path)[0]) == COLUMNS


def test_unknown_header_is_refused(tmp_path: Path) -> None:
    """
    A header that is not a leading part of the columns is refused.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a PerfCsvError.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    path.write_text("nope,never\n1,2\n")
    with pytest.raises(PerfCsvError, match="unknown header"):
        append_profile(path, [make_row()], write_if_changed)


def test_missing_required_column_is_an_error(tmp_path: Path) -> None:
    """
    A file without `ncalls` cannot be read.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a PerfCsvError naming the row.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    path.write_text("command,module,function\nc,m,f\n")
    with pytest.raises(PerfCsvError, match="row 2"):
        read_profile_rows(path)


def test_invalid_value_is_an_error(tmp_path: Path) -> None:
    """
    A line the record refuses is reported with its line number.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a PerfCsvError for zero calls.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    header = "command,module,function,line,ncalls,tottime,cumtime\n"
    path.write_text(header + "c,m,f,1,0,0,0\n")
    with pytest.raises(PerfCsvError, match="row 2"):
        read_profile_rows(path)


def test_select_run_by_sha_keeps_that_commit() -> None:
    """
    A sha selects the rows of that commit only.

    :returns: None. A pass means only the rows with that sha.
    :rtype: None
    """
    rows = (make_row(sha="a"), make_row(sha="b"))
    assert select_run(rows, "b") == (rows[1],)


def test_select_run_by_sha_matches_its_start() -> None:
    """
    A short sha selects the commit whose sha starts with it.

    :returns: None. A pass means the rows of the long sha come back and
        the rows of another commit and of an empty sha do not.
    :rtype: None
    """
    rows = (make_row(sha="abc1234ffff"), make_row(sha="def5678"))
    assert select_run(rows, "abc") == (rows[0],)
    assert select_run(rows, "") == ()


def test_select_run_by_sha_keeps_the_latest_run_of_each_command() -> None:
    """
    A commit profiled twice shows only its latest run per command.

    :returns: None. A pass means the older run of the same sha is dropped
        and another command's only run is kept.
    :rtype: None
    """
    old = make_row(command="tune plan", sha="a", stamp=NOW)
    new = make_row(command="tune plan", sha="a", stamp=LATER)
    other = make_row(command="doctor", sha="a", stamp=NOW)
    assert select_run((old, new, other), "a") == (new, other)


def test_select_run_without_sha_keeps_latest_per_command() -> None:
    """
    No sha selects, for each command, the rows of its latest run.

    :returns: None. A pass means the older run of `tune plan` is dropped
        and the only run of `doctor` is kept.
    :rtype: None
    """
    old = make_row(command="tune plan", stamp=NOW)
    new = make_row(command="tune plan", stamp=LATER)
    other = make_row(command="doctor", stamp=NOW)
    assert select_run((old, new, other), None) == (new, other)


def test_select_run_keeps_every_function_of_the_latest_run() -> None:
    """
    All rows sharing the latest timestamp of a command are kept.

    :returns: None. A pass means both functions of the run.
    :rtype: None
    """
    a = make_row(function="a", stamp=LATER)
    b = make_row(function="b", stamp=LATER)
    old = make_row(function="c", stamp=NOW)
    assert select_run((old, a, b), None) == (a, b)


def test_select_run_finds_the_latest_run_when_rows_are_out_of_order() -> None:
    """
    The latest run wins by its timestamp, not by its place in the file.

    :returns: None. A pass means the newer run written first is kept and
        the older one written last is dropped.
    :rtype: None
    """
    new = make_row(function="n", stamp=LATER)
    old = make_row(function="o", stamp=NOW)
    assert select_run((new, old), None) == (new,)
    assert select_run((new, old), "abc") == (new,)


def test_select_run_prefers_a_dated_row_to_one_without_a_date() -> None:
    """
    A row with no timestamp is older than any dated row.

    :returns: None. A pass means the dated row is kept, wherever the
        undated one is; undated rows alone are all kept.
    :rtype: None
    """
    dated = make_row(function="d", stamp=NOW)
    undated = make_row(function="u", stamp=None)
    assert select_run((undated, dated), None) == (dated,)
    assert select_run((dated, undated), None) == (dated,)
    assert select_run((undated,), None) == (undated,)


def test_select_run_by_sha_takes_the_whole_sha_or_its_start_only() -> None:
    """
    The given text must be the start of the stored sha, not the reverse.

    :returns: None. A pass means the whole sha and its start match, and a
        text longer than the stored sha does not.
    :rtype: None
    """
    rows = (make_row(sha="abc1234"),)
    assert select_run(rows, "abc1234") == rows
    assert select_run(rows, "abc") == rows
    assert select_run(rows, "abc1234ff") == ()


def test_select_run_by_a_prefix_of_two_commits_is_refused() -> None:
    """
    :returns: None. A pass means the error names both commits.
    :rtype: None
    """
    rows = [make_row(sha="abc1111"), make_row(sha="abc2222")]
    with pytest.raises(PerfError, match="abc1111"):
        select_run(rows, "abc")


def test_a_profile_row_error_names_file_and_row_and_keeps_the_cause(
    tmp_path: Path,
) -> None:
    """
    The shared helper reports a profile row the same way as a perf row.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the message starts with `<path>: row 2: `
        and the cause is the original `KeyError`.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    path.write_text("command,module,function\nc,m,f\n")
    with pytest.raises(PerfCsvError) as caught:
        read_profile_rows(path)
    assert str(caught.value).startswith(f"{path}: row 2: ")
    assert isinstance(caught.value.__cause__, KeyError)


def test_empty_version_and_machine_cells_read_as_empty_text(
    tmp_path: Path,
) -> None:
    """
    Empty optional text cells read as empty strings, not placeholders.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means both fields are empty strings.
    :rtype: None
    """
    path = tmp_path / "profile.csv"
    row = ProfileCsvRow(FunctionProfile("m", "f", 1, 1, 0.0, 0.0), "c")
    append_profile(path, [row], write_if_changed)
    (read,) = read_profile_rows(path)
    assert (read.crisol_version, read.machine) == ("", "")
