"""Adapt one injected execute function to the perf command runner port.

`bootstrap.py` passes the real subprocess function; a test passes a
script. This keeps `subprocess` out of the application layer.

The file is ordered constants, classes only.
"""

from collections.abc import Callable, Sequence

from crisol.application.perf.cli_probes import CommandResult

Execute = Callable[[Sequence[str]], tuple[int, str, str]]


class ExecCommands:
    """
    A `CommandRunner` over an execute function.

    The function returns the exit code, the standard output and the
    standard error of a command it ran to its end.
    """

    def __init__(self, execute: Execute) -> None:
        """
        Build the runner.

        :param Execute execute: Runs a command line.
        :returns: Nothing.
        :rtype: None
        """
        self._execute = execute

    def run(self, args: Sequence[str]) -> CommandResult:
        """
        Run the command.

        :param Sequence[str] args: The full command line.
        :returns: The exit code, the standard error and the standard output.
        :rtype: CommandResult
        """
        code, output, error = self._execute(args)
        return CommandResult(code, error, output)
