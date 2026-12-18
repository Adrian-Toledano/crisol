"""The outcome of a captured command, shared by the infrastructure adapters.

The file is ordered constants, then classes.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ExecResult:
    """
    The outcome of one command.

    :ivar int returncode: The exit code.
    :ivar str stdout: Standard output, as text.
    :ivar str stderr: Standard error, as text.
    """

    returncode: int
    stdout: str
    stderr: str = ""

    @property
    def output(self) -> str:
        """
        Standard output then standard error, for messages only.

        :returns: Both streams joined.
        :rtype: str
        """
        return self.stdout + self.stderr
