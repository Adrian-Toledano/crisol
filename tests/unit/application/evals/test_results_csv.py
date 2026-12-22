"""Tests for the eval CSV: header as schema version, append, read back.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any

import pytest

from crisol.application.evals import results_csv
from crisol.application.evals.results_csv import (
    COLUMNS,
    OLDER_HEADERS,
    EvalCsvError,
    append_eval_results,
    check_header,
    read_eval_results,
)
from crisol.domain.evals import EvalResult
from crisol.infrastructure.files.atomic_write import write_if_changed

NOW = datetime(2026, 12, 19, 10, 30, tzinfo=UTC)


def make_result(
    item_id: str = "a",
    passed: bool = True,
    detail: str = "ok, with a comma",
    **changes: object,
) -> EvalResult:
    """
    Build a result with fixed values, overridden by `changes`.

    :param str item_id: The item id.
    :param bool passed: The verdict.
    :param str detail: The detail text.
    :param object changes: Other fields to set.
    :returns: The result.
    :rtype: EvalResult
    """
    fields: dict[str, object] = {
        "item_id": item_id,
        "suite": "gsm8k",
        "passed": passed,
        "detail": detail,
        "model": "m1",
        "at": NOW,
    }
    fields.update(changes)
    return EvalResult(**fields)  # type: ignore[arg-type]


def rows_of(path: Path) -> list[list[str]]:
    """
    Read the raw rows of a CSV file.

    :param Path path: The file.
    :returns: Every row, header first.
    :rtype: list[list[str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.reader(handle))


def test_a_new_file_gets_the_header_and_its_folder(tmp_path: Path) -> None:
    """
    Appending to a missing path creates the folder, the header and a row.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the file is header plus one row.
    :rtype: None
    """
    path = tmp_path / "deep" / "deeper" / "eval.csv"
    append_eval_results(path, [make_result()], write_if_changed)
    rows = rows_of(path)
    assert tuple(rows[0]) == COLUMNS
    assert len(rows) == 2


def test_a_second_append_keeps_earlier_rows_and_one_header(
    tmp_path: Path,
) -> None:
    """
    Runs accumulate: the header is written once and rows are never lost.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when three rows follow one header, in order.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(path, [make_result("a")], write_if_changed)
    append_eval_results(
        path, [make_result("b"), make_result("c")], write_if_changed
    )
    rows = rows_of(path)
    assert [row[COLUMNS.index("item_id")] for row in rows[1:]] == [
        "a",
        "b",
        "c",
    ]
    assert rows.count(list(COLUMNS)) == 1


def test_a_result_survives_a_write_and_a_read(tmp_path: Path) -> None:
    """
    Every field, including unknown ones, reads back equal.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the read results equal the written ones.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    full = make_result(
        "a",
        False,
        preset="agent",
        think=False,
        completion_tokens=12,
        server_build="b1234-abcdef0",
        run_id="2026-12-19T10:30:00+00:00",
    )
    empty = make_result("b", think=None, completion_tokens=None)
    append_eval_results(path, [full, empty], write_if_changed)
    assert read_eval_results(path) == (full, empty)


def test_the_column_order_starts_with_the_time_and_the_model() -> None:
    """
    The column order is documented: the time and the model come first.

    :returns: Nothing. Passes when `at` and `model` lead the header.
    :rtype: None
    """
    assert COLUMNS[:2] == ("at", "model")


def test_a_missing_file_reads_as_empty(tmp_path: Path) -> None:
    """
    Reading a path that does not exist gives no results.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the result is an empty tuple.
    :rtype: None
    """
    assert read_eval_results(tmp_path / "none.csv") == ()


def test_an_unknown_header_is_refused_and_the_file_kept(
    tmp_path: Path,
) -> None:
    """
    A file with a header this program does not know is never overwritten.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when append raises `EvalCsvError` naming the
        file and the file text is unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    data = b"x,y\r\n1,2\r\n"
    path.write_bytes(data)
    with pytest.raises(EvalCsvError, match=r"eval\.csv"):
        append_eval_results(path, [make_result()], write_if_changed)
    assert path.read_bytes() == data


def test_an_older_known_header_is_migrated_with_padded_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The migration hook rewrites an older known header with the current
    one and pads the old rows, before the new row is appended.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: Declares a pretend older header.
    :returns: Nothing. Passes when the old row is padded, the header is
        current and the new row follows.
    :rtype: None
    """
    older = COLUMNS[:-1]
    monkeypatch.setattr(results_csv, "OLDER_HEADERS", (older,))
    path = tmp_path / "eval.csv"
    path.write_text(
        ",".join(older) + "\r\n" + ",".join("v" * len(older)) + "\r\n",
        encoding="utf-8",
        newline="",
    )
    append_eval_results(path, [make_result("n")], write_if_changed)
    rows = rows_of(path)
    assert tuple(rows[0]) == COLUMNS
    assert rows[1] == ["v"] * len(older) + [""]
    assert rows[2][COLUMNS.index("item_id")] == "n"


def test_a_bad_row_names_the_file_and_the_line(tmp_path: Path) -> None:
    """
    A row with a value that cannot be read stops the read with a message.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the error names the file and line 2.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(path, [make_result()], write_if_changed)
    text = path.read_text(encoding="utf-8").replace("true", "maybe")
    path.write_text(text, encoding="utf-8", newline="")
    with pytest.raises(EvalCsvError, match=r"eval\.csv: row 2"):
        read_eval_results(path)


def test_check_header_accepts_missing_empty_and_current_files(
    tmp_path: Path,
) -> None:
    """
    A path with nothing to protect, or the current header, is fine.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when no error is raised for a missing file,
        an empty one and a current one.
    :rtype: None
    """
    check_header(tmp_path / "missing.csv")
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    check_header(empty)
    current = tmp_path / "eval.csv"
    append_eval_results(current, [make_result()], write_if_changed)
    check_header(current)


def test_check_header_refuses_an_unknown_header_without_writing(
    tmp_path: Path,
) -> None:
    """
    An unknown header is reported before any run, and nothing is changed.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when `EvalCsvError` names the file and the
        bytes are unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    data = b"x,y\r\n"
    path.write_bytes(data)
    with pytest.raises(EvalCsvError, match=r"eval\.csv"):
        check_header(path)
    assert path.read_bytes() == data


def test_read_refuses_an_unknown_header(tmp_path: Path) -> None:
    """
    A file of another program is not read as eval results.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the read raises `EvalCsvError` naming
        the file.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_text("x,y\r\n1,2\r\n", encoding="utf-8", newline="")
    with pytest.raises(EvalCsvError, match=r"eval\.csv.*header"):
        read_eval_results(path)


def test_read_of_an_empty_file_gives_no_results(tmp_path: Path) -> None:
    """
    An empty file has no header and no rows.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the result is an empty tuple.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_bytes(b"")
    assert read_eval_results(path) == ()


def test_a_short_row_is_an_error_naming_its_line(tmp_path: Path) -> None:
    """
    A row with fewer cells than the header stops the read with a message,
    instead of giving a result with missing values.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the error names the file and line 3.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(path, [make_result("a")], write_if_changed)
    with path.open("a", newline="", encoding="utf-8") as handle:
        handle.write("2026-12-19T10:30:00+00:00,m1\r\n")
    with pytest.raises(EvalCsvError, match=r"eval\.csv: row 3"):
        read_eval_results(path)


def test_a_block_is_appended_with_one_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    All rows of a call go out in one write, so a crash cannot leave half
    a block.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: Counts the writes.
    :returns: Nothing. Passes when three rows and a header take one write.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    writes: list[str] = []
    real_open = Path.open

    class Spy:
        """
        Wraps a file handle and records what is written.
        """

        def __init__(self, handle: IO[str]) -> None:
            """
            Keep the handle.

            :param IO[str] handle: The real handle.
            :returns: Nothing.
            :rtype: None
            """
            self.handle = handle

        def __enter__(self) -> "Spy":
            """
            Enter the real handle.

            :returns: This spy.
            :rtype: Spy
            """
            self.handle.__enter__()
            return self

        def __exit__(self, *args: object) -> None:
            """
            Close the real handle.

            :param object args: The exception data.
            :returns: Nothing.
            :rtype: None
            """
            self.handle.__exit__(*args)  # type: ignore[arg-type]

        def write(self, text: str) -> int:
            """
            Record and forward a write.

            :param str text: The text.
            :returns: The count written.
            :rtype: int
            """
            writes.append(text)
            return self.handle.write(text)

    def spy_open(self: Path, *args: Any, **kwargs: Any) -> Any:
        """
        Open for real, wrapping files opened for appending.

        :param Path self: The path.
        :param Any args: Open arguments.
        :param Any kwargs: Open keywords.
        :returns: The handle or a spy over it.
        :rtype: Any
        """
        handle = real_open(self, *args, **kwargs)
        return Spy(handle) if args and args[0] == "a" else handle

    monkeypatch.setattr(Path, "open", spy_open)
    results = [make_result("a"), make_result("b"), make_result("c")]
    append_eval_results(path, results, write_if_changed)
    assert len(writes) == 1
    assert len(rows_of(path)) == 4


def test_a_carriage_return_and_non_ascii_text_survive_a_round_trip(
    tmp_path: Path,
) -> None:
    """
    A detail with a lone carriage return and accents reads back as it
    was written.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the read result equals the written one.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    odd = make_result("a", detail="line\rbreak, año \u2713")
    append_eval_results(path, [odd], write_if_changed)
    assert read_eval_results(path) == (odd,)


def test_an_empty_file_gets_the_header_on_append(tmp_path: Path) -> None:
    """
    A file with no bytes is treated as new.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the header is the first line.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_bytes(b"")
    append_eval_results(path, [make_result()], write_if_changed)
    assert tuple(rows_of(path)[0]) == COLUMNS


def test_a_one_byte_file_is_not_empty_and_is_refused(tmp_path: Path) -> None:
    """
    A file with a single stray byte is someone else's file, not a new one.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when append raises and the byte stays.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_bytes(b"x")
    with pytest.raises(EvalCsvError, match=r"eval\.csv"):
        append_eval_results(path, [make_result()], write_if_changed)
    assert path.read_bytes() == b"x"


def test_a_bad_flag_says_what_was_expected(tmp_path: Path) -> None:
    """
    The message of a bad boolean cell names the allowed values.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the error holds "expected true or
        false" and the bad text.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(path, [make_result()], write_if_changed)
    text = path.read_text(encoding="utf-8").replace("true", "maybe")
    path.write_text(text, encoding="utf-8", newline="")
    with pytest.raises(
        EvalCsvError, match="expected true or false, not 'maybe'"
    ):
        read_eval_results(path)


def test_the_hash_and_the_mode_are_the_last_two_columns() -> None:
    """
    The new columns are appended after `run_id`, never inserted.

    :returns: Nothing. Passes when the header ends with them in order.
    :rtype: None
    """
    assert COLUMNS[-3:] == ("run_id", "item_hash", "mode")


def test_the_item_hash_and_the_mode_survive_a_write_and_a_read(
    tmp_path: Path,
) -> None:
    """
    Both new fields read back as written.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the read result equals the written one.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    written = make_result("a", item_hash="abc123", mode="quick")
    append_eval_results(path, [written], write_if_changed)
    assert read_eval_results(path) == (written,)


def test_a_file_of_the_first_version_reads_with_empty_new_fields(
    tmp_path: Path,
) -> None:
    """
    A file written before the two columns exist is a known older header:
    its rows read with an empty hash and mode, and appending migrates it.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the old row reads empty, and after an
        append the file has the current header, the padded old row and the
        new row with its values.
    :rtype: None
    """
    older = COLUMNS[:-2]
    assert older in OLDER_HEADERS
    path = tmp_path / "eval.csv"
    cells = dict.fromkeys(older, "x")
    cells.update(
        at=NOW.isoformat(), think="", passed="true", completion_tokens=""
    )
    cells.update(suite="gsm8k", item_id="old", model="m1", preset="")
    path.write_text(
        ",".join(older)
        + "\r\n"
        + ",".join(cells[name] for name in older)
        + "\r\n",
        encoding="utf-8",
        newline="",
    )
    (before,) = read_eval_results(path)
    assert (before.item_hash, before.mode) == ("", "")
    fresh = make_result("n", item_hash="h", mode="full")
    append_eval_results(path, [fresh], write_if_changed)
    rows = rows_of(path)
    assert tuple(rows[0]) == COLUMNS
    assert rows[1][-2:] == ["", ""]
    assert read_eval_results(path)[1] == fresh


def test_the_file_is_opened_as_utf8_with_no_newline_translation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Specify how both readers open the file, whatever the locale is.

    :param Path tmp_path: Temporary folder.
    :param pytest.MonkeyPatch monkeypatch: Spies on `Path.open`.
    :returns: None when every open of the file asks for UTF-8 and
        `newline=""`.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    append_eval_results(path, [make_result()], write_if_changed)
    calls: list[dict[str, object]] = []
    original = Path.open

    def spy(self: Path, *args: Any, **kwargs: Any) -> Any:
        calls.append(kwargs)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy)
    check_header(path)
    read_eval_results(path)
    assert len(calls) == 3
    for kwargs in calls:
        assert kwargs == {"newline": "", "encoding": "utf-8"}


def test_the_three_run_mode_spellings_are_stored_as_plain_text(
    tmp_path: Path,
) -> None:
    """
    The `mode` column holds exactly `quick`, `full` or `quick-stopped`, and
    a stored row with each spelling loads back with that mode.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the written cells are the three
        spellings and the read modes equal them.
    :rtype: None
    """
    spellings = ["quick", "full", "quick-stopped"]
    path = tmp_path / "eval.csv"
    results = [
        make_result(f"i{n}", mode=mode) for n, mode in enumerate(spellings)
    ]
    append_eval_results(path, results, write_if_changed)
    written = [row[-1] for row in rows_of(path)[1:]]
    assert written == spellings
    assert [r.mode for r in read_eval_results(path)] == spellings
