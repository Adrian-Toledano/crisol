"""What the tune tools need from outside (Phase 7).

`bootstrap.py` builds the adapters and hands them over as `TuneParts`; the
tool modules receive it. It is its own module so the tool modules can share
it without importing each other.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from crisol.application.model_edit import EditTools, ModelEditError
from crisol.application.tuning.plan_service import (
    RUNS_NAME,
    ExperimentSource,
    results_dir,
)
from crisol.application.tuning.run_one import RunDeps
from crisol.application.tuning.scratch_preset import clean_scratch
from crisol.config.settings import ConfigError
from crisol.domain.evals import EvalItem
from crisol.domain.tuning import Experiment


@dataclass(frozen=True, slots=True)
class TuneParts:
    """
    What the tune tools need from outside.

    :ivar ExperimentSource source: The experiment loader and the results
        root.
    :ivar Callable[[Experiment, Path], RunDeps] make_deps: Builds what a
        run needs for an experiment; the path is its `runs.csv`.
    :ivar EditTools named_edit: Reads `models.yaml` and writes the named
        preset of `tune apply` (it does not touch the llama-swap config).
    :ivar Callable[[str, int], tuple[EvalItem, ...]] guard_items: The
        first N items of an eval suite, for the quality guard.
    :ivar Callable[[], datetime] now: Wall time, for `applied.csv`.
    """

    source: ExperimentSource
    make_deps: Callable[[Experiment, Path], RunDeps]
    named_edit: EditTools
    guard_items: Callable[[str, int], tuple[EvalItem, ...]]
    now: Callable[[], datetime]


def deps_for(parts: TuneParts, experiment: Experiment) -> RunDeps:
    """
    Build the run dependencies of an experiment.

    :param TuneParts parts: The parts.
    :param Experiment experiment: The experiment.
    :returns: The dependencies, with `runs.csv` in its results folder.
    :rtype: RunDeps
    :raises TuneError: If a dependency cannot be built (a case or model
        that does not exist).
    """
    runs_path = results_dir(parts.source, experiment) / RUNS_NAME
    return parts.make_deps(experiment, runs_path)


def remove_scratch(deps: RunDeps) -> None:
    """
    Remove the scratch preset after a run, never masking the real result.

    A preset that cannot be removed stays, and `tune plan` reports it.

    :param RunDeps deps: Holds the edit tools and the model.
    :returns: Nothing.
    :rtype: None
    """
    try:
        clean_scratch(deps.edit, deps.experiment.model)
    except (ModelEditError, ConfigError, OSError):
        return
