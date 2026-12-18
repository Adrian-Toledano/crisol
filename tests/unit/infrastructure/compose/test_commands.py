"""Tests for the real subprocess runner and the port probe.

They run `python` itself, never docker.

The file is ordered functions, then tests.
"""

import socket
import sys

import pytest

from crisol.infrastructure.compose.commands import (
    port_in_use,
    run_captured,
    run_command,
)


def test_run_command_returns_the_exit_code() -> None:
    """
    The runner returns the exit code of the child process.

    :returns: Nothing. Passes when the code is 3.
    :rtype: None
    """
    argv = (sys.executable, "-c", "raise SystemExit(3)")
    assert run_command(argv) == 3


def test_run_command_raises_when_the_program_is_missing() -> None:
    """
    A program that is not installed raises `FileNotFoundError`.

    :returns: Nothing. Passes when the error is raised.
    :rtype: None
    """
    with pytest.raises(FileNotFoundError):
        run_command(("crisol-no-such-program-xyz",))


def test_run_captured_sends_stdin_and_returns_output() -> None:
    """
    The runner feeds stdin to the child and returns code and output.

    :returns: Nothing. Passes when the child echoes stdin and exits 4.
    :rtype: None
    """
    code = "import sys; print(sys.stdin.read()); sys.exit(4)"
    result = run_captured((sys.executable, "-c", code), "hello")
    assert (result.returncode, result.output.strip()) == (4, "hello")


def test_run_captured_raises_when_the_program_is_missing() -> None:
    """
    A program that is not installed raises `FileNotFoundError`.

    :returns: Nothing. Passes when the error is raised.
    :rtype: None
    """
    with pytest.raises(FileNotFoundError):
        run_captured(("crisol-no-such-program-xyz",), "")


def test_port_in_use_sees_a_listening_socket() -> None:
    """
    The probe says busy for a listening port and free after it closes.

    :returns: Nothing. Passes when the answers are True then False.
    :rtype: None
    """
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        port = server.getsockname()[1]
        assert port_in_use("127.0.0.1", port) is True
    assert port_in_use("127.0.0.1", port) is False
