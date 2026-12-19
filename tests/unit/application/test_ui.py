"""Tests for `UiController`, which drives Open WebUI through Compose.

They use a recording runner and opener: no real docker, no real browser.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Sequence
from pathlib import Path

import pytest

from crisol.application.ui import (
    DOCKER_MISSING,
    POLL_INTERVAL_SECONDS,
    READY_TIMEOUT_SECONDS,
    UI_URL,
    UiController,
    UiError,
    UiReadiness,
    missing_file_message,
)
from crisol.infrastructure.fakes import RecordingOpener, RecordingRunner

COMPOSE = Path("deploy/runtime/compose.yaml")
BASE = ("docker", "compose", "-f", "deploy/runtime/compose.yaml")


def make_controller(
    runner: RecordingRunner,
    opener: RecordingOpener | None = None,
    port_busy: bool = False,
    compose_file: Path = COMPOSE,
    running: str | None = "",
    asked: list[tuple[str, ...]] | None = None,
) -> UiController:
    """
    Build a controller over the fakes.

    :param RecordingRunner runner: Stands in for docker.
    :param RecordingOpener | None opener: Stands in for the browser.
    :param bool port_busy: What the port probe answers.
    :param Path compose_file: The Compose file the controller uses.
    :param str | None running: What `compose ps -q open-webui` prints;
        None when docker fails.
    :param list[tuple[str, ...]] | None asked: Receives each argv the
        capture function was given.
    :returns: The controller.
    :rtype: UiController
    """

    def capture(argv: Sequence[str]) -> str | None:
        if asked is not None:
            asked.append(tuple(argv))
        return running

    return UiController(
        run=runner,
        open_url=opener or RecordingOpener(),
        port_busy=lambda: port_busy,
        compose_file=compose_file,
        file_exists=lambda _path: True,
        capture=capture,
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
    assert "something other" in str(caught.value)
    assert runner.calls == []


def test_up_with_port_busy_by_another_holder_names_it_as_not_ours() -> None:
    """
    A busy port with no running open-webui of ours is "not ours".

    :returns: Nothing. Passes when the error says something other than
        Crisol's Open WebUI holds the port, and compose did not run.
    :rtype: None
    """
    runner = RecordingRunner()
    controller = make_controller(runner, port_busy=True, running="\n")
    with pytest.raises(UiError, match="something other than") as caught:
        controller.up()
    assert "could not" not in str(caught.value)
    assert runner.calls == []


def test_up_with_port_busy_and_docker_unreachable_says_it_could_not_tell() -> (
    None
):
    """
    A busy port and a docker that cannot be queried is a different error
    from "not ours".

    :returns: Nothing. Passes when the error says Docker could not be
        queried, does not claim another holder, and compose did not run.
    :rtype: None
    """
    runner = RecordingRunner()
    controller = make_controller(runner, port_busy=True, running=None)
    with pytest.raises(UiError, match="could not be queried") as caught:
        controller.up()
    assert "3001" in str(caught.value)
    assert "crisol ui open" in str(caught.value)
    assert "something other than" not in str(caught.value)
    assert runner.calls == []


def test_up_with_port_busy_by_our_own_service_runs_compose() -> None:
    """
    A busy port held by the project's own open-webui still runs compose.

    :returns: Nothing. Passes when compose up ran, the ps query named the
        service and `up` reported it found the service running.
    :rtype: None
    """
    runner = RecordingRunner()
    asked: list[tuple[str, ...]] = []
    controller = make_controller(
        runner, port_busy=True, running="abc123\n", asked=asked
    )
    assert controller.up() is True
    ps = (*BASE, "ps", "--status", "running", "-q", "open-webui")
    assert asked == [ps]
    assert runner.calls == [(*BASE, "up", "-d", "llama-swap", "open-webui")]


def test_up_with_free_port_reports_not_already_running() -> None:
    """
    A free port starts compose without asking docker what runs.

    :returns: Nothing. Passes when `up` returns False and nothing was asked.
    :rtype: None
    """
    asked: list[tuple[str, ...]] = []
    controller = make_controller(RecordingRunner(), running="abc", asked=asked)
    assert controller.up() is False
    assert asked == []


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
        capture=lambda _argv: "",
    )
    with pytest.raises(UiError) as caught:
        controller.down()
    assert str(tmp_path / "compose.yaml") in str(caught.value)
    assert "root of the Crisol checkout" in str(caught.value)
    assert runner.calls == []


def test_up_with_port_busy_and_docker_missing_says_docker_is_missing() -> None:
    """
    A busy port and a missing docker binary give the docker message.

    :returns: Nothing. Passes when the error is `DOCKER_MISSING`, not a
        port message.
    :rtype: None
    """

    def capture(_argv: Sequence[str]) -> str | None:
        raise FileNotFoundError("docker")

    controller = UiController(
        run=RecordingRunner(),
        open_url=RecordingOpener(),
        port_busy=lambda: True,
        compose_file=COMPOSE,
        file_exists=lambda _path: True,
        capture=capture,
    )
    with pytest.raises(UiError) as caught:
        controller.up()
    assert str(caught.value) == DOCKER_MISSING


def test_up_with_port_busy_and_no_compose_file_never_asks_docker() -> None:
    """
    A busy port with no compose file reports the file before any query.

    :returns: Nothing. Passes when the error is the missing-file message
        and `capture` was never called.
    :rtype: None
    """
    asked: list[tuple[str, ...]] = []

    def capture(argv: Sequence[str]) -> str | None:
        asked.append(tuple(argv))
        return "abc"

    controller = UiController(
        run=RecordingRunner(),
        open_url=RecordingOpener(),
        port_busy=lambda: True,
        compose_file=COMPOSE,
        file_exists=lambda _path: False,
        capture=capture,
    )
    with pytest.raises(UiError) as caught:
        controller.up()
    assert str(caught.value) == missing_file_message(COMPOSE)
    assert asked == []


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (200, True),
        (299, True),
        (300, False),
        (301, False),
        (404, False),
        (502, False),
        (None, False),
    ],
)
def test_answering_is_true_only_for_2xx(
    status: int | None, expected: bool
) -> None:
    """
    Only a 2xx status counts as the UI answering.

    :param int | None status: What the fake probe returns.
    :param bool expected: Whether `answering` should be True.
    :returns: Nothing. Passes when `answering` matches `expected`.
    :rtype: None
    """
    readiness = UiReadiness(probe=lambda _url: status, sleep=lambda _s: None)
    assert readiness.answering() is expected


def test_answering_probes_the_ui_url() -> None:
    """
    The probe is given exactly the UI address.

    :returns: Nothing. Passes when the one probed URL is `UI_URL`.
    :rtype: None
    """
    urls: list[str] = []

    def probe(url: str) -> int | None:
        urls.append(url)
        return 200

    UiReadiness(probe=probe, sleep=lambda _s: None).answering()
    assert urls == ["http://127.0.0.1:3001"]
    assert urls == [UI_URL]


def test_wait_polls_the_expected_times_then_gives_up() -> None:
    """
    A UI that never answers is asked once, then once per poll, and the
    wait sleeps the poll interval each time.

    :returns: Nothing. Passes when `wait` is False, the probe ran
        1 + N times, and every sleep was `POLL_INTERVAL_SECONDS`.
    :rtype: None
    """
    probed: list[str] = []
    sleeps: list[float] = []

    def probe(url: str) -> int | None:
        probed.append(url)
        return None

    readiness = UiReadiness(probe=probe, sleep=sleeps.append)
    polls = int(READY_TIMEOUT_SECONDS / POLL_INTERVAL_SECONDS)
    assert readiness.wait(lambda: None) is False
    assert len(sleeps) == polls
    assert sleeps == [POLL_INTERVAL_SECONDS] * polls
    assert len(probed) == polls + 1


def test_missing_file_checks_the_compose_file_path() -> None:
    """
    With the port busy, the file check receives the compose file path.

    :returns: Nothing. Passes when `file_exists` saw `COMPOSE` and nothing
        else.
    :rtype: None
    """
    checked: list[Path] = []

    def file_exists(path: Path) -> bool:
        checked.append(path)
        return False

    controller = UiController(
        run=RecordingRunner(),
        open_url=RecordingOpener(),
        port_busy=lambda: True,
        compose_file=COMPOSE,
        file_exists=file_exists,
        capture=lambda _argv: "abc",
    )
    with pytest.raises(UiError):
        controller.up()
    assert checked == [COMPOSE]


def test_wait_derives_polls_and_pause_from_the_constants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The poll count is timeout / interval and each sleep is the interval,
    shown with values where division and multiplication differ.

    :param pytest.MonkeyPatch monkeypatch: Sets the two constants.
    :returns: Nothing. Passes when a 10 s timeout at 0.5 s sleeps 20 times
        of 0.5.
    :rtype: None
    """
    monkeypatch.setattr("crisol.application.ui.READY_TIMEOUT_SECONDS", 10)
    monkeypatch.setattr("crisol.application.ui.POLL_INTERVAL_SECONDS", 0.5)
    sleeps: list[float] = []
    readiness = UiReadiness(probe=lambda _url: None, sleep=sleeps.append)
    assert readiness.wait(lambda: None) is False
    assert sleeps == [0.5] * 20
