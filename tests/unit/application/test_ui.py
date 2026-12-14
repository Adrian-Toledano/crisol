"""Tests for `UiController`, which drives Open WebUI through Compose.

They use a recording runner and opener: no real docker, no real browser.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.ui import UI_URL, UiController, UiError
from crisol.infrastructure.fakes import RecordingOpener, RecordingRunner

COMPOSE = Path("deploy/runtime/compose.yaml")
BASE = ("docker", "compose", "-f", "deploy/runtime/compose.yaml")


def make_controller(
    runner: RecordingRunner,
    opener: RecordingOpener | None = None,
    port_busy: bool = False,
    compose_file: Path = COMPOSE,
) -> UiController:
    """
    Build a controller over the fakes.

    :param RecordingRunner runner: Stands in for docker.
    :param RecordingOpener | None opener: Stands in for the browser.
    :param bool port_busy: What the port probe answers.
    :param Path compose_file: The Compose file the controller uses.
    :returns: The controller.
    :rtype: UiController
    """
    return UiController(
        run=runner,
        open_url=opener or RecordingOpener(),
        port_busy=lambda: port_busy,
        compose_file=compose_file,
        file_exists=lambda _path: True,
    )


def test_up_starts_llama_swap_and_open_webui() -> None:
    """
    `up` runs one detached compose up naming both services.

    :returns: Nothing. Passes when the argv is exactly the expected one.
    :rtype: None
    """
    runner = RecordingRunner()
    make_controller(runner).up()
    expected = (*BASE, "up", "-d", "llama-swap", "open-webui")
    assert runner.calls == [expected]


def test_down_removes_only_open_webui_and_never_the_volume() -> None:
    """
    `down` stops and removes the one service, with no `down` or `-v`.

    :returns: Nothing. Passes when the argv is exactly the expected one,
        which names neither llama-swap, `down` nor a volume flag.
    :rtype: None
    """
    runner = RecordingRunner()
    make_controller(runner).down()
    assert runner.calls == [(*BASE, "rm", "-s", "-f", "open-webui")]


def test_open_opens_the_url_and_returns_it() -> None:
    """
    `open` gives the URL to the opener and returns it.

    :returns: Nothing. Passes when the opener got the loopback URL.
    :rtype: None
    """
    opener = RecordingOpener()
    url = make_controller(RecordingRunner(), opener).open()
    assert url == UI_URL == "http://127.0.0.1:3001"
    assert opener.urls == [UI_URL]


def test_open_does_not_fail_when_no_browser_opens() -> None:
    """
    A browser that cannot open still returns the URL to print.

    :returns: Nothing. Passes when no error is raised.
    :rtype: None
    """
    opener = RecordingOpener(succeeds=False)
    assert make_controller(RecordingRunner(), opener).open() == UI_URL


def test_missing_docker_is_a_short_error() -> None:
    """
    A missing docker binary becomes a `UiError` that names docker.

    :returns: Nothing. Passes when the message mentions docker.
    :rtype: None
    """
    runner = RecordingRunner(docker_missing=True)
    with pytest.raises(UiError, match="docker"):
        make_controller(runner).up()


@pytest.mark.parametrize("code", [1, 17, -9])
@pytest.mark.parametrize("action", ["up", "down"])
def test_compose_failure_shows_the_exit_code(action: str, code: int) -> None:
    """
    A non-zero exit from compose, even 1 or negative, is reported.

    :param str action: The controller method to call.
    :param int code: The exit code the fake docker returns.
    :returns: Nothing. Passes when the message holds the exit code.
    :rtype: None
    """
    runner = RecordingRunner(exit_code=code)
    controller = make_controller(runner)
    with pytest.raises(UiError, match=f"exit code {code}"):
        getattr(controller, action)()


def test_up_with_port_busy_does_not_call_docker() -> None:
    """
    A busy port 3001 stops `up` before compose runs.

    :returns: Nothing. Passes when the error names the port and docker was
        not called.
    :rtype: None
    """
    runner = RecordingRunner()
    with pytest.raises(UiError, match="3001") as caught:
        make_controller(runner, port_busy=True).up()
    assert "crisol ui open" in str(caught.value)
    assert runner.calls == []


def test_missing_compose_file_is_a_short_error(tmp_path: Path) -> None:
    """
    A compose file that does not exist is reported before docker runs.

    :param Path tmp_path: A directory that holds no compose file.
    :returns: Nothing. Passes when the error names the file.
    :rtype: None
    """
    runner = RecordingRunner()
    controller = UiController(
        run=runner,
        open_url=RecordingOpener(),
        port_busy=lambda: False,
        compose_file=tmp_path / "compose.yaml",
        file_exists=Path.is_file,
    )
    with pytest.raises(UiError) as caught:
        controller.down()
    assert str(tmp_path / "compose.yaml") in str(caught.value)
    assert "root of the Crisol checkout" in str(caught.value)
    assert runner.calls == []
