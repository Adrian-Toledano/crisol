"""Tests for samples.csv, the sensor readings beside the runs.

The file is ordered constants, helpers, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.tuning.samples import (
    append_samples,
    read_samples,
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


def test_samples_sit_beside_the_runs_file(tmp_path: Path) -> None:
    """
    The samples file is in the same folder as `runs.csv`.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the sibling path is `samples.csv`.
    :rtype: None
    """
    path = samples_path(tmp_path / "x-aaaaaaaa" / "runs.csv")

    assert path == tmp_path / "x-aaaaaaaa" / "samples.csv"


def test_samples_read_back_with_their_run_order(tmp_path: Path) -> None:
    """
    Samples written for a run read back equal, tagged with that run.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the throttle reasons and phases survive.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    experiment = make_experiment()

    append_samples(path, experiment, 4, SAMPLES)

    assert read_samples(path, experiment) == tuple(
        (4, sample) for sample in SAMPLES
    )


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

    rows = read_samples(path, experiment)
    assert [order for order, _ in rows] == [1, 2]
    assert path.read_text(encoding="utf-8").count("experiment_hash") == 1


def test_missing_file_reads_as_no_samples(tmp_path: Path) -> None:
    """
    A file that does not exist yet holds no samples.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means an empty tuple.
    :rtype: None
    """
    assert read_samples(tmp_path / "samples.csv", make_experiment()) == ()


def test_unreadable_sample_names_the_file_and_line(tmp_path: Path) -> None:
    """
    A sample row with a bad number is reported, not skipped.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means RunStoreError names the file and line.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    experiment = make_experiment()
    append_samples(path, experiment, 1, SAMPLES[:1])
    text = path.read_text(encoding="utf-8").replace("80.5", "hot")
    path.write_text(text, encoding="utf-8")

    with pytest.raises(RunStoreError, match=r"samples\.csv: row 2"):
        read_samples(path, experiment)


def test_samples_of_another_experiment_are_refused(tmp_path: Path) -> None:
    """
    A samples file of another experiment is not appended to or read.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means both calls raise and name the hashes.
    :rtype: None
    """
    path = tmp_path / "samples.csv"
    append_samples(path, make_experiment(), 1, SAMPLES)
    other = make_experiment(file_hash="b" * 64)

    with pytest.raises(RunStoreError, match=r"aaaaaaaa.*bbbbbbbb"):
        append_samples(path, other, 2, SAMPLES)
    with pytest.raises(RunStoreError, match=r"aaaaaaaa.*bbbbbbbb"):
        read_samples(path, other)
