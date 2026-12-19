"""Tests for the real subprocess runner and the port probe.

They run `python` itself, never docker.

The file is ordered functions, then tests.
"""

import socket
import subprocess
import sys

import pytest

from crisol.infrastructure.compose.commands import (
    capture_stdout,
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


def test_run_captured_keeps_the_streams_apart() -> None:
    """
    Standard output and error come back separately with the exit code.

    :returns: Nothing. Passes when each stream holds only its own text.
    :rtype: None
    """
    code = (
        "import sys; print('out'); print('err', file=sys.stderr); sys.exit(5)"
    )
    result = run_captured((sys.executable, "-c", code), "")
    assert (result.returncode, result.stdout, result.stderr) == (
        5,
        "out\n",
        "err\n",
    )
    assert result.output == "out\nerr\n"


def test_run_captured_passes_a_sixty_second_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The capture runs `subprocess.run` with a 60 second timeout.

    :param pytest.MonkeyPatch monkeypatch: Patches `subprocess.run`.
    :returns: Nothing. Passes when the timeout seen is 60.
    :rtype: None
    """
    seen: dict[str, object] = {}

    def fake_run(
        _argv: object, **kwargs: object
    ) -> subprocess.CompletedProcess[str]:
        """
        Record the keyword arguments.

        :param object _argv: The command.
        :param object kwargs: The keyword arguments.
        :returns: An empty successful result.
        :rtype: subprocess.CompletedProcess[str]
        """
        seen.update(kwargs)
        return subprocess.CompletedProcess([], 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    run_captured(("x",), "")
    assert seen["timeout"] == 60


def test_run_captured_raises_when_the_program_is_missing() -> None:
    """
    A program that is not installed raises `FileNotFoundError`.

    :returns: Nothing. Passes when the error is raised.
    :rtype: None
    """
    with pytest.raises(FileNotFoundError):
        run_captured(("crisol-no-such-program-xyz",), "")


def test_capture_stdout_returns_output_only_on_success() -> None:
    """
    The capture returns stdout for exit 0 and None otherwise, so a failed
    command is not mistaken for an empty answer.

    :returns: Nothing. Passes when a success gives its text and a failure
        gives None.
    :rtype: None
    """
    ok = (sys.executable, "-c", "print('id1')")
    failing = (sys.executable, "-c", "print('x'); raise SystemExit(1)")
    assert capture_stdout(ok) == "id1\n"
    assert capture_stdout(failing) is None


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
