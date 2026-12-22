"""Tests for `remove_run`, which deletes one run from the eval CSV.

Every file lives in a temporary directory; no real user path is touched.

The file is ordered constants, functions, then tests.
"""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from crisol.application.evals.remove_run import remove_run
from crisol.application.evals.results_csv import (
    EvalCsvError,
    append_eval_results,
)
from crisol.domain.evals import EvalResult
from crisol.infrastructure.files.atomic_write import write_if_changed

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
HEADER_13 = (
    "at,model,preset,think,suite,item_id,passed,detail,"
    "completion_tokens,server_build,run_id,item_hash,mode"
)
HEADER_11 = HEADER_13.rsplit(",", 2)[0]


class RecordingRewrite:
    """
    A `Rewrite` that only records its calls.

    :ivar list[tuple[Path, str]] calls: The (path, text) of each call.
    """

    def __init__(self) -> None:
        """
        :returns: Nothing.
        :rtype: None
        """
        self.calls: list[tuple[Path, str]] = []

    def __call__(self, path: Path, text: str) -> None:
        """
        Record one call.

        :param Path path: The file.
        :param str text: The new text.
        :returns: Nothing.
        :rtype: None
        """
        self.calls.append((path, text))


def raw_row(run_id: str, detail: str = "d", columns: int = 13) -> str:
    """
    Write one row by hand, without a line ending.

    :param str run_id: The run it belongs to.
    :param str detail: The detail cell, already quoted if needed.
    :param int columns: 13 for the current header, 11 for the older one.
    :returns: The row text.
    :rtype: str
    """
    cells = [
        "2026-12-19T12:00:00+00:00",
        "alpha",
        "",
        "",
        "gsm8k",
        "i1",
        "true",
        detail,
        "5",
        "b1",
        run_id,
        "h",
        "quick",
    ]
    return ",".join(cells[:columns])


def make_result(run_id: str, item_id: str, detail: str = "d") -> EvalResult:
    """
    Build one result of the given run.

    :param str run_id: The run it belongs to.
    :param str item_id: The item id.
    :param str detail: The detail cell.
    :returns: The result.
    :rtype: EvalResult
    """
    return EvalResult(
        item_id=item_id,
        suite="gsm8k",
        passed=True,
        detail=detail,
        model="alpha",
        at=NOW,
        run_id=run_id,
    )


def write_file(path: Path, results: list[EvalResult]) -> bytes:
    """
    Write the results to a new CSV and return its bytes.

    :param Path path: The file.
    :param list[EvalResult] results: The rows.
    :returns: The file content.
    :rtype: bytes
    """
    append_eval_results(path, results, write_if_changed)
    return path.read_bytes()


def test_the_rows_of_the_run_go_and_the_others_stay_identical(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the count is returned and the file equals
        the one written without that run, byte for byte.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    keep = [make_result("a", "1", 'a, "quoted"'), make_result("c", "3")]
    both = [keep[0], make_result("b", "2"), make_result("b", "9"), keep[1]]
    write_file(path, both)
    expected = write_file(tmp_path / "expected.csv", keep)
    removed = remove_run(path, "b", write_if_changed)
    assert removed == 2
    assert path.read_bytes() == expected


def test_kept_rows_keep_their_exact_text_in_a_hand_written_file(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the rewrite got the kept text exactly:
        mixed line endings, a multi-line quoted cell and a missing final
        newline all survive.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    multi = '"x\r\ny, ""z"""'
    parts = [
        HEADER_13 + "\r\n",
        raw_row("a") + "\n",
        raw_row("b", multi) + "\r\n",
        raw_row("a", multi) + "\r\n",
        raw_row("b") + "\n",
        raw_row("c", "last"),
    ]
    path.write_bytes("".join(parts).encode("utf-8"))
    rewrite = RecordingRewrite()
    removed = remove_run(path, "b", rewrite)
    kept = parts[0] + parts[1] + parts[3] + parts[5]
    assert removed == 2
    assert rewrite.calls == [(path, kept)]


def test_the_last_row_can_go_and_an_older_file_is_read(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means an 11-column file loses its last row
        (which has no final newline) and the rest stays as written.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    first = raw_row("a", columns=11) + "\n"
    path.write_bytes(
        (HEADER_11 + "\n" + first + raw_row("b", columns=11)).encode("utf-8")
    )
    rewrite = RecordingRewrite()
    assert remove_run(path, "b", rewrite) == 1
    assert rewrite.calls == [(path, HEADER_11 + "\n" + first)]


def test_lone_carriage_returns_end_lines_too(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a row ended by a lone CR is dropped or
        kept as its own line, not glued to the next one.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    parts = [
        HEADER_13 + "\r",
        raw_row("a") + "\r",
        raw_row("b") + "\r",
        raw_row("c") + "\r",
    ]
    path.write_bytes("".join(parts).encode("utf-8"))
    rewrite = RecordingRewrite()
    assert remove_run(path, "b", rewrite) == 1
    assert rewrite.calls == [(path, parts[0] + parts[1] + parts[3])]


def test_the_header_is_never_taken_for_a_row(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means asking for the run id `run_id`, the name
        of the column, removes nothing.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_text(
        HEADER_13 + "\n" + raw_row("a") + "\n", encoding="utf-8", newline=""
    )
    rewrite = RecordingRewrite()
    assert remove_run(path, "run_id", rewrite) == 0
    assert rewrite.calls == []


def test_a_row_too_short_to_hold_a_run_id_is_kept(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a row with exactly as many cells as the
        run id's position (so no run id), and a blank line, stay, and the
        other row goes.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    short = ",".join(["x"] * 10) + "\n"
    blank = "\n"
    parts = [HEADER_13 + "\n", short, blank, raw_row("b") + "\n"]
    path.write_bytes("".join(parts).encode("utf-8"))
    rewrite = RecordingRewrite()
    assert remove_run(path, "b", rewrite) == 1
    assert rewrite.calls == [(path, "".join(parts[:3]))]


def test_non_ascii_text_is_kept_as_utf8(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a non-ASCII detail is kept intact.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    kept = raw_row("a", "caf\u00e9 \u2713") + "\n"
    text = HEADER_13 + "\n" + kept + raw_row("b") + "\n"
    path.write_bytes(text.encode("utf-8"))
    rewrite = RecordingRewrite()
    assert remove_run(path, "b", rewrite) == 1
    assert rewrite.calls == [(path, HEADER_13 + "\n" + kept)]


def test_removing_every_row_leaves_only_the_header(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the rewrite got just the header line.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_text(
        HEADER_13 + "\n" + raw_row("a") + "\n", encoding="utf-8", newline=""
    )
    rewrite = RecordingRewrite()
    assert remove_run(path, "a", rewrite) == 1
    assert rewrite.calls == [(path, HEADER_13 + "\n")]


def test_a_run_id_not_in_the_file_removes_nothing(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 0 is returned, the rewrite is never
        called and the file is unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    before = write_file(path, [make_result("a", "1")])
    rewrite = RecordingRewrite()
    assert remove_run(path, "zzz", rewrite) == 0
    assert rewrite.calls == []
    assert path.read_bytes() == before


def test_a_run_id_must_match_the_whole_cell(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a run id that only appears as part of
        another cell, or as another column's value, removes nothing.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    text = HEADER_13 + "\n" + raw_row("abc") + "\n"
    path.write_text(text, encoding="utf-8", newline="")
    rewrite = RecordingRewrite()
    assert remove_run(path, "ab", rewrite) == 0
    assert remove_run(path, "alpha", rewrite) == 0
    assert rewrite.calls == []


def test_a_missing_file_is_an_error_naming_it(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means EvalCsvError names the file and none is
        created.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    with pytest.raises(EvalCsvError, match=r"none\.csv"):
        remove_run(path, "a", write_if_changed)
    assert not path.exists()


def test_an_unknown_header_is_refused_and_the_file_kept(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means EvalCsvError and the bytes unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_text("x,y\n1,2\n", encoding="utf-8")
    with pytest.raises(EvalCsvError, match="unknown header"):
        remove_run(path, "1", write_if_changed)
    assert path.read_text(encoding="utf-8") == "x,y\n1,2\n"
