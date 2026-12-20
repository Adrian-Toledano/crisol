"""The plan service: an experiment file to a design report (Phase 7).

`plan_experiment` is the callable behind `crisol tune plan`. It loads the
file, builds the design, checks it and counts the runs already recorded.
It writes nothing and creates no folder.

`ExperimentSource` and the two helpers that turn loader and store errors
into `TuneError` are shared with the report and choose services.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from crisol.application.tuning.checks import check_design
from crisol.application.tuning.design import build_design
from crisol.application.tuning.store import (
    HASH_SHOWN,
    RunStoreError,
    read_runs,
)
from crisol.application.tuning.tools import PlanReport, TuneError
from crisol.config.settings import ConfigError
from crisol.domain.tuning import Experiment
from crisol.domain.tuning_runs import RunRecord

RUNS_NAME = "runs.csv"


@dataclass(frozen=True, slots=True)
class ExperimentSource:
    """
    Where experiments come from and where their results live.

    :ivar Callable[[Path], Experiment] load: Reads and validates a file;
        raises `ConfigError` for an invalid one.
    :ivar Path results_root: The folder that holds one folder per
        experiment.
    """

    load: Callable[[Path], Experiment]
    results_root: Path


def plan_experiment(
    source: ExperimentSource,
    find_leftover: Callable[[], str | None],
    path: Path,
) -> PlanReport:
    """
    Describe the design of an experiment file.

    :param ExperimentSource source: The loader and the results root.
    :param Callable[[], str | None] find_leftover: Gives the id of a
        scratch preset left by a crash, or None.
    :param Path path: The experiment file.
    :returns: The design, the count of runs done, the time estimate, the
        invalid corners and the warnings.
    :rtype: PlanReport
    :raises TuneError: If the file is invalid or `runs.csv` cannot be used.
    """
    experiment = load_experiment_file(source, path)
    plan = build_design(experiment)
    checks = check_design(experiment, plan)
    return PlanReport(
        experiment=experiment.name,
        model=experiment.model,
        plan=plan,
        runs_done=len(read_records(source, experiment)),
        minutes_estimate=checks.minutes,
        invalid_corners=checks.invalid_corners,
        warnings=checks.warnings,
        leftover_preset=find_leftover(),
        results_dir=results_dir(source, experiment),
    )


def load_experiment_file(source: ExperimentSource, path: Path) -> Experiment:
    """
    Load an experiment file.

    :param ExperimentSource source: The loader.
    :param Path path: The file.
    :returns: The experiment.
    :rtype: Experiment
    :raises TuneError: With the loader's message if the file is invalid.
    """
    try:
        return source.load(path)
    except ConfigError as error:
        raise TuneError(str(error)) from error


def results_dir(source: ExperimentSource, experiment: Experiment) -> Path:
    """
    Name the results folder of an experiment.

    :param ExperimentSource source: The results root.
    :param Experiment experiment: The experiment.
    :returns: `<root>/<name>-<first 8 of the file hash>`.
    :rtype: Path
    """
    short = experiment.file_hash[:HASH_SHOWN]
    return source.results_root / f"{experiment.name}-{short}"


def read_records(
    source: ExperimentSource, experiment: Experiment
) -> tuple[RunRecord, ...]:
    """
    Read the runs recorded for an experiment.

    :param ExperimentSource source: The results root.
    :param Experiment experiment: The experiment.
    :returns: The runs, empty when nothing was run yet.
    :rtype: tuple[RunRecord, ...]
    :raises TuneError: If `runs.csv` cannot be read or belongs to another
        experiment.
    """
    path = results_dir(source, experiment) / RUNS_NAME
    try:
        return read_runs(path, experiment)
    except (RunStoreError, OSError) as error:
        raise TuneError(str(error)) from error
