"""Experiment loader stubs shared by the tune service tests.

The file is ordered types, then functions.
"""

from collections.abc import Callable
from pathlib import Path

from crisol.domain.tuning import Experiment

type Loader = Callable[[Path], Experiment]


def fixed_loader(experiment: Experiment) -> Loader:
    """
    Build a loader that ignores the path and returns one experiment.

    :param Experiment experiment: What the loader returns.
    :returns: The loader.
    :rtype: Loader
    """

    def load(path: Path) -> Experiment:
        del path
        return experiment

    return load


def recording_loader(experiment: Experiment, seen: list[Path]) -> Loader:
    """
    Build a loader that records each path and returns one experiment.

    :param Experiment experiment: What the loader returns.
    :param list[Path] seen: Receives every path the loader is given.
    :returns: The loader.
    :rtype: Loader
    """

    def load(path: Path) -> Experiment:
        seen.append(path)
        return experiment

    return load
