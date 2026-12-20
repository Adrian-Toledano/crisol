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
from crisol.domain.tuning import Experiment, RunSetting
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


def header_line(experiment: Experiment) -> str:
    """
    Write the header line a store file of this experiment starts with.

    :param Experiment experiment: The experiment.
    :returns: The header with a line end.
    :rtype: str
    """
    return ",".join(run_columns(experiment)) + "\r\n"


def test_an_empty_file_is_started_with_a_header(tmp_path: Path) -> None:
    """
    A zero-byte file is treated as new.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one header and one row, and reading an
        empty file gives no runs.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    path.write_bytes(b"")
    experiment = make_experiment()
    assert read_runs(path, experiment) == ()

    append_run(path, experiment, make_record())

    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    assert tuple(rows[0]) == run_columns(experiment)
    assert len(rows) == 2


def test_a_header_only_file_gets_rows_without_a_second_header(
    tmp_path: Path,
) -> None:
    """
    A file that holds only the right header is kept as it is.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means reading gives no runs and an append adds
        one row under the same header.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    path.write_text(header_line(experiment), encoding="utf-8", newline="")
    assert read_runs(path, experiment) == ()

    append_run(path, experiment, make_record())

    text = path.read_text(encoding="utf-8")
    assert text.count("experiment_hash") == 1
    assert len(read_runs(path, experiment)) == 1


def test_a_first_row_without_a_hash_is_accepted(tmp_path: Path) -> None:
    """
    An empty hash cell does not name another experiment.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means appending works.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    blanks = "," * (len(run_columns(experiment)) - 1)
    text = header_line(experiment) + blanks + "\r\n"
    path.write_text(text, encoding="utf-8", newline="")

    append_run(path, experiment, make_record())

    assert path.read_bytes().decode("utf-8").startswith(text)


def test_a_garbage_hash_is_shown_cut_to_eight_characters(
    tmp_path: Path,
) -> None:
    """
    The message holds the first eight characters of each hash, no more.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means eight characters of each hash appear.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment(file_hash="b" * 64)
    path.write_text(header_line(experiment), encoding="utf-8", newline="")
    with path.open("a", encoding="utf-8", newline="") as handle:
        handle.write("zzzzzzzzzzzz," + "," * 20 + "\r\n")

    with pytest.raises(RunStoreError) as raised:
        append_run(path, experiment, make_record())
    message = str(raised.value)
    assert "hash zzzzzzzz," in message
    assert "zzzzzzzzz" not in message
    assert message.endswith("bbbbbbbb")


def test_a_header_without_rows_reports_an_unknown_hash(
    tmp_path: Path,
) -> None:
    """
    A wrong header and no first row names the hash as unknown.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the message says the file hash is
        unknown.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    path.write_text("order,block\n", encoding="utf-8")

    with pytest.raises(RunStoreError, match="hash unknown"):
        read_runs(path, make_experiment())


def test_a_flags_cell_with_a_blank_line_is_refused(tmp_path: Path) -> None:
    """
    Flags are split on line ends; a blank line is not a flag.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means RunStoreError naming the row.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    record = replace(make_record(), setting=RunSetting(("--a 1",), 4096))
    append_run(path, experiment, record)
    cell = ',"--a 1\n\n--b",'
    text = path.read_bytes().decode("utf-8").replace(",--a 1,", cell)
    path.write_bytes(text.encode("utf-8"))

    with pytest.raises(RunStoreError, match=r"row 2.*blank"):
        read_runs(path, experiment)


def test_flags_and_context_round_trip(tmp_path: Path) -> None:
    """
    Two flags and a context length are read back as written.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the same flags and context.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    record = replace(
        make_record(), setting=RunSetting(("--a 1", "--b 2"), 4096)
    )

    append_run(path, experiment, record)

    (back,) = read_runs(path, experiment)
    assert back.setting.flags == ("--a 1", "--b 2")
    assert back.setting.context_length == 4096


@pytest.mark.parametrize(
    ("throttled", "dirty"), [(True, True), (False, False), (None, False)]
)
def test_start_flags_round_trip(
    tmp_path: Path, throttled: bool | None, dirty: bool
) -> None:
    """
    The yes/no cells read back as written.

    :param Path tmp_path: A temporary folder.
    :param bool | None throttled: The throttled flag.
    :param bool dirty: The dirty flag.
    :returns: None. A pass means both flags survive.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    record = replace(
        make_record(), start=StartState(40.0, throttled, 3, dirty)
    )

    append_run(path, experiment, record)

    (back,) = read_runs(path, experiment)
    assert back.start.throttled is throttled
    assert back.start.dirty is dirty


def test_an_unclear_yes_no_cell_names_the_row(tmp_path: Path) -> None:
    """
    A throttled cell that is neither true nor false is refused.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the error names the second row and the
        value.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    append_run(path, experiment, make_record(1))
    append_run(path, experiment, make_record(2))
    text = path.read_text(encoding="utf-8")
    broken = text.replace("false", "maybe", 1)
    path.write_text(broken, encoding="utf-8", newline="")

    with pytest.raises(RunStoreError, match=r"row 2.*maybe"):
        read_runs(path, experiment)


def test_the_line_number_counts_from_the_header(tmp_path: Path) -> None:
    """
    A bad value in the third line is reported as row 3.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the message says row 3.
    :rtype: None
    """
    path = tmp_path / "runs.csv"
    experiment = make_experiment()
    plain = RunSetting(())
    append_run(path, experiment, replace(make_record(1), setting=plain))
    append_run(path, experiment, replace(make_record(2), setting=plain))
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[2] = lines[2].replace("12.5", "soon")
    path.write_text("".join(lines), encoding="utf-8", newline="")

    with pytest.raises(RunStoreError, match=r"row 3"):
        read_runs(path, experiment)


def test_append_creates_the_missing_folders(tmp_path: Path) -> None:
    """
    A run file in a folder that does not exist yet is created.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the nested folders and the row exist.
    :rtype: None
    """
    path = tmp_path / "a" / "b" / "runs.csv"
    experiment = make_experiment()

    append_run(path, experiment, make_record())

    assert len(read_runs(path, experiment)) == 1
