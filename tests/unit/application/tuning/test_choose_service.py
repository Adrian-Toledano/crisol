"""Tests for the choose service: runs to the best point and the Pareto.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning.choose_service import choose_experiment
from crisol.application.tuning.design import build_design
from crisol.application.tuning.plan_service import (
    ExperimentSource,
    results_dir,
)
from crisol.application.tuning.store import append_run
from crisol.application.tuning.tools import ChooseReport, TuneError
from crisol.domain.tuning import (
    Comparator,
    Experiment,
    Factor,
    FactorKind,
    Goal,
    Level,
    Limit,
    Objective,
    RunSetting,
)
from crisol.domain.tuning_runs import (
    ChoiceOutcome,
    PlannedRun,
    RunKind,
    RunRecord,
    RunStatus,
)
from tests.unit.application.tuning.store_support import (
    CLEAN_START,
    NOW,
    make_experiment,
)

FILE = Path("exp.yaml")
VRAM_LIMIT = Limit("vram_used_mb", Comparator.LE, 4050)
LIMITED = Objective("gen_tps", Goal.MAXIMIZE, (VRAM_LIMIT,))
BASELINE_SPEED = 45.0
VCACHE = Factor(
    name="vcache",
    kind=FactorKind.CATEGORICAL,
    levels=(
        Level("f16", ("--cache-type-v f16",)),
        Level("q8", ("--cache-type-v q8_0",)),
    ),
)
FLASH = Factor(
    name="flash",
    kind=FactorKind.CATEGORICAL,
    levels=(
        Level("on", ("--flash-attn on",)),
        Level("off", ("--flash-attn off",)),
    ),
)


def record_of(planned: PlannedRun) -> RunRecord:
    """
    Build a record whose speed depends on the coded point.

    :param PlannedRun planned: The planned run.
    :returns: A usable record; the baseline is slower than the corners.
    :rtype: RunRecord
    """
    first, second = planned.coded
    if planned.kind is RunKind.BASELINE:
        speed = BASELINE_SPEED
    else:
        speed = 50 + 5 * first + 2 * second + 0.01 * planned.order
    pairs = (("gen_tps", speed), ("vram_used_mb", 4000 + 100 * first))
    return RunRecord(
        planned=planned,
        status=RunStatus.OK,
        setting=RunSetting(flags=()),
        responses=pairs,
        start=CLEAN_START,
        server_build="b1",
        started_at=NOW,
        duration_s=1.0,
    )


def baseline_runs(count: int, first_order: int) -> list[PlannedRun]:
    """
    Plan baseline runs at the all-zero point.

    :param int count: How many runs.
    :param int first_order: The order of the first one.
    :returns: The planned runs.
    :rtype: list[PlannedRun]
    """
    return [
        PlannedRun(first_order + i, 1, 0, RunKind.BASELINE, 1, (0.0, 0.0))
        for i in range(count)
    ]


def choose_of(
    root: Path, experiment: Experiment, baselines: int = 2
) -> ChooseReport:
    """
    Record the whole design and some baseline runs, then run the service.

    :param Path root: The results root.
    :param Experiment experiment: The experiment.
    :param int baselines: How many baseline runs to record.
    :returns: The report.
    :rtype: ChooseReport
    """
    source = ExperimentSource(lambda _: experiment, root)
    path = results_dir(source, experiment) / "runs.csv"
    plan = build_design(experiment)
    extra = baseline_runs(baselines, len(plan.runs) + 1)
    for planned in (*plan.runs, *extra):
        append_run(path, experiment, record_of(planned))
    return choose_experiment(source, FILE)


def test_best_point_is_decoded_to_settings(tmp_path: Path) -> None:
    """
    The best corner within the limits is returned with its settings.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the first factor sits at its low level
        (the limit forbids the high one), the second at its high level,
        and the setting carries the low context length.
    :rtype: None
    """
    experiment = make_experiment(objective=LIMITED)

    report = choose_of(tmp_path, experiment)

    assert report.choice.outcome is ChoiceOutcome.BEST
    assert report.choice.candidate is not None
    assert report.choice.candidate.coded == (-1.0, 1.0)
    assert report.setting is not None
    assert report.setting.context_length == 2048
    assert "--cache-type-k q8_0" in report.setting.flags


def test_baseline_is_the_mean_of_the_baseline_runs(tmp_path: Path) -> None:
    """
    The report lists the baseline mean of every measured response.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means gen_tps equals the baseline speed.
    :rtype: None
    """
    report = choose_of(tmp_path, make_experiment(objective=LIMITED))

    assert dict(report.baseline)["gen_tps"] == BASELINE_SPEED
    assert "vram_used_mb" in dict(report.baseline)


def test_measured_best_and_pareto_come_from_measured_points(
    tmp_path: Path,
) -> None:
    """
    The measured best respects the limit and the Pareto lists points.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the best measured point is the center of
        the first factor with the second high (fast, and the memory is
        under the limit there) and the front is not empty.
    :rtype: None
    """
    report = choose_of(tmp_path, make_experiment(objective=LIMITED))

    assert report.best_measured is not None
    assert report.best_measured.coded == (0.0, 1.0)
    assert report.pareto


def test_no_feasible_corner_has_no_setting(tmp_path: Path) -> None:
    """
    When no corner meets the limit the outcome says so and nothing is
    decoded.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means NONE_FEASIBLE and no setting.
    :rtype: None
    """
    tight = Objective(
        "gen_tps", Goal.MAXIMIZE, (Limit("vram_used_mb", Comparator.LE, 100),)
    )

    report = choose_of(tmp_path, make_experiment(objective=tight))

    assert report.choice.outcome is ChoiceOutcome.NONE_FEASIBLE
    assert report.setting is None
    assert report.best_measured is None


def test_invalid_corners_are_never_chosen(tmp_path: Path) -> None:
    """
    A corner that cannot run (quantized V cache with flash off) is not
    offered even when the model says it is the fastest.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the best is not the (+1, +1) corner.
    :rtype: None
    """
    experiment = make_experiment(
        factors=(VCACHE, FLASH),
        responses=("gen_tps", "vram_used_mb"),
    )

    report = choose_of(tmp_path, experiment)

    assert report.choice.candidate is not None
    assert report.choice.candidate.coded != (1.0, 1.0)


def test_no_baseline_runs_is_a_tune_error(tmp_path: Path) -> None:
    """
    Without baseline runs the gain cannot be judged.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a `TuneError` that names the baseline.
    :rtype: None
    """
    with pytest.raises(TuneError, match="baseline"):
        choose_of(tmp_path, make_experiment(objective=LIMITED), baselines=0)


def test_no_runs_is_a_tune_error(tmp_path: Path) -> None:
    """
    An empty results folder tells the user to run first.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a `TuneError` that mentions `tune run`.
    :rtype: None
    """
    source = ExperimentSource(lambda _: make_experiment(), tmp_path)

    with pytest.raises(TuneError, match="tune run"):
        choose_experiment(source, FILE)


def test_unmeasured_limit_response_is_a_tune_error(tmp_path: Path) -> None:
    """
    A limit on a response that no run measured cannot be modeled.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means a `TuneError` that names the response.
    :rtype: None
    """
    limit = Limit("ttft_s", Comparator.LE, 1.0)
    experiment = replace(
        make_experiment(),
        responses=("gen_tps", "vram_used_mb", "ttft_s"),
        objective=Objective("gen_tps", Goal.MAXIMIZE, (limit,)),
    )

    with pytest.raises(TuneError, match="ttft_s"):
        choose_of(tmp_path, experiment)
