"""A fake `docker` runner shared by the model command tests.

The file is ordered classes, then functions.
"""

from collections.abc import Sequence

from crisol.infrastructure.exec_result import ExecResult


class Docker:
    """
    A fake `docker` runner.

    :ivar str mode: "absent" (no docker), "stopped" (no container),
        "valid" or "invalid".
    :ivar list[str] stdin: The texts sent to `-validate`.
    """

    def __init__(self, mode: str) -> None:
        """
        Create the runner.

        :param str mode: How docker behaves.
        :returns: Nothing.
        :rtype: None
        """
        self.mode = mode
        self.stdin: list[str] = []

    def __call__(self, argv: Sequence[str], stdin: str) -> ExecResult:
        """
        Answer the probe and the validate command.

        :param Sequence[str] argv: The command.
        :param str stdin: The text on standard input.
        :returns: The result.
        :rtype: ExecResult
        :raises FileNotFoundError: In mode "absent".
        """
        if self.mode == "absent":
            raise FileNotFoundError("docker")
        if "-validate" not in argv:
            return ExecResult(0, "" if self.mode == "stopped" else "abc\n")
        self.stdin.append(stdin)
        if self.mode == "invalid":
            return ExecResult(1, "", "bad config line 3")
        return ExecResult(0, "ok\n")


def forbid_docker(argv: Sequence[str], _stdin: str) -> ExecResult:
    """
    Fail the test if a command reaches docker.

    :param Sequence[str] argv: The command.
    :param str _stdin: The text on standard input.
    :returns: Never.
    :rtype: ExecResult
    :raises AssertionError: Always.
    """
    raise AssertionError(f"docker must not be called: {list(argv)}")
