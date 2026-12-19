"""The real command runner and port probe for `crisol ui`.

The file is ordered constants, then functions.
"""

import socket
import subprocess
from collections.abc import Sequence

from crisol.infrastructure.exec_result import ExecResult

CAPTURE_TIMEOUT_SECONDS = 60


def run_command(argv: Sequence[str]) -> int:
    """
    Run a program with the terminal's input and output.

    :param Sequence[str] argv: The program and its arguments.
    :returns: The exit code.
    :rtype: int
    :raises FileNotFoundError: If the program is not installed.
    """
    return subprocess.run(list(argv), check=False).returncode


def run_captured(argv: Sequence[str], stdin: str) -> ExecResult:
    """
    Run a program with text on stdin and capture its output.

    :param Sequence[str] argv: The program and its arguments.
    :param str stdin: The text to send on standard input.
    :returns: The exit code and both streams, kept apart.
    :rtype: ExecResult
    :raises FileNotFoundError: If the program is not installed.
    :raises subprocess.TimeoutExpired: If it runs over 60 seconds.
    """
    done = subprocess.run(
        list(argv),
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
        timeout=CAPTURE_TIMEOUT_SECONDS,
    )
    return ExecResult(done.returncode, done.stdout, done.stderr)


def capture_stdout(argv: Sequence[str]) -> str | None:
    """
    Run a program and return what it printed on standard output.

    :param Sequence[str] argv: The program and its arguments.
    :returns: Standard output, or None when the program failed.
    :rtype: str | None
    :raises FileNotFoundError: If the program is not installed.
    """
    result = run_captured(argv, "")
    if result.returncode != 0:
        return None
    return result.stdout


def port_in_use(host: str, port: int) -> bool:
    """
    Tell whether something accepts connections on a TCP port.

    :param str host: The address to try.
    :param int port: The port to try.
    :returns: True when a connection succeeds.
    :rtype: bool
    """
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex((host, port)) == 0
