"""Tests for the shared CSV plumbing of the append-only result files.

The file is ordered constants, classes, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.csv_store import (
    append_lines,
    is_missing_or_empty,
    migrate_header,
)

COLUMNS = ("a", "b", "c")
OLDER = ("a", "b")


class StoreError(Exception):
    """The error the tests ask the helper to raise."""


class RecordingRewrite:
    """
    A `Rewrite` that keeps what it was given.

    :ivar list[tuple[Path, str]] calls: The paths and texts, in order.
    """

    def __init__(self) -> None:
        """
        Start with no calls.

        :returns: Nothing.
        :rtype: None
        """
        self.calls: list[tuple[Path, str]] = []

    def __call__(self, path: Path, text: str) -> None:
        """
        Record one replace.

        :param Path path: The file.
        :param str text: The new text.
        :returns: Nothing.
        :rtype: None
        """
        self.calls.append((path, text))


def older_only(header: tuple[str, ...]) -> bool:
    """
    Accept the one older header of the tests.

    :param tuple[str, ...] header: The header found.
    :returns: True for `OLDER`.
    :rtype: bool
    """
    return header == OLDER


def test_a_missing_or_empty_file_holds_no_data(tmp_path: Path) -> None:
    """
    Check the three states of a file.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means missing and empty count as no data and a
        file with bytes does not.
    :rtype: None
    """
    empty = tmp_path / "empty.csv"
    empty.write_text("")
    full = tmp_path / "full.csv"
    full.write_text("a\n")
    assert is_missing_or_empty(tmp_path / "none.csv")
    assert is_missing_or_empty(empty)
    assert not is_missing_or_empty(full)


def test_a_new_file_gets_the_header_and_the_rows(tmp_path: Path) -> None:
    """
    Append to a file in a folder that does not exist.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the folder is made and the bytes are the
        header then the rows with CRLF line ends.
    :rtype: None
    """
    path = tmp_path / "deep" / "out.csv"
    append_lines(path, COLUMNS, [("1", "2", "3"), ("4", "5", "6")])
    assert path.read_bytes() == b"a,b,c\r\n1,2,3\r\n4,5,6\r\n"


def test_a_second_append_keeps_one_header(tmp_path: Path) -> None:
    """
    Append twice.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the header is written once.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    append_lines(path, COLUMNS, [("1", "2", "3")])
    append_lines(path, COLUMNS, [("4", "5", "6")])
    assert path.read_bytes() == b"a,b,c\r\n1,2,3\r\n4,5,6\r\n"


def test_an_empty_file_is_treated_as_new(tmp_path: Path) -> None:
    """
    Append to a file that exists with no bytes.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the header is written and the migration
        is not asked.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    path.write_text("")
    asked: list[Path] = []
    append_lines(path, COLUMNS, [("1", "2", "3")], asked.append)
    assert path.read_bytes() == b"a,b,c\r\n1,2,3\r\n"
    assert asked == []


def test_cells_are_quoted_when_they_need_it(tmp_path: Path) -> None:
    """
    Append a cell with a comma and a number.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the comma cell is quoted and the number
        is written as text.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    append_lines(path, COLUMNS, [("x,y", 7, "")])
    assert path.read_bytes() == b'a,b,c\r\n"x,y",7,\r\n'


def test_an_existing_file_goes_through_the_migration_first(
    tmp_path: Path,
) -> None:
    """
    Append to a file with data and a migration that records the call.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the migration saw the path before the
        rows were added and the new file case did not call it.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    path.write_bytes(b"a,b,c\r\n1,2,3\r\n")
    seen: list[str] = []
    append_lines(
        path,
        COLUMNS,
        [("4", "5", "6")],
        lambda found: seen.append(found.read_bytes().decode()),
    )
    assert seen == ["a,b,c\r\n1,2,3\r\n"]
    assert path.read_bytes() == b"a,b,c\r\n1,2,3\r\n4,5,6\r\n"


def test_a_refused_file_is_kept_untouched(tmp_path: Path) -> None:
    """
    Append to a file whose migration raises.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the error comes out and no row is added.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    path.write_bytes(b"x\r\n1\r\n")

    def refuse(found: Path) -> None:
        raise StoreError(str(found))

    with pytest.raises(StoreError):
        append_lines(path, COLUMNS, [("4", "5", "6")], refuse)
    assert path.read_bytes() == b"x\r\n1\r\n"


def test_the_current_header_is_left_alone(tmp_path: Path) -> None:
    """
    Migrate a file that is already current.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means nothing was rewritten.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    path.write_text("a,b,c\r\n1,2,3\r\n")
    rewrite = RecordingRewrite()
    migrate_header(path, COLUMNS, older_only, rewrite, StoreError)
    assert rewrite.calls == []


def test_an_older_header_is_upgraded_and_rows_padded(
    tmp_path: Path,
) -> None:
    """
    Migrate a file with the older header and two rows.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means one replace with the new header, each
        row padded by one empty cell, and CRLF line ends.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    path.write_text("a,b\n1,2\n3,4\n")
    rewrite = RecordingRewrite()
    migrate_header(path, COLUMNS, older_only, rewrite, StoreError)
    assert rewrite.calls == [(path, "a,b,c\r\n1,2,\r\n3,4,\r\n")]


def test_an_unknown_header_is_refused_with_the_file_named(
    tmp_path: Path,
) -> None:
    """
    Migrate a file with a header nobody knows.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means the given error carries the path and the
        header, and nothing was rewritten.
    :rtype: None
    """
    path = tmp_path / "out.csv"
    path.write_text("x,y\n1,2\n")
    rewrite = RecordingRewrite()
    with pytest.raises(StoreError) as caught:
        migrate_header(path, COLUMNS, older_only, rewrite, StoreError)
    assert str(caught.value) == f"{path}: unknown header ['x', 'y']"
    assert rewrite.calls == []


def test_a_blank_file_is_refused_with_an_empty_header(
    tmp_path: Path,
) -> None:
    """
    Migrate a file with no bytes and one with only a line break.

    :param Path tmp_path: A temporary folder.
    :returns: None; a pass means each error lists an empty header `[]`
        and nothing was rewritten.
    :rtype: None
    """
    for name, text in (("zero.csv", ""), ("break.csv", "\n")):
        path = tmp_path / name
        path.write_text(text)
        rewrite = RecordingRewrite()
        with pytest.raises(StoreError) as caught:
            migrate_header(path, COLUMNS, older_only, rewrite, StoreError)
        assert str(caught.value) == f"{path}: unknown header []"
        assert rewrite.calls == []
