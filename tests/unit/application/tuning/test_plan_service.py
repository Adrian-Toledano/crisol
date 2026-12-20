"""Tests for the plan service: an experiment file to a design report.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning.plan_service import (
    ExperimentSource,
    plan_experiment,
)
from crisol.application.tuning.store import (
    HASH_SHOWN,
    RunStoreError,
    append_run,
)
from crisol.application.tuning.tools import PlanReport, TuneError
from crisol.config.settings import ConfigError
from crisol.domain.tuning import Design, DesignType, Experiment
from crisol.domain.tuning_runs import RunStatus
from tests.unit.application.tuning.store_support import (
    make_experiment,
    make_record,
)

FILE = Path("exp.yaml")


def source_of(root: Path, experiment: Experiment) -> ExperimentSource:
    """
    Build a source whose loader always returns one experiment.

    :param Path root: The results root.
    :param Experiment experiment: What the loader returns.
    :returns: The source.
    :rtype: ExperimentSource
    """

    def load(path: Path) -> Experiment:
        """
        Return the fixed experiment.

        :param Path path: Ignored.
        :returns: The experiment.
        :rtype: Experiment
        """
        del path
        return experiment

    return ExperimentSource(load, root)


def no_leftover() -> str | None:
    """
    Report a clean `models.yaml`.

    :returns: None.
    :rtype: str | None
    """
    return None


def plan_of(
    root: Path,
    experiment: Experiment,
    leftover: str | None = None,
) -> PlanReport:
    """
    Run the service with a fixed loader and leftover.

    :param Path root: The results root.
    :param Experiment experiment: The experiment.
    :param str | None leftover: The scratch preset the check finds.
    :returns: The report.
    :rtype: PlanReport
    """
    return plan_experiment(source_of(root, experiment), lambda: leftover, FILE)


def test_report_names_the_experiment_and_its_design(tmp_path: Path) -> None:
    """
    The report carries the name, the model and the generated design.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means 2 corners-per-replicate and the centers
        make 10 planned runs and the names come from the file.
    :rtype: None
    """
    experiment = make_experiment()

    report = plan_of(tmp_path, experiment)

    assert report.experiment == "ctx-kv"
    assert report.model == "qwen3-1.7b-q8_0"
    assert len(report.plan.runs) == 10
    assert report.minutes_estimate > 0


def test_results_dir_is_named_by_name_and_hash(tmp_path: Path) -> None:
    """
    The results folder is `<name>-<first 8 of the hash>` under the root.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the path matches and nothing was made.
    :rtype: None
    """
    experiment = make_experiment()

    report = plan_of(tmp_path, experiment)

    expected = tmp_path / f"ctx-kv-{experiment.file_hash[:HASH_SHOWN]}"
    assert report.results_dir == expected
    assert not expected.exists()


def test_runs_done_counts_the_recorded_runs(tmp_path: Path) -> None:
    """
    Runs already in `runs.csv` are counted, whatever their status.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means two records give runs_done 2.
    :rtype: None
    """
    experiment = make_experiment()
    report = plan_of(tmp_path, experiment)
    path = report.results_dir / "runs.csv"
    append_run(path, experiment, make_record(1))
    append_run(path, experiment, make_record(2, RunStatus.FAILED))

    assert plan_of(tmp_path, experiment).runs_done == 2


def test_leftover_preset_is_passed_through(tmp_path: Path) -> None:
    """
    A scratch preset left by a crash shows up in the report.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the id is in the report.
    :rtype: None
    """
    report = plan_of(tmp_path, make_experiment(), "qwen3-1.7b-q8_0:tune")

    assert report.leftover_preset == "qwen3-1.7b-q8_0:tune"


def test_no_center_points_gives_a_warning(tmp_path: Path) -> None:
    """
    A design without centers warns that curvature cannot be tested.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a warning mentions the centers.
    :rtype: None
    """
    design = replace(Design(DesignType.FULL), center_points=0)

    report = plan_of(tmp_path, make_experiment(design=design))

    assert any("center" in text for text in report.warnings)
    assert len(report.plan.runs) == 8


def test_loader_error_becomes_a_tune_error(tmp_path: Path) -> None:
    """
    An invalid file is reported as a `TuneError` with the loader's text.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the message survives.
    :rtype: None
    """

    def load(path: Path) -> Experiment:
        """
        Fail like the loader does.

        :param Path path: The file.
        :returns: Never returns.
        :rtype: Experiment
        :raises ConfigError: Always.
        """
        raise ConfigError(f"{path}: factors: must not be empty")

    source = ExperimentSource(load, tmp_path)

    with pytest.raises(TuneError, match="factors: must not be empty"):
        plan_experiment(source, no_leftover, FILE)


def test_store_error_becomes_a_tune_error(tmp_path: Path) -> None:
    """
    A `runs.csv` of another experiment is reported as a `TuneError`.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the store's message survives.
    :rtype: None
    """
    experiment = make_experiment()
    folder = plan_of(tmp_path, experiment).results_dir
    other = replace(experiment, file_hash="b" * 64)
    append_run(folder / "runs.csv", other, make_record(1))

    with pytest.raises(TuneError) as caught:
        plan_of(tmp_path, experiment)

    assert isinstance(caught.value.__cause__, RunStoreError)
