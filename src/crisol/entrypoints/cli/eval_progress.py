"""Progress lines and notes printed while `crisol bench eval` runs.

One line per finished item (with its verdict, truncation and, for `auto`,
the model that served it) and the reminder that BFCL needs `--jinja`.

The file holds only functions: the printers and the line builder.
"""

from collections.abc import Sequence

from rich.console import Console

from crisol.application.evals.runner import TRUNCATED_PREFIX, ItemProgress
from crisol.entrypoints.cli.common import SuiteChoice, say


def print_progress(console: Console, progress: ItemProgress) -> None:
    """
    Print the line of one finished item as the entry runs.

    :param Console console: Where output goes.
    :param ItemProgress progress: The finished item.
    :returns: Nothing. Prints one line, and a second one when the item
        decided the suite against the reference.
    :rtype: None
    """
    lines = [progress_line(progress)]
    if progress.decision:
        lines.append(f"  {progress.suite}: {progress.decision}")
    for line in lines:
        say(console, line)


def progress_line(progress: ItemProgress) -> str:
    """
    Describe a finished item on one line.

    :param ItemProgress progress: The finished item.
    :returns: Text such as "  ifeval 12/97 ifeval-136 passed", with
        " (truncated)" added when the reply was cut at the token limit and
        " -> <model>" when an `auto` run chose the model.
    :rtype: str
    """
    result = progress.result
    verdict = "passed" if result.passed else "failed"
    cut = " (truncated)" if result.detail.startswith(TRUNCATED_PREFIX) else ""
    served = f" -> {progress.served_by}" if progress.served_by else ""
    return (
        f"  {progress.suite} {progress.position}/{progress.total} "
        f"{result.item_id} {verdict}{cut}{served}"
    )


def note_jinja(console: Console, suites: Sequence[SuiteChoice]) -> None:
    """
    Remind that the BFCL suite needs the server started with `--jinja`.

    :param Console console: Where output goes.
    :param Sequence[SuiteChoice] suites: The suites of the run.
    :returns: Nothing. Prints one line when BFCL is among them.
    :rtype: None
    """
    if SuiteChoice.BFCL in suites:
        console.print(
            "note: bfcl needs llama-server started with --jinja, or no "
            "tool call comes back.",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )
