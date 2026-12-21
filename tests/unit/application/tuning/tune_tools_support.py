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
from crisol.domain.tuning import Experiment, Guard, Measurement
from tests.unit.application.tuning.loader_support import fixed_loader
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


def make_parts_over_rig(
    tmp_path: Path,
    measurement: Measurement = MEASUREMENT,
    guard: Guard | None = None,
) -> tuple[TuneParts, Rig, Path]:
    """
    Build the tune parts over a run rig.

    :param Path tmp_path: The results root.
    :param Measurement measurement: How the runs are measured; the
        default accepts the rig's sensor readings.
    :param Guard | None guard: The quality guard to give the experiment.
    :returns: The parts, the rig and the experiment file path (not read:
        the loader returns the rig's experiment). The parts read
        `rig.deps` when a run starts, so a test may replace it first.
    :rtype: tuple[TuneParts, Rig, Path]
    """
    results = tmp_path / "tune"
    rig = make_rig(results / "run", measurement=measurement)
    if guard is not None:
        wanted = replace(rig.deps.experiment, guard=guard)
        rig.deps = replace(rig.deps, experiment=wanted)
    experiment = rig.deps.experiment

    def make_deps(wanted: Experiment, runs_path: Path) -> RunDeps:
        del wanted
        return replace(rig.deps, runs_path=runs_path)

    parts = TuneParts(
        source=ExperimentSource(fixed_loader(experiment), results),
        make_deps=make_deps,
        named_edit=rig.deps.edit.edit,
        guard_items=guard_items,
        now=lambda: datetime(2026, 12, 20, tzinfo=UTC),
    )
    return parts, rig, tmp_path / "experiment.yaml"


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
    parts, rig, path = make_parts_over_rig(tmp_path, measurement)
    return build_tools(parts), rig, path
