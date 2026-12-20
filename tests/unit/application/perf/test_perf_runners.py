"""Tests for the command runner over an execute function.

The file is ordered functions, then tests.
"""

from collections.abc import Sequence

from crisol.application.perf.cli_probes import CommandResult
from crisol.application.perf.perf_runners import ExecCommands


def test_the_runner_gives_the_exit_code_and_the_standard_error() -> None:
    """
    :returns: None. A pass means the execute function got the command
        line as given, and only the code and stderr came back.
    :rtype: None
    """
    seen: list[Sequence[str]] = []

    def execute(args: Sequence[str]) -> tuple[int, str, str]:
        seen.append(args)
        return (3, "out", "err")

    result = ExecCommands(execute).run(["crisol", "--help"])
    assert result == CommandResult(3, "err", "out")
    assert seen == [["crisol", "--help"]]
