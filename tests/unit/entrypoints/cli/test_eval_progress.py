"""Tests for the progress lines and notes of `crisol bench eval`.

The file is ordered functions, then tests.
"""

from datetime import UTC, datetime
from io import StringIO

from rich.console import Console

from crisol.application.evals.runner import ItemProgress
from crisol.domain.evals import EvalResult
from crisol.entrypoints.cli.common import SuiteChoice
from crisol.entrypoints.cli.eval_progress import note_jinja, print_progress


def make_console(width: int) -> tuple[Console, StringIO]:
    """
    Build a console of a fixed width that writes into a buffer.

    :param int width: Columns of the console.
    :returns: The console and the buffer it writes to.
    :rtype: tuple[Console, StringIO]
    """
    buffer = StringIO()
    console = Console(file=buffer, width=width, force_terminal=False)
    return console, buffer


def make_progress(decision: str) -> ItemProgress:
    """
    Build the report of one finished gsm8k item.

    :param str decision: What the item decided, or empty.
    :returns: The report.
    :rtype: ItemProgress
    """
    result = EvalResult(
        "gsm8k-7",
        "gsm8k",
        True,
        "",
        "m",
        datetime(2026, 12, 19, tzinfo=UTC),
    )
    return ItemProgress("gsm8k", 1, 2, result, decision=decision)


def test_a_decision_is_printed_on_a_second_line() -> None:
    """
    An item that decided its suite prints `  <suite>: <decision>`.

    :returns: Nothing. Passes when the output has exactly two lines and
        the second is the suite, a colon, a space and the decision.
    :rtype: None
    """
    console, buffer = make_console(200)
    print_progress(console, make_progress("a is ahead"))
    lines = buffer.getvalue().splitlines()
    assert len(lines) == 2
    assert lines[1] == "  gsm8k: a is ahead"


def test_the_jinja_note_stays_on_one_line_on_a_narrow_console() -> None:
    """
    The BFCL note is not wrapped, whatever the console width.

    :returns: Nothing. Passes when a console 40 columns wide prints the
        note as a single line.
    :rtype: None
    """
    console, buffer = make_console(40)
    note_jinja(console, [SuiteChoice.BFCL])
    lines = buffer.getvalue().splitlines()
    assert len(lines) == 1
    assert len(lines[0]) > 40


def test_the_jinja_note_names_the_flag_to_start_the_server_with() -> None:
    """
    The BFCL note tells the user which flag the server needs.

    :returns: Nothing. Passes when the output names `--jinja`.
    :rtype: None
    """
    console, buffer = make_console(200)
    note_jinja(console, [SuiteChoice.BFCL])
    assert "--jinja" in buffer.getvalue()


def test_the_jinja_note_is_silent_without_the_bfcl_suite() -> None:
    """
    No note is printed when BFCL is not among the suites.

    :returns: Nothing. Passes when the output is empty.
    :rtype: None
    """
    console, buffer = make_console(200)
    note_jinja(console, [SuiteChoice.IFEVAL, SuiteChoice.GSM8K])
    assert buffer.getvalue() == ""
