"""Where the items of each eval suite are and how to read them.

`bench eval` and the tuning quality guard read the same files, so the table
is kept here once.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from crisol.application.evals.bfcl import load_bfcl_items
from crisol.application.evals.gsm8k import load_gsm8k_items
from crisol.application.evals.ifeval import load_ifeval_items
from crisol.domain.evals import EvalItem, EvalSuite


@dataclass(frozen=True, slots=True)
class SuiteSource:
    """
    Where the items of a suite are and how to read them.

    :ivar str folder: The folder under the one of the bench prompts file.
    :ivar str filename: The items file in that folder.
    :ivar Callable[[Path], tuple[EvalItem, ...]] load: Reads the file.
    """

    folder: str
    filename: str
    load: Callable[[Path], tuple[EvalItem, ...]]


SUITE_SOURCES = {
    EvalSuite.IFEVAL: SuiteSource(
        "ifeval", "prompts.jsonl", load_ifeval_items
    ),
    EvalSuite.GSM8K: SuiteSource("gsm8k", "problems.jsonl", load_gsm8k_items),
    EvalSuite.BFCL: SuiteSource("bfcl", "items.jsonl", load_bfcl_items),
}

# Items of the fixed sample a quick run takes from each suite (ADR-0040).
QUICK_SIZES = {
    EvalSuite.IFEVAL: 30,
    EvalSuite.GSM8K: 30,
    EvalSuite.BFCL: 20,
}
# Answer budget of a quick run: a reply that needs more is cut and scores
# as a failure, with `truncated` marked in its detail.
QUICK_MAX_TOKENS = 512
