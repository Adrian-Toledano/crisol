"""Helpers that wire the tune tools to the run rig of the runner tests.

The file is ordered constants, then functions.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from crisol.application.tuning.plan_service import ExperimentSource
from crisol.application.tuning.run_one import RunDeps
from crisol.application.tuning.tools import TuneTools
from crisol.application.tuning.tune_parts import TuneParts
from crisol.application.tuning.tune_tools import build_tools
from crisol.domain.evals import EvalItem
from crisol.domain.tuning import Experiment, Measurement
from tests.unit.application.tuning.runner_support import Rig, make_rig

MEASUREMENT = Measurement(
    case="long",
    abort_if_foreign_gpu_mb_over=5000,
    cooldown_gpu_temp_c=70.0,
)
GUARD_ITEMS = (
    EvalItem("g1", "gsm8k", "2 plus 2?", final_number=4),
    EvalItem("g2", "gsm8k", "3 plus 3?", final_number=6),
)


def guard_items(suite: str, count: int) -> tuple[EvalItem, ...]:
    """
    Give a few fixed eval items.

    :param str suite: Ignored.
    :param int count: How many at most.
    :returns: The items.
    :rtype: tuple[EvalItem, ...]
    """
    del suite
    return GUARD_ITEMS[:count]


def make_tools_over_rig(
    tmp_path: Path, measurement: Measurement = MEASUREMENT
) -> tuple[TuneTools, Rig, Path]:
    """
    Build the tune tools over a run rig.

    :param Path tmp_path: The results root.
    :param Measurement measurement: How the runs are measured; the
        default accepts the rig's sensor readings.
    :returns: The tools, the rig and the experiment file path (not read:
        the loader returns the rig's experiment).
    :rtype: tuple[TuneTools, Rig, Path]
    """
    results = tmp_path / "tune"
    rig = make_rig(results / "run", measurement=measurement)
    experiment = rig.deps.experiment

    def load(path: Path) -> Experiment:
        del path
        return experiment

    def make_deps(wanted: Experiment, runs_path: Path) -> RunDeps:
        del wanted
        return replace(rig.deps, runs_path=runs_path)

    parts = TuneParts(
        source=ExperimentSource(load, results),
        make_deps=make_deps,
        named_edit=rig.deps.edit.edit,
        guard_items=guard_items,
        now=lambda: datetime(2026, 12, 20, tzinfo=UTC),
    )
    return build_tools(parts), rig, tmp_path / "experiment.yaml"
