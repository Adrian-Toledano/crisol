"""The eval items of the quality guard (Phase 7).

The guard runs the first N items of one `bench eval` suite. The item files
sit in one folder per suite beside the bench prompts file.

The file is ordered constants, then functions.
"""

from collections.abc import Callable
from pathlib import Path

from crisol.application.evals.bfcl import load_bfcl_items
from crisol.application.evals.gsm8k import load_gsm8k_items
from crisol.application.evals.ifeval import load_ifeval_items
from crisol.application.tuning.tools import TuneError
from crisol.domain.evals import EvalItem

type Loader = Callable[[Path], tuple[EvalItem, ...]]

SUITE_FILES: dict[str, tuple[str, str, Loader]] = {
    "ifeval": ("ifeval", "prompts.jsonl", load_ifeval_items),
    "gsm8k": ("gsm8k", "problems.jsonl", load_gsm8k_items),
    "bfcl": ("bfcl", "items.jsonl", load_bfcl_items),
}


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
    if suite not in SUITE_FILES:
        known = ", ".join(SUITE_FILES)
        raise TuneError(f"unknown eval suite '{suite}': use one of {known}")
    folder, filename, load = SUITE_FILES[suite]
    path = root / folder / filename
    try:
        return load(path)[:count]
    except (OSError, ValueError, KeyError) as error:
        raise TuneError(f"cannot read {path}: {error}") from error
