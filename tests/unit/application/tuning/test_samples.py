"""Tests for samples.csv, the sensor readings beside the runs.

The file is ordered constants, helpers, then tests.
"""

import csv
from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning.samples import (
    append_samples,
    samples_path,
)
from crisol.application.tuning.store import RunStoreError
from crisol.domain.tuning_runs import GpuReading, Phase, SensorSample
from tests.unit.application.tuning.store_support import make_experiment

IDLE = GpuReading(80.5, 61.0, 1800, 7000, 90, 40, (), 5000, 8188)
CAPPED = ("sw_power_cap", "hw_slowdown")
THROTTLED = GpuReading(115.0, 78.0, 1500, 7000, 99, 55, CAPPED, 5100, 8188)
SAMPLES = (
    SensorSample(0.25, Phase.PREFILL, IDLE),
    SensorSample(1.5, Phase.DECODE, THROTTLED),
)


def read_rows(path: Path) -> list[dict[str, str]]:
    """
    Read the CSV rows of a samples file by column name.

    :param Path path: The `samples.csv` file.
    :returns: One dict per data row.
    :rtype: list[dict[str, str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_samples_sit_beside_the_runs_file(tmp_path: Path) -> None:
    """
    The samples file is in the same folder as `runs.csv`.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the sibling path is `samples.csv`.
    :rtype: None
    """
    path = samples_path(tmp_path / "x-aaaaaaaa" / "runs.csv")

    assert path == tmp_path / "x-aaaaaaaa" / "samples.csv"


def test_samples_are_written_with_their_run_order(tmp_path: Path) -> None:
    """
    Samples written for a run are stored tagged with that run.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means every cell of each row is as written.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    experiment = make_experiment()

    append_samples(path, experiment, 4, SAMPLES)

    rows = read_rows(path)
    assert [r["run_order"] for r in rows] == ["4", "4"]
    assert [r["at_s"] for r in rows] == ["0.25", "1.5"]
    assert [r["phase"] for r in rows] == ["prefill", "decode"]
    assert [r["power_w"] for r in rows] == ["80.5", "115.0"]
    assert [r["mem_used_mb"] for r in rows] == ["5000", "5100"]
    assert {r["experiment_hash"] for r in rows} == {experiment.file_hash}
    assert [r["temp_c"] for r in rows] == ["61.0", "78.0"]
    assert [r["sm_clock_mhz"] for r in rows] == ["1800", "1500"]
    assert [r["mem_clock_mhz"] for r in rows] == ["7000", "7000"]
    assert [r["util_gpu_pct"] for r in rows] == ["90", "99"]
    assert [r["util_mem_pct"] for r in rows] == ["40", "55"]
    assert [r["mem_total_mb"] for r in rows] == ["8188", "8188"]


def test_an_unavailable_power_is_written_as_an_empty_cell(
    tmp_path: Path,
) -> None:
    """
    A sample with no power is written as an empty cell.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the cell is empty, not 0.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    unknown = SensorSample(0.5, Phase.DECODE, replace(IDLE, power_w=None))

    append_samples(path, make_experiment(), 1, (unknown,))

    assert [r["power_w"] for r in read_rows(path)] == [""]
    assert ",decode,," in path.read_text(encoding="utf-8")


def test_second_run_is_added_under_one_header(tmp_path: Path) -> None:
    """
    Samples of two runs share the file and keep the order they came in.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one header and runs 1 and 2 in order.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    experiment = make_experiment()

    append_samples(path, experiment, 1, SAMPLES[:1])
    append_samples(path, experiment, 2, SAMPLES[1:])

    assert [r["run_order"] for r in read_rows(path)] == ["1", "2"]
    assert path.read_text(encoding="utf-8").count("experiment_hash") == 1


def test_samples_of_another_experiment_are_refused(tmp_path: Path) -> None:
    """
    A samples file of another experiment is not appended to.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the call raises and names the hashes.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    append_samples(path, make_experiment(), 1, SAMPLES)
    other = make_experiment(file_hash="b" * 64)

    with pytest.raises(RunStoreError, match=r"aaaaaaaa.*bbbbbbbb"):
        append_samples(path, other, 2, SAMPLES)


def test_an_empty_samples_file_is_started_with_a_header(
    tmp_path: Path,
) -> None:
    """
    A zero-byte file is treated as new; a header-only file is kept.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one header each, and two rows each.
    :rtype: None
    """
    experiment = make_experiment()
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    append_samples(empty, experiment, 1, SAMPLES)
    only = tmp_path / "only.csv"
    append_samples(only, experiment, 1, ())
    assert read_rows(only) == []
    append_samples(only, experiment, 2, SAMPLES)
    for path in (empty, only):
        text = path.read_text(encoding="utf-8")
        assert text.count("experiment_hash") == 1
        assert len(read_rows(path)) == 2


def test_throttle_reasons_share_one_cell_with_a_bar(tmp_path: Path) -> None:
    """
    Two reasons are written as one cell joined by a vertical bar.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the cell holds both joined and an idle
        reading has an empty cell.
    :rtype: None
    """
    path = tmp_path / "samples.csv"

    append_samples(path, make_experiment(), 1, SAMPLES)

    idle, hot = read_rows(path)
    assert idle["throttle_reasons"] == ""
    assert hot["throttle_reasons"] == "sw_power_cap|hw_slowdown"


def test_a_garbage_samples_hash_is_shown_cut(tmp_path: Path) -> None:
    """
    The message holds the first eight characters of the file's hash.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means eight characters, not nine.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    experiment = make_experiment()
    append_samples(path, experiment, 1, SAMPLES)
    text = path.read_text(encoding="utf-8").replace("a" * 64, "q" * 20)
    path.write_text(text, encoding="utf-8", newline="")

    with pytest.raises(RunStoreError) as raised:
        append_samples(path, experiment, 2, SAMPLES)
    assert "hash qqqqqqqq," in str(raised.value)


def test_append_samples_creates_the_missing_folders(tmp_path: Path) -> None:
    """
    A samples file in a folder that does not exist yet is created.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the nested folders and the rows exist.
    :rtype: None
    """
    path = tmp_path / "a" / "b" / "samples.csv"

    append_samples(path, make_experiment(), 1, SAMPLES)

    assert len(read_rows(path)) == 2
