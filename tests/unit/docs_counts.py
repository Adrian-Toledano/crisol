"""The counts the docs state and the counts in the code.

Standard library only. The file is ordered constants, then functions.
"""

import ast
import re
from pathlib import Path

from tests.unit.docs_support import ROOT

DOCTOR_FILE = ROOT / "src/crisol/entrypoints/cli/doctor.py"
RUNTIME_DOC = ROOT / "docs/runtime.md"
SUITE_FILES = {
    "IFEval": ROOT / "config/bench/ifeval/prompts.jsonl",
    "GSM8K": ROOT / "config/bench/gsm8k/problems.jsonl",
    "BFCL": ROOT / "config/bench/bfcl/items.jsonl",
}
NUMBER_WORDS = {
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
}
WORD_COUNT = re.compile(r"The (\w+) checks that run without `--deep`")
DIGIT_COUNT = re.compile(r"it has (\d+) without `--deep`")
BUNDLED = re.compile(r"(\d+) bundled questions")
TABLE_HEADER = re.compile(r"\| Length threshold \|(.*)\|")
SUITE_CELL = re.compile(r"(\w+) \((\d+)\)")


def doctor_checks_in_code() -> int:
    """
    Count the checks `crisol doctor` runs without `--deep`.

    The count is the number of items in the list literals that
    `build_server_checks` and `build_editor_checks` build (the opt-in CPU
    check is not counted).

    :returns: The number of checks.
    :rtype: int
    """
    tree = ast.parse(DOCTOR_FILE.read_text(encoding="utf-8"))
    names = ("build_server_checks", "build_editor_checks")
    total = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name in names:
            total += largest_list(node)
    return total


def largest_list(function: ast.FunctionDef) -> int:
    """
    Get the length of the longest list literal in a function.

    :param ast.FunctionDef function: The function to look in.
    :returns: The number of elements of the longest list.
    :rtype: int
    """
    sizes = [
        len(node.elts)
        for node in ast.walk(function)
        if isinstance(node, ast.List)
    ]
    return max(sizes)


def doctor_checks_in_docs() -> list[int]:
    """
    Read the number of doctor checks that `docs/runtime.md` states.

    :returns: The word count, the digit count and the table row count.
    :rtype: list[int]
    """
    text = RUNTIME_DOC.read_text(encoding="utf-8")
    word = NUMBER_WORDS[WORD_COUNT.search(text).group(1)]  # type: ignore[union-attr]
    digits = int(DIGIT_COUNT.search(text).group(1))  # type: ignore[union-attr]
    return [word, digits, doctor_table_rows(text)]


def doctor_table_rows(text: str) -> int:
    """
    Count the rows of the table that follows the sentence on the checks.

    :param str text: The text of `docs/runtime.md`.
    :returns: The rows after the header and its separator (the sentence is
        followed by a blank line, then the header).
    :rtype: int
    """
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if WORD_COUNT.search(line))
    rows = 0
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        rows += 1
    return rows - 2


def eval_items_in_code() -> dict[str, int]:
    """
    Count the bundled eval items of each suite.

    :returns: The number of non-empty lines of each suite file.
    :rtype: dict[str, int]
    """
    return {name: count_lines(path) for name, path in SUITE_FILES.items()}


def count_lines(path: Path) -> int:
    """
    Count the non-empty lines of a file.

    :param Path path: A JSON-lines file.
    :returns: The number of lines with text.
    :rtype: int
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    return len([line for line in lines if line.strip()])


def eval_items_in_docs() -> dict[str, int]:
    """
    Read the eval counts that `docs/runtime.md` states.

    The result has one entry per suite from the split table header and a
    `total` entry; every "N bundled questions" must agree with the total.

    :returns: The stated count of each suite, and `total`.
    :rtype: dict[str, int]
    """
    text = RUNTIME_DOC.read_text(encoding="utf-8")
    header = TABLE_HEADER.search(text).group(1)  # type: ignore[union-attr]
    stated = {name: int(n) for name, n in SUITE_CELL.findall(header)}
    totals = {int(n) for n in BUNDLED.findall(text)}
    assert len(totals) == 1, f"'bundled questions' states {totals}"
    stated["total"] = stated.pop("Total")
    stated["bundled"] = totals.pop()
    return stated
