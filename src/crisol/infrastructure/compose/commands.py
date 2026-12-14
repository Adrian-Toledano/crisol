"""The real command runner and port probe for `crisol ui`.

The file is ordered functions only.
"""

import socket
import subprocess
from collections.abc import Sequence


def run_command(argv: Sequence[str]) -> int:
    """
    Run a program with the terminal's input and output.

    :param Sequence[str] argv: The program and its arguments.
    :returns: The exit code.
    :rtype: int
    :raises FileNotFoundError: If the program is not installed.
    """
    return subprocess.run(list(argv), check=False).returncode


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
