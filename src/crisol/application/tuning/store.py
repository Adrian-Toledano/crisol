"""The run store: `runs.csv`, one row per measured run.

The header is derived from the experiment and is the schema, as in
ADR-0032: the fixed columns, then one `factor_<name>` column per factor
(its coded value) and one `response_<name>` column per response. The first
column is the experiment hash. There is no migration: a file written for
another experiment (a different header, or rows with another hash) is
refused with both hashes named, and the file is never touched.

Each append is one write call (the header too, for a new file), so a
stopped program leaves whole rows. Rows are only added, never changed. A
failed run keeps its reason and has empty response cells; an unknown value
is an empty cell, never a zero.

The file is ordered constants, classes, then functions.
"""

import csv
import io
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from crisol.domain.tuning import Experiment, RunSetting
from crisol.domain.tuning_runs import (
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
    StartState,
)

HASH_COLUMN = "experiment_hash"
PLAN_COLUMNS = ("order", "block", "std_order", "kind", "replicate")
SETTING_COLUMNS = ("status", "flags", "context_length")
RESULT_COLUMNS = (
    "gpu_temp_c",
    "throttled",
    "foreign_gpu_mb",
    "dirty",
    "server_build",
    "started_at",
    "duration_s",
    "error",
)
FACTOR_PREFIX = "factor_"
RESPONSE_PREFIX = "response_"
FLAG_SEPARATOR = "\n"
HASH_SHOWN = 8


class RunStoreError(Exception):
    """
    The run file exists but cannot be used. The message names the file.
    """


def run_columns(experiment: Experiment) -> tuple[str, ...]:
    """
    Name the columns of `runs.csv` for this experiment, in file order.

    :param Experiment experiment: The experiment.
    :returns: The experiment hash, the plan columns, one coded column per
        factor, the status and setting columns, then one column per
        response and the remaining result columns.
    :rtype: tuple[str, ...]
    """
    factors = tuple(FACTOR_PREFIX + name for name in experiment.factor_names)
    responses = tuple(RESPONSE_PREFIX + name for name in experiment.responses)
    return (
        HASH_COLUMN,
        *PLAN_COLUMNS,
        *factors,
        *SETTING_COLUMNS,
        *responses,
        *RESULT_COLUMNS,
    )


def append_run(path: Path, experiment: Experiment, record: RunRecord) -> None:
    """
    Add one run to the file, creating it and its folder if needed.

    The header is written first when the file is new or empty, in the same
    write as the row.

    :param Path path: The `runs.csv` file.
    :param Experiment experiment: The experiment the run belongs to.
    :param RunRecord record: The run to add.
    :returns: Nothing.
    :rtype: None
    :raises RunStoreError: If the file belongs to another experiment.
    :raises OSError: If the file cannot be written.
    """
    check_schema(path, run_columns(experiment), experiment)
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists() or path.stat().st_size == 0
    out = io.StringIO()
    writer = csv.writer(out)
    if is_new:
        writer.writerow(run_columns(experiment))
    writer.writerow(to_row(experiment, record))
    with path.open("a", newline="", encoding="utf-8") as handle:
        handle.write(out.getvalue())


def check_schema(
    path: Path,
    columns: tuple[str, ...],
    experiment: Experiment,
) -> None:
    """
    Refuse a file that was written for another experiment.

    Only the header and the first row are looked at: a folder holds one
    experiment, so the first row names the hash of the whole file.

    :param Path path: The CSV file; a missing or empty one passes.
    :param tuple[str, ...] columns: The header this experiment expects.
    :param Experiment experiment: The experiment, for its hash.
    :returns: Nothing.
    :rtype: None
    :raises RunStoreError: If the header differs from `columns` or the
        first row carries another hash. The message names both hashes.
    :raises OSError: If the file cannot be read.
    """
    if not path.exists() or path.stat().st_size == 0:
        return
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = tuple(next(reader, ()))
        first = next(reader, [])
    found = first[0] if first else ""
    if header == columns and found in ("", experiment.file_hash):
        return
    found_text = found[:HASH_SHOWN] or "unknown"
    raise RunStoreError(
        f"{path}: the header or hash is not this experiment's: file has "
        f"hash {found_text}, this experiment has "
        f"{experiment.file_hash[:HASH_SHOWN]}"
    )


def to_row(experiment: Experiment, record: RunRecord) -> list[str]:
    """
    Turn a record into cells, in the order of `run_columns`.

    :param Experiment experiment: The experiment.
    :param RunRecord record: The run.
    :returns: The cells. Unknown values are empty strings.
    :rtype: list[str]
    """
    planned = record.planned
    setting = record.setting
    start = record.start
    return [
        experiment.file_hash,
        str(planned.order),
        str(planned.block),
        str(planned.std_order),
        planned.kind.value,
        str(planned.replicate),
        *(str(value) for value in planned.coded),
        record.status.value,
        FLAG_SEPARATOR.join(setting.flags),
        cell(setting.context_length),
        *(cell(record.value(name)) for name in experiment.responses),
        cell(start.gpu_temp_c),
        flag_cell(start.throttled),
        cell(start.foreign_gpu_mb),
        flag_cell(start.dirty),
        record.server_build,
        record.started_at.isoformat(),
        str(record.duration_s),
        record.error,
    ]


def cell(value: float | int | None) -> str:
    """
    Write a number as text, or nothing when it is unknown.

    :param float | int | None value: The number.
    :returns: Its text, or an empty string for None.
    :rtype: str
    """
    return "" if value is None else str(value)


def flag_cell(value: bool | None) -> str:
    """
    Write a yes/no value as text, or nothing when it is unknown.

    :param bool | None value: The value.
    :returns: "true", "false" or an empty string for None.
    :rtype: str
    """
    return "" if value is None else str(value).lower()


def read_runs(path: Path, experiment: Experiment) -> tuple[RunRecord, ...]:
    """
    Read every run of the file, in file order.

    :param Path path: The `runs.csv` file.
    :param Experiment experiment: The experiment, for the column names.
    :returns: The runs; empty when the file does not exist.
    :rtype: tuple[RunRecord, ...]
    :raises RunStoreError: If the file belongs to another experiment, a
        row is missing a column or has a value that cannot be read.
    :raises OSError: If the file exists and cannot be read.
    """
    if not path.exists():
        return ()
    check_schema(path, run_columns(experiment), experiment)
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return tuple(
        parse_row(path, experiment, number, row)
        for number, row in enumerate(rows, 2)
    )


def parse_row(
    path: Path,
    experiment: Experiment,
    number: int,
    row: dict[str, str],
) -> RunRecord:
    """
    Turn one CSV row back into a run.

    :param Path path: The file, for the error message.
    :param Experiment experiment: The experiment.
    :param int number: The line number of the row (the header is line 1).
    :param dict[str, str] row: The cells by column name.
    :returns: The run.
    :rtype: RunRecord
    :raises RunStoreError: If a column is missing or a value is invalid.
    """
    try:
        return RunRecord(
            planned=parse_planned(experiment, row),
            status=RunStatus(row["status"]),
            setting=parse_setting(row),
            responses=parse_responses(experiment.responses, row),
            start=parse_start(row),
            server_build=row["server_build"],
            started_at=datetime.fromisoformat(row["started_at"]),
            duration_s=float(row["duration_s"]),
            error=row["error"],
        )
    except (KeyError, TypeError, ValueError) as error:
        raise RunStoreError(f"{path}: row {number}: {error}") from error


def parse_planned(experiment: Experiment, row: dict[str, str]) -> PlannedRun:
    """
    Read the plan columns of a row.

    :param Experiment experiment: The experiment, for the factor names.
    :param dict[str, str] row: The cells by column name.
    :returns: The planned run.
    :rtype: PlannedRun
    :raises KeyError: If a column is missing.
    :raises ValueError: If a value is invalid.
    """
    coded = tuple(
        float(row[FACTOR_PREFIX + name]) for name in experiment.factor_names
    )
    return PlannedRun(
        order=int(row["order"]),
        block=int(row["block"]),
        std_order=int(row["std_order"]),
        kind=RunKind(row["kind"]),
        replicate=int(row["replicate"]),
        coded=coded,
    )


def parse_setting(row: dict[str, str]) -> RunSetting:
    """
    Read the settings columns of a row.

    :param dict[str, str] row: The cells by column name.
    :returns: The setting.
    :rtype: RunSetting
    :raises KeyError: If a column is missing.
    :raises ValueError: If the context length is not a number.
    """
    flags = row["flags"].split(FLAG_SEPARATOR) if row["flags"] else []
    context = row["context_length"]
    return RunSetting(tuple(flags), int(context) if context else None)


def parse_responses(
    names: Sequence[str],
    row: dict[str, str],
) -> tuple[tuple[str, float], ...]:
    """
    Read the response columns, leaving out the empty ones.

    :param Sequence[str] names: The response names.
    :param dict[str, str] row: The cells by column name.
    :returns: The (name, value) pairs that were measured.
    :rtype: tuple[tuple[str, float], ...]
    :raises KeyError: If a column is missing.
    :raises ValueError: If a value is not a number.
    """
    pairs = ((name, row[RESPONSE_PREFIX + name]) for name in names)
    return tuple((name, float(text)) for name, text in pairs if text)


def parse_start(row: dict[str, str]) -> StartState:
    """
    Read the start-state columns of a row.

    :param dict[str, str] row: The cells by column name.
    :returns: The start state.
    :rtype: StartState
    :raises KeyError: If a column is missing.
    :raises ValueError: If a value cannot be read.
    """
    temp = row["gpu_temp_c"]
    foreign = row["foreign_gpu_mb"]
    return StartState(
        gpu_temp_c=float(temp) if temp else None,
        throttled=flag_or_none(row["throttled"]),
        foreign_gpu_mb=int(foreign) if foreign else None,
        dirty=flag_or_none(row["dirty"]) is True,
    )


def flag_or_none(text: str) -> bool | None:
    """
    Read a yes/no cell, where an empty cell means unknown.

    :param str text: The cell: "true", "false" or empty.
    :returns: The value, or None for an empty cell.
    :rtype: bool | None
    :raises ValueError: If the text is anything else.
    """
    if not text:
        return None
    if text not in ("true", "false"):
        raise ValueError(f"expected true or false, not {text!r}")
    return text == "true"
