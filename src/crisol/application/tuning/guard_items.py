"""The eval items of the quality guard (Phase 7).

The guard runs the first N items of one `bench eval` suite. The item files
sit in one folder per suite beside the bench prompts file.

The file is ordered functions only.
"""

from pathlib import Path

from crisol.application.evals.suites import SUITE_SOURCES
from crisol.application.tuning.tools import TuneError
from crisol.domain.evals import EvalItem, EvalSuite


def load_guard_items(
    root: Path, suite: str, count: int
) -> tuple[EvalItem, ...]:
    """
    Read the first items of a suite.

    :param Path root: The folder that holds one folder per suite.
    :param str suite: The suite name.
    :param int count: How many items, from the start of the file.
    :returns: The items, in file order.
    :rtype: tuple[EvalItem, ...]
    :raises TuneError: If the suite is unknown or its file cannot be read.
    """
    if suite not in SUITE_SOURCES:
        known = ", ".join(SUITE_SOURCES)
        raise TuneError(f"unknown eval suite '{suite}': use one of {known}")
    source = SUITE_SOURCES[EvalSuite(suite)]
    path = root / source.folder / source.filename
    try:
        return source.load(path)[:count]
    except (OSError, ValueError, KeyError) as error:
        raise TuneError(f"cannot read {path}: {error}") from error
