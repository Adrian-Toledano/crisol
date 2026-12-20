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
from crisol.domain.tuning import (
    Design,
    DesignType,
    Experiment,
    Factor,
    FactorKind,
)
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


def test_the_loader_receives_the_given_path(tmp_path: Path) -> None:
    """
    Pass the experiment file path on to the loader.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the loader saw exactly the path given.
    :rtype: None
    """
    seen: list[Path] = []

    def load(path: Path) -> Experiment:
        """
        Record the path and return the fixed experiment.

        :param Path path: The file.
        :returns: The experiment.
        :rtype: Experiment
        """
        seen.append(path)
        return make_experiment()

    plan_experiment(ExperimentSource(load, tmp_path), no_leftover, FILE)

    assert seen == [FILE]


def test_an_invalid_corner_is_listed_in_the_report(tmp_path: Path) -> None:
    """
    Carry the design check's invalid corners into the report.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a micro-batch above the batch gives
        invalid corner lines, and a valid design gives none.
    :rtype: None
    """
    batch = Factor(
        name="batch",
        kind=FactorKind.NUMERIC,
        flag="--batch-size",
        low=256,
        high=2048,
    )
    wide = Factor(
        name="ubatch",
        kind=FactorKind.NUMERIC,
        flag="--ubatch-size",
        low=512,
        high=4096,
    )
    design = Design(DesignType.FULL, 0, 1)
    clash = make_experiment(factors=(batch, wide), design=design)

    report = plan_of(tmp_path, clash)

    assert len(report.invalid_corners) == 3
    assert all("above batch" in line for line in report.invalid_corners)
    assert plan_of(tmp_path, make_experiment()).invalid_corners == ()


def test_an_unreadable_runs_file_becomes_a_tune_error(
    tmp_path: Path,
) -> None:
    """
    Turn an operating system error on `runs.csv` into a `TuneError`.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a folder where the file should be gives a
        `TuneError` that carries the system error's text.
    :rtype: None
    """
    experiment = make_experiment()
    folder = plan_of(tmp_path, experiment).results_dir
    (folder / "runs.csv").mkdir(parents=True)

    with pytest.raises(TuneError) as caught:
        plan_of(tmp_path, experiment)

    assert isinstance(caught.value.__cause__, OSError)
    assert str(caught.value) == str(caught.value.__cause__)
    assert "runs.csv" in str(caught.value)


def test_the_store_error_text_is_kept(tmp_path: Path) -> None:
    """
    Keep the store's own text in the `TuneError`.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the message equals the store error's.
    :rtype: None
    """
    experiment = make_experiment()
    folder = plan_of(tmp_path, experiment).results_dir
    other = replace(experiment, file_hash="b" * 64)
    append_run(folder / "runs.csv", other, make_record(1))

    with pytest.raises(TuneError) as caught:
        plan_of(tmp_path, experiment)

    assert str(caught.value) == str(caught.value.__cause__)
    assert str(caught.value) != "None"
