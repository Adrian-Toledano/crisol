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


def test_a_run_id_not_in_the_file_removes_nothing(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 0 is returned and the file is unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    before = write_file(path, [make_result("a", "1")])
    assert remove_run(path, "zzz", write_if_changed) == 0
    assert path.read_bytes() == before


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
