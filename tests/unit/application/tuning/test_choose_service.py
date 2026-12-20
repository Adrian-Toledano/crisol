"""Tests for the choose service: runs to the best point and the Pareto.

The file is ordered constants, helpers, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.tuning import choose_service
from crisol.application.tuning.choose_service import (
    baseline_means,
    choose_experiment,
    chosen_setting,
    needed_analyses,
    pareto_goals,
    valid_corners,
)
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
    Candidate,
    Choice,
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


def base_record(
    order: int, coded: tuple[float, ...], speed: float, status: RunStatus
) -> RunRecord:
    """
    Build a baseline record at a chosen point and speed.

    :param int order: The run order.
    :param tuple[float, ...] coded: The coded point.
    :param float speed: The `gen_tps` value.
    :param RunStatus status: How the run ended.
    :returns: The record; a failed one has no responses.
    :rtype: RunRecord
    """
    planned = PlannedRun(order, 1, 0, RunKind.BASELINE, 1, coded)
    failed = status is RunStatus.FAILED
    return RunRecord(
        planned=planned,
        status=status,
        setting=RunSetting(flags=()),
        responses=() if failed else (("gen_tps", speed),),
        start=CLEAN_START,
        server_build="b1",
        started_at=NOW,
        duration_s=1.0,
        error="boom" if failed else "",
    )


def mixed_baselines(first_order: int) -> list[RunRecord]:
    """
    Build a failed, a dirty and two usable baselines at different points.

    :param int first_order: The order of the first record.
    :returns: The records in file order; the usable ones are 40 at
        (0, 1) and 44 at (1, 0).
    :rtype: list[RunRecord]
    """
    return [
        base_record(first_order, (1.0, 1.0), 0.0, RunStatus.FAILED),
        base_record(first_order + 1, (-1.0, -1.0), 1000.0, RunStatus.DIRTY),
        base_record(first_order + 2, (0.0, 1.0), 40.0, RunStatus.OK),
        base_record(first_order + 3, (1.0, 0.0), 44.0, RunStatus.OK),
    ]


def test_choose_best_gets_the_baseline_curvature_and_residuals(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Hand the true baseline and the model checks to the rule.

    :param Path tmp_path: A temporary folder.
    :param pytest.MonkeyPatch monkeypatch: Replaces the rule by a recorder.
    :returns: None. A pass means the rule gets the first usable baseline
        point, the mean of the usable baselines only, and one curvature
        test and one residuals entry per analysed response.
    :rtype: None
    """
    seen: dict[str, object] = {}

    def record_call(**kwargs: object) -> Choice:
        """
        Keep the arguments and conclude nothing.

        :param object kwargs: The arguments of `choose_best`.
        :returns: A no-gain choice.
        :rtype: Choice
        """
        seen.update(kwargs)
        return Choice(ChoiceOutcome.NO_GAIN, None, None, None, ())

    monkeypatch.setattr(choose_service, "choose_best", record_call)
    experiment = make_experiment(objective=LIMITED)
    source = ExperimentSource(lambda _: experiment, tmp_path)
    path = results_dir(source, experiment) / "runs.csv"
    plan = build_design(experiment)
    for planned in plan.runs:
        append_run(path, experiment, record_of(planned))
    for record in mixed_baselines(len(plan.runs) + 1):
        append_run(path, experiment, record)

    report = choose_experiment(source, FILE)

    assert seen["baseline_coded"] == (0.0, 1.0)
    assert seen["baseline_value"] == 42.0
    assert seen["factor_names"] == plan.factor_names
    assert seen["objective"] == LIMITED
    curvature = seen["curvature"]
    residuals = seen["residuals"]
    assert isinstance(curvature, tuple)
    assert isinstance(residuals, tuple)
    assert [c.response for c in curvature] == ["gen_tps", "vram_used_mb"]
    assert [r.response for r in residuals] == ["gen_tps", "vram_used_mb"]
    assert report.experiment == "ctx-kv"


def test_baseline_means_skip_failed_and_dirty_runs() -> None:
    """
    Average only the usable baseline runs.

    :returns: None. A pass means the mean is 42 and a response only the
        failed and dirty runs measured is left out.
    :rtype: None
    """
    experiment = make_experiment()

    means = baseline_means(experiment, mixed_baselines(1))

    assert means == (("gen_tps", 42.0),)


def test_no_usable_baseline_names_the_objective_response() -> None:
    """
    Say which response the baseline lacks and what to do.

    :returns: None. A pass means the exact message.
    :rtype: None
    """
    dead = [
        base_record(1, (0.0, 0.0), 0.0, RunStatus.FAILED),
        base_record(2, (0.0, 0.0), 9.0, RunStatus.DIRTY),
    ]

    with pytest.raises(TuneError) as caught:
        baseline_means(make_experiment(), dead)

    assert str(caught.value) == (
        "no baseline runs measured gen_tps: record the baseline first"
    )


def test_the_loader_receives_the_given_path(tmp_path: Path) -> None:
    """
    Pass the experiment file path on to the loader.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the loader saw the path given, and the
        refusal for an empty folder has its exact message.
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

    with pytest.raises(TuneError) as caught:
        choose_experiment(ExperimentSource(load, tmp_path), FILE)

    assert seen == [FILE]
    assert str(caught.value) == (
        "no usable runs yet: run `crisol tune run` first"
    )


def test_a_needed_response_without_data_has_its_exact_message() -> None:
    """
    Name the response that no usable run measured.

    :returns: None. A pass means the objective response is named when
        there are no records, and a limited response when only it is
        missing.
    :rtype: None
    """
    experiment = make_experiment(objective=LIMITED)
    plan = build_design(experiment)

    with pytest.raises(TuneError) as caught:
        needed_analyses(experiment, plan, [])

    assert str(caught.value) == "no run measured gen_tps: it cannot be modeled"


def test_only_valid_corners_are_offered_in_design_order() -> None:
    """
    Keep corner runs only, without centers or corners that cannot run.

    :returns: None. A pass means three distinct corners in design order,
        with neither the center nor the invalid (+1, +1) corner.
    :rtype: None
    """
    experiment = make_experiment(factors=(VCACHE, FLASH))
    plan = build_design(experiment)

    corners = valid_corners(experiment, plan)

    ordered = sorted(plan.runs, key=lambda run: run.order)
    expected = tuple(
        dict.fromkeys(
            run.coded
            for run in ordered
            if run.kind is RunKind.CORNER and run.coded != (1.0, 1.0)
        )
    )
    assert corners == expected
    assert len(corners) == 3
    assert (1.0, 1.0) not in corners


def test_the_corners_keep_the_order_of_the_design() -> None:
    """
    List each distinct corner at its first run, centers left out.

    :returns: None. A pass means the four corners of a seed-1 design in
        the order they first run, and no center point.
    :rtype: None
    """
    experiment = make_experiment(seed=1)

    corners = valid_corners(experiment, build_design(experiment))

    assert corners == (
        (1.0, -1.0),
        (-1.0, -1.0),
        (-1.0, 1.0),
        (1.0, 1.0),
    )


def test_pareto_directions_follow_the_limits() -> None:
    """
    Read the direction of each Pareto response from its limit.

    :returns: None. A pass means the objective keeps its goal, a `<=`
        limit minimizes, a `>=` limit maximizes and a limit on the
        objective itself does not change the objective's goal.
    :rtype: None
    """
    objective = Objective(
        "gen_tps",
        Goal.MAXIMIZE,
        (
            Limit("vram_used_mb", Comparator.LE, 5000),
            Limit("ttft_s", Comparator.GE, 0.1),
            Limit("gen_tps", Comparator.LE, 100),
        ),
    )

    goals = pareto_goals(
        make_experiment(
            objective=objective,
            responses=("gen_tps", "vram_used_mb", "ttft_s"),
        )
    )

    assert goals == (
        ("gen_tps", Goal.MAXIMIZE),
        ("vram_used_mb", Goal.MINIMIZE),
        ("ttft_s", Goal.MAXIMIZE),
    )


def test_a_minimizing_objective_keeps_its_goal_under_a_ge_limit() -> None:
    """
    Keep the objective's own goal when a limit names the same response.

    :returns: None. A pass means a minimized response with a `>=` limit
        on itself is still minimized.
    :rtype: None
    """
    objective = Objective(
        "ttft_s", Goal.MINIMIZE, (Limit("ttft_s", Comparator.GE, 0.1),)
    )

    goals = pareto_goals(
        make_experiment(
            objective=objective,
            responses=("gen_tps", "vram_used_mb", "ttft_s"),
        )
    )

    assert goals == (("ttft_s", Goal.MINIMIZE),)


def test_no_setting_unless_the_outcome_is_best() -> None:
    """
    Decode nothing for a choice that is not a best point.

    :returns: None. A pass means a candidate beside a NO_GAIN outcome
        gives no setting, while a BEST outcome gives one.
    :rtype: None
    """
    experiment = make_experiment()
    candidate = Candidate((-1.0, 1.0), (), False, 1)

    no_gain = Choice(ChoiceOutcome.NO_GAIN, candidate, 1.0, 2.0, ())
    best = Choice(ChoiceOutcome.BEST, candidate, 3.0, 1.0, ())

    assert chosen_setting(experiment, no_gain) is None
    assert chosen_setting(experiment, best) is not None
