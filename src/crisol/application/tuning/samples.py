"""The sample store: `samples.csv`, the sensor readings of each run.

The file sits beside `runs.csv`. One row per reading, tagged with the
order of its run and the experiment hash, so a run's curve can be rebuilt
for the energy and phase-mean responses. Like `runs.csv` it is only
appended to, one write per call, and the header is the schema.

The file is ordered constants, then functions.
"""

import csv
import io
from collections.abc import Sequence
from pathlib import Path

from crisol.application.tuning.store import (
    HASH_COLUMN,
    RunStoreError,
    check_schema,
)
from crisol.domain.tuning import Experiment
from crisol.domain.tuning_runs import GpuReading, Phase, SensorSample

SAMPLES_NAME = "samples.csv"
COLUMNS = (
    HASH_COLUMN,
    "run_order",
    "at_s",
    "phase",
    "power_w",
    "temp_c",
    "sm_clock_mhz",
    "mem_clock_mhz",
    "util_gpu_pct",
    "util_mem_pct",
    "throttle_reasons",
    "mem_used_mb",
    "mem_total_mb",
)
REASON_SEPARATOR = "|"


def samples_path(runs_path: Path) -> Path:
    """
    Name the samples file that goes with a runs file.

    :param Path runs_path: The `runs.csv` file.
    :returns: `samples.csv` in the same folder.
    :rtype: Path
    """
    return runs_path.with_name(SAMPLES_NAME)


def append_samples(
    path: Path,
    experiment: Experiment,
    order: int,
    samples: Sequence[SensorSample],
) -> None:
    """
    Add the readings of one run, creating the file if needed.

    :param Path path: The `samples.csv` file.
    :param Experiment experiment: The experiment the run belongs to.
    :param int order: The order of the run the readings belong to.
    :param Sequence[SensorSample] samples: The readings, in time order.
    :returns: Nothing.
    :rtype: None
    :raises RunStoreError: If the file belongs to another experiment.
    :raises OSError: If the file cannot be written.
    """
    check_schema(path, COLUMNS, experiment)
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    out = io.StringIO()
    writer = csv.writer(out)
    if is_new:
        writer.writerow(COLUMNS)
    for sample in samples:
        writer.writerow(to_row(experiment, order, sample))
    with path.open("a", newline="", encoding="utf-8") as handle:
        handle.write(out.getvalue())


def to_row(
    experiment: Experiment,
    order: int,
    sample: SensorSample,
) -> list[str]:
    """
    Turn a reading into cells, in the order of `COLUMNS`.

    :param Experiment experiment: The experiment.
    :param int order: The run order.
    :param SensorSample sample: The reading.
    :returns: The cells.
    :rtype: list[str]
    """
    reading = sample.reading
    return [
        experiment.file_hash,
        str(order),
        str(sample.at_s),
        sample.phase.value,
        "" if reading.power_w is None else str(reading.power_w),
        str(reading.temp_c),
        str(reading.sm_clock_mhz),
        str(reading.mem_clock_mhz),
        str(reading.util_gpu_pct),
        str(reading.util_mem_pct),
        REASON_SEPARATOR.join(reading.throttle_reasons),
        str(reading.mem_used_mb),
        str(reading.mem_total_mb),
    ]


def read_samples(
    path: Path,
    experiment: Experiment,
) -> tuple[tuple[int, SensorSample], ...]:
    """
    Read every reading of the file, in file order.

    :param Path path: The `samples.csv` file.
    :param Experiment experiment: The experiment, for its hash.
    :returns: (run order, reading) pairs; empty when the file does not
        exist.
    :rtype: tuple[tuple[int, SensorSample], ...]
    :raises RunStoreError: If the file belongs to another experiment, a
        row is missing a column or has a value that cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    if not path.exists():
        return ()
    check_schema(path, COLUMNS, experiment)
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return tuple(
        parse_row(path, number, row) for number, row in enumerate(rows, 2)
    )


def parse_row(
    path: Path,
    number: int,
    row: dict[str, str],
) -> tuple[int, SensorSample]:
    """
    Turn one CSV row back into a reading.

    :param Path path: The file, for the error message.
    :param int number: The line number of the row (the header is line 1).
    :param dict[str, str] row: The cells by column name.
    :returns: The run order and the reading.
    :rtype: tuple[int, SensorSample]
    :raises RunStoreError: If a column is missing or a value is invalid.
    """
    try:
        reasons = row["throttle_reasons"]
        reading = GpuReading(
            power_w=float(row["power_w"]) if row["power_w"] else None,
            temp_c=float(row["temp_c"]),
            sm_clock_mhz=int(row["sm_clock_mhz"]),
            mem_clock_mhz=int(row["mem_clock_mhz"]),
            util_gpu_pct=int(row["util_gpu_pct"]),
            util_mem_pct=int(row["util_mem_pct"]),
            throttle_reasons=tuple(reasons.split(REASON_SEPARATOR))
            if reasons
            else (),
            mem_used_mb=int(row["mem_used_mb"]),
            mem_total_mb=int(row["mem_total_mb"]),
        )
        sample = SensorSample(float(row["at_s"]), Phase(row["phase"]), reading)
        return int(row["run_order"]), sample
    except (KeyError, TypeError, ValueError) as error:
        raise RunStoreError(f"{path}: row {number}: {error}") from error
