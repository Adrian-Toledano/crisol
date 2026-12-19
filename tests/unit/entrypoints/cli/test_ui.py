"""Tests for `crisol ui start|stop|open`.

They put a controller over fakes in place of `build_ui_controller`.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Callable
from pathlib import Path

import pytest
import typer.main
from typer.testing import CliRunner

from crisol.application.ui import (
    POLL_INTERVAL_SECONDS,
    READY_TIMEOUT_SECONDS,
    UiController,
    UiReadiness,
)
from crisol.entrypoints.cli import ui as ui_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import RecordingOpener, RecordingRunner

RUNNER = CliRunner()
REPO_ROOT = Path(__file__).resolve().parents[4]
EXPECTED_COMPOSE = Path("deploy/runtime/compose.yaml")
URL = "http://127.0.0.1:3001"
WAITING = "Waiting for Open WebUI to start (up to 30 s)..."
STILL_STARTING = "Open WebUI is still starting."
NOT_ANSWERING = "Open WebUI is not answering yet; opening anyway"
MAX_POLLS = int(READY_TIMEOUT_SECONDS / POLL_INTERVAL_SECONDS)


def install(
    monkeypatch: pytest.MonkeyPatch,
    runner: RecordingRunner,
    opener: RecordingOpener,
    port_busy: bool = False,
    compose_files: list[Path] | None = None,
    running: str = "",
    events: list[str] | None = None,
    statuses: list[int | None] | None = None,
    sleeps: list[float] | None = None,
) -> None:
    """
    Make the command use a controller over the fakes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param RecordingRunner runner: Stands in for docker.
    :param RecordingOpener opener: Stands in for the browser.
    :param bool port_busy: What the port probe answers.
    :param list[Path] | None compose_files: Receives the Compose file
        each build was asked for.
    :param str running: What `compose ps -q open-webui` prints.
    :param list[str] | None events: Receives "run" for each docker call
        and "open" for each browser call, in order.
    :param list[int | None] | None statuses: What each probe call answers,
        in order; the last one repeats. None means it answers 200 at once.
    :param list[float] | None sleeps: Receives each requested pause.
    :returns: Nothing.
    :rtype: None
    """

    def build(compose_file: Path) -> UiController:
        if compose_files is not None:
            compose_files.append(compose_file)
        return UiController(
            run=recorded(runner, "run", events),
            open_url=recorded(opener, "open", events),
            port_busy=lambda: port_busy,
            compose_file=compose_file,
            file_exists=lambda _path: True,
            capture=lambda _argv: running,
        )

    answers = list(statuses) if statuses else [200]
    pauses = sleeps if sleeps is not None else []

    def probe(_url: str) -> int | None:
        return answers.pop(0) if len(answers) > 1 else answers[0]

    monkeypatch.setattr(ui_module, "build_ui_controller", build)
    monkeypatch.setattr(
        ui_module,
        "build_ui_readiness",
        lambda: UiReadiness(probe=probe, sleep=pauses.append),
    )


def recorded[**P, R](
    target: Callable[P, R],
    name: str,
    events: list[str] | None,
) -> Callable[P, R]:
    """
    Wrap a fake so each call also appends a name to a shared list.

    :param Callable[P, R] target: The fake to call.
    :param str name: What to append per call.
    :param list[str] | None events: The shared list, or None for no log.
    :returns: The fake itself, or a wrapper that logs first.
    :rtype: Callable[P, R]
    """
    if events is None:
        return target

    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        events.append(name)
        return target(*args, **kwargs)

    return wrapper


def test_ui_help_lists_the_three_commands() -> None:
    """
    `crisol ui --help` lists exactly start, stop and open, one per line.

    :returns: Nothing. Passes when exit code is 0, the registered commands
        are exactly those three and each is a line of the help table.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["ui", "--help"])
    assert result.exit_code == 0
    group = typer.main.get_group(ui_module.ui_app)
    assert sorted(group.commands) == ["open", "start", "stop"]
    lines = [
        line.strip("│ ").split()[:1] for line in result.output.splitlines()
    ]
    for name in ("start", "stop", "open"):
        assert [name] in lines


def test_start_runs_compose_and_prints_the_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui start` runs compose once and prints where the UI is.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0, one call was made and
        the URL is printed.
    :rtype: None
    """
    runner = RecordingRunner()
    install(monkeypatch, runner, RecordingOpener())
    result = RUNNER.invoke(app, ["ui", "start"])
    assert result.exit_code == 0
    assert len(runner.calls) == 1
    assert URL in result.output


def test_start_ready_at_once_prints_no_waiting_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui start` with Open WebUI already answering does not wait.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the URL shows, no waiting message
        shows and nothing slept.
    :rtype: None
    """
    sleeps: list[float] = []
    install(monkeypatch, RecordingRunner(), RecordingOpener(), sleeps=sleeps)
    result = RUNNER.invoke(app, ["ui", "start"])
    assert result.exit_code == 0
    assert URL in result.output
    assert "Waiting" not in result.output
    assert sleeps == []


def test_bare_ui_waits_then_opens_after_k_polls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui` waits while Open WebUI does not answer, then opens the browser.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the waiting message shows once, the
        code slept 3 times and the browser opened after the start.
    :rtype: None
    """
    sleeps: list[float] = []
    opener = RecordingOpener()
    install(
        monkeypatch,
        RecordingRunner(),
        opener,
        statuses=[None, None, 502, 200],
        sleeps=sleeps,
    )
    result = RUNNER.invoke(app, ["ui"])
    assert result.exit_code == 0
    assert result.output.count(WAITING) == 1
    assert sleeps == [POLL_INTERVAL_SECONDS] * 3
    assert opener.urls == [URL]


def test_start_never_ready_says_still_starting_and_exits_0(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui start` that times out explains how to check again and exits 0.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0, the message names the
        Compose file and the pauses add up to the limit.
    :rtype: None
    """
    sleeps: list[float] = []
    install(
        monkeypatch,
        RecordingRunner(),
        RecordingOpener(),
        statuses=[None],
        sleeps=sleeps,
    )
    result = RUNNER.invoke(app, ["ui", "start"])
    assert result.exit_code == 0
    assert STILL_STARTING in result.output
    assert "crisol ui open" in result.output
    flat = " ".join(result.output.split())
    assert f"-f {EXPECTED_COMPOSE} logs open-webui" in flat
    assert len(sleeps) == MAX_POLLS == 30
    assert sum(sleeps) == READY_TIMEOUT_SECONDS


def test_bare_ui_never_ready_does_not_open_the_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui` that times out leaves the browser closed and exits 0.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0, the still-starting
        message shows and the opener was never called.
    :rtype: None
    """
    opener = RecordingOpener()
    install(monkeypatch, RecordingRunner(), opener, statuses=[None])
    result = RUNNER.invoke(app, ["ui"])
    assert result.exit_code == 0
    assert STILL_STARTING in result.output
    assert opener.urls == []


def test_open_not_answering_notes_it_and_opens_anyway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui open` with no answer prints a note, opens and does not wait.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the note and the URL show, the opener
        got the URL and nothing slept.
    :rtype: None
    """
    sleeps: list[float] = []
    opener = RecordingOpener()
    install(
        monkeypatch,
        RecordingRunner(),
        opener,
        statuses=[None],
        sleeps=sleeps,
    )
    result = RUNNER.invoke(app, ["ui", "open"])
    assert result.exit_code == 0
    assert NOT_ANSWERING in result.output
    assert opener.urls == [URL]
    assert sleeps == []


def test_open_answering_prints_no_note(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui open` with Open WebUI answering prints no note.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the note is absent and the browser
        opened.
    :rtype: None
    """
    opener = RecordingOpener()
    install(monkeypatch, RecordingRunner(), opener)
    result = RUNNER.invoke(app, ["ui", "open"])
    assert NOT_ANSWERING not in result.output
    assert opener.urls == [URL]


def test_start_with_our_own_stack_running_says_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui start` with port 3001 held by our own service proceeds and says so.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0, compose ran and the
        output holds the "already running" line and the URL.
    :rtype: None
    """
    runner = RecordingRunner()
    install(monkeypatch, runner, RecordingOpener(), True, running="abc123\n")
    result = RUNNER.invoke(app, ["ui", "start"])
    assert result.exit_code == 0
    assert len(runner.calls) == 1
    assert "already running" in result.output
    assert URL in result.output


def test_open_opens_the_browser_and_prints_the_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui open` calls the opener with the URL and prints it.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the opener got the URL and it printed.
    :rtype: None
    """
    opener = RecordingOpener()
    install(monkeypatch, RecordingRunner(), opener)
    result = RUNNER.invoke(app, ["ui", "open"])
    assert result.exit_code == 0
    assert opener.urls == [URL]
    assert URL in result.output


def docker_missing_runner() -> RecordingRunner:
    """
    Build a fake docker that is not installed.

    :returns: A runner that raises `FileNotFoundError`.
    :rtype: RecordingRunner
    """
    return RecordingRunner(docker_missing=True)


def failing_runner() -> RecordingRunner:
    """
    Build a fake docker that exits with code 5.

    :returns: A runner that returns 5.
    :rtype: RecordingRunner
    """
    return RecordingRunner(exit_code=5)


@pytest.mark.parametrize("action", ["start", "stop"])
@pytest.mark.parametrize(
    ("make_runner", "word"),
    [
        (docker_missing_runner, "docker"),
        (failing_runner, "exit code 5"),
    ],
)
def test_errors_are_short_and_have_no_traceback(
    monkeypatch: pytest.MonkeyPatch,
    make_runner: Callable[[], RecordingRunner],
    word: str,
    action: str,
) -> None:
    """
    A docker problem exits with 1 and one "error:" line, for start and stop.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Callable[[], RecordingRunner] make_runner: Builds the failing
        fake docker for this run.
    :param str word: Text the message must hold.
    :param str action: The `ui` subcommand to run.
    :returns: Nothing. Passes when exit code is 1, the message holds the
        word and there is no traceback.
    :rtype: None
    """
    install(monkeypatch, make_runner(), RecordingOpener())
    result = RUNNER.invoke(app, ["ui", action])
    assert result.exit_code == 1
    assert "error:" in result.output
    assert word in result.output
    assert "Traceback" not in result.output


def test_start_with_port_busy_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    A busy port 3001 makes `ui start` exit with 1 and name the port.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 1 and the port is named.
    :rtype: None
    """
    install(monkeypatch, RecordingRunner(), RecordingOpener(), True)
    result = RUNNER.invoke(app, ["ui", "start"])
    assert result.exit_code == 1
    assert "3001" in result.output


def test_commands_use_the_repository_compose_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Every action asks for `deploy/runtime/compose.yaml`, which exists.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when each build got that relative path and
        the file exists under the repository root.
    :rtype: None
    """
    asked: list[Path] = []
    install(
        monkeypatch,
        RecordingRunner(),
        RecordingOpener(),
        compose_files=asked,
    )
    for action in ("start", "stop", "open"):
        RUNNER.invoke(app, ["ui", action])
    assert asked == [EXPECTED_COMPOSE] * 3
    assert (REPO_ROOT / EXPECTED_COMPOSE).is_file()


def test_stop_says_llama_swap_and_chats_are_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `ui stop` tells the user what it did not stop.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0 and the output says
        Open WebUI stopped and llama-swap and chats are kept.
    :rtype: None
    """
    install(monkeypatch, RecordingRunner(), RecordingOpener())
    result = RUNNER.invoke(app, ["ui", "stop"])
    assert result.exit_code == 0
    expected = "Open WebUI stopped. llama-swap and your chats are kept."
    assert expected in result.output


def test_bare_ui_starts_then_opens_in_that_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `crisol ui` alone starts the stack and then opens the browser.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0, compose ran once, the
        opener got the URL and the start message came before the end.
    :rtype: None
    """
    runner = RecordingRunner()
    opener = RecordingOpener()
    events: list[str] = []
    install(monkeypatch, runner, opener, events=events)
    result = RUNNER.invoke(app, ["ui"])
    assert result.exit_code == 0
    assert len(runner.calls) == 1
    assert opener.urls == [URL]
    assert events == ["run", "open"]


def test_bare_ui_is_idempotent_with_our_own_stack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `crisol ui` with our own Open WebUI running still opens the browser.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 0, the "already running"
        line shows and the opener got the URL.
    :rtype: None
    """
    opener = RecordingOpener()
    install(
        monkeypatch,
        RecordingRunner(),
        opener,
        True,
        running="abc123\n",
    )
    result = RUNNER.invoke(app, ["ui"])
    assert result.exit_code == 0
    assert "already running" in result.output
    assert opener.urls == [URL]


def test_bare_ui_does_not_open_when_start_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `crisol ui` with a failing start prints the error and opens nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit code is 1, the error is shown and
        the opener was never called.
    :rtype: None
    """
    opener = RecordingOpener()
    install(monkeypatch, failing_runner(), opener)
    result = RUNNER.invoke(app, ["ui"])
    assert result.exit_code == 1
    assert "error:" in result.output
    assert opener.urls == []


@pytest.mark.parametrize("action", ["start", "stop", "open"])
def test_subcommands_do_not_run_the_bare_behaviour(
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    """
    A subcommand does only its own step, not start then open.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str action: The `ui` subcommand to run.
    :returns: Nothing. Passes when the run count and the opener calls
        match that one subcommand alone.
    :rtype: None
    """
    runner = RecordingRunner()
    opener = RecordingOpener()
    install(monkeypatch, runner, opener)
    RUNNER.invoke(app, ["ui", action])
    assert len(runner.calls) == (0 if action == "open" else 1)
    assert len(opener.urls) == (1 if action == "open" else 0)


def test_ui_help_describes_the_bare_behaviour() -> None:
    """
    `crisol ui --help` says what `crisol ui` does without a subcommand.

    :returns: Nothing. Passes when exit code is 0 and the help says it
        starts and opens.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["ui", "--help"])
    assert result.exit_code == 0
    flat = " ".join(result.output.split())
    assert "Without a command" in flat
    assert "start" in flat
    assert "open" in flat


@pytest.mark.parametrize("old_name", ["up", "down"])
def test_old_command_names_are_rejected(old_name: str) -> None:
    """
    The released names `ui up` and `ui down` no longer exist.

    :param str old_name: The removed subcommand.
    :returns: Nothing. Passes when the exit code is 2 (usage error).
    :rtype: None
    """
    result = RUNNER.invoke(app, ["ui", old_name])
    assert result.exit_code == 2
