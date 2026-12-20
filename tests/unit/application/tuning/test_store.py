"""Tests for the run store: runs.csv header and rows.

The file is ordered constants, then tests.
"""

import csv
from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning.store import (
    RunStoreError,
    append_run,
    read_runs,
    run_columns,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import RunStatus, StartState
from tests.unit.application.tuning.store_support import (
    CTX,
    make_experiment,
    make_record,
)


def test_header_holds_hash_factors_and_responses() -> None:
    """
    The header is derived from the experiment, so it is the schema.

    :returns: None. A pass means the hash column, a column per factor and
        a column per response are present, in file order.
    :rtype: None
    """
    columns = run_columns(make_experiment())

    assert columns[0] == "experiment_hash"
    assert columns.index("factor_ctx") < columns.index("factor_kv_type")
    assert "response_gen_tps" in columns
    assert "response_vram_used_mb" in columns


def test_header_changes_with_the_factors() -> None:
    """
    Another set of factors gives another header.

    :returns: None. A pass means the two headers differ.
    :rtype: None
    """
    other = make_experiment(factors=(CTX,))

    assert run_columns(other) != run_columns(make_experiment())


def test_append_then_read_gives_the_same_record(tmp_path: Path) -> None:
    """
    A record written to the file reads back equal.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means every field survived the file.
    :rtype: None
    """
    path = tmp_path / "tune" / "runs.csv"
    experiment = make_experiment()
    record = make_record(2)

    append_run(path, experiment, record)

    assert read_runs(path, experiment) == (record,)


def test_each_append_adds_one_row_and_one_header(tmp_path: Path) -> None:
    """
    Two appends give one header and two rows, in order.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the file has three lines and the runs
        read back in the order they were written.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()

    append_run(path, experiment, make_record(1))
    append_run(path, experiment, make_record(2))

    with path.open(newline="", encoding="utf-8") as handle:
        lines = list(csv.reader(handle))
    assert len(lines) == 3
    orders = [r.planned.order for r in read_runs(path, experiment)]
    assert orders == [1, 2]


def test_failed_run_keeps_its_reason_and_no_responses(
    tmp_path: Path,
) -> None:
    """
    A failed run is stored with its error and empty response cells.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the status, reason and the missing
        responses read back as written.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    failed = make_record(3, RunStatus.FAILED)

    append_run(path, experiment, failed)

    (back,) = read_runs(path, experiment)
    assert back.status is RunStatus.FAILED
    assert back.error == "server exited"
    assert back.responses == ()


def test_unknown_values_read_back_as_none(tmp_path: Path) -> None:
    """
    An unknown start state and no context length stay unknown.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means None values are not turned into zeros.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    record = replace(
        make_record(),
        start=StartState(None, None, None, False),
        setting=RunSetting(()),
    )

    append_run(path, experiment, record)

    assert read_runs(path, experiment) == (record,)


def test_missing_file_reads_as_no_runs(tmp_path: Path) -> None:
    """
    A file that does not exist yet holds no runs.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means an empty tuple and no file is created.
    :rtype: None
    """
    path = tmp_path / "runs.csv"

    assert read_runs(path, make_experiment()) == ()
    assert not path.exists()


def test_unreadable_row_names_the_file_and_line(tmp_path: Path) -> None:
    """
    A row with a value that is not a number is reported, not skipped.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means RunStoreError names the file and line.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    append_run(path, experiment, make_record())
    text = path.read_text(encoding="utf-8").replace("12.5", "soon")
    path.write_text(text, encoding="utf-8")

    with pytest.raises(RunStoreError, match=r"runs\.csv: row 2"):
        read_runs(path, experiment)


def test_other_experiment_file_is_refused_with_its_hash(
    tmp_path: Path,
) -> None:
    """
    A file written for another experiment is not appended to or read.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means both calls raise, name the hash found in
        the file and the hash expected, and leave the file as it was.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    append_run(path, make_experiment(), make_record())
    before = path.read_text(encoding="utf-8")
    other = make_experiment(file_hash="b" * 64)

    with pytest.raises(RunStoreError, match=r"aaaaaaaa.*bbbbbbbb"):
        append_run(path, other, make_record(2))
    with pytest.raises(RunStoreError, match=r"aaaaaaaa.*bbbbbbbb"):
        read_runs(path, other)
    assert path.read_text(encoding="utf-8") == before


def test_other_header_is_refused_even_with_no_rows(tmp_path: Path) -> None:
    """
    A header from another set of factors is refused.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means appending raises and writes nothing.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    path.write_text("order,block\n", encoding="utf-8")

    with pytest.raises(RunStoreError, match="header"):
        append_run(path, make_experiment(), make_record())
    assert path.read_text(encoding="utf-8") == "order,block\n"
