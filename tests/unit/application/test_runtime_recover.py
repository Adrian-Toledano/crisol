"""Tests for the steps of `crisol runtime recover`.

They use a fake runtime and a recording runner: no docker, no GPU.

The file is ordered constants, functions, then tests.
"""

from datetime import timedelta
from pathlib import Path

import pytest

from crisol.application.runtime_control import RuntimeCommandError
from crisol.application.runtime_recover import (
    RecoverTools,
    recover,
    recreate_argv,
)
from crisol.application.ui import DOCKER_MISSING
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.models import RunningModel
from crisol.infrastructure.fakes import RecordingRunner
from crisol.infrastructure.fakes.runtime import FakeRuntime

COMPOSE = Path("/srv/crisol/compose.yaml")
LOADED = RunningModel("alpha", "ready", timedelta(seconds=900))
RECREATE = (
    "docker",
    "compose",
    "-f",
    "/srv/crisol/compose.yaml",
    "up",
    "-d",
    "--force-recreate",
    "llama-swap",
)


def make_tools(
    runner: RecordingRunner,
    runtime: FakeRuntime | None = None,
    file_there: bool = True,
) -> RecoverTools:
    """
    Build the tools over the fakes.

    :param RecordingRunner runner: Stands in for docker.
    :param FakeRuntime | None runtime: The runtime; one with a loaded
        model when None.
    :param bool file_there: What the file check answers.
    :returns: The tools.
    :rtype: RecoverTools
    """
    fake = runtime or FakeRuntime(("alpha",), (LOADED,))
    return RecoverTools(fake, runner, COMPOSE, lambda _path: file_there)


def test_recreate_argv_is_the_hint_command() -> None:
    """
    The recreate command forces a new llama-swap container.

    :returns: None. A pass means the exact argv for the given file.
    :rtype: None
    """
    assert recreate_argv(COMPOSE) == RECREATE


def test_recover_unloads_everything_then_recreates() -> None:
    """
    Every model is unloaded, then the container is recreated once.

    :returns: None. A pass means no model is loaded, one recreate argv was
        run, and the text says both steps.
    :rtype: None
    """
    runner = RecordingRunner()
    runtime = FakeRuntime(("alpha",), (LOADED,))
    text = recover(make_tools(runner, runtime))
    assert runtime.running() == []
    assert runner.calls == [RECREATE]
    assert text.splitlines() == [
        "unloaded alpha",
        "recreated the llama-swap container",
    ]


def test_recover_recreates_even_when_nothing_is_loaded() -> None:
    """
    A held GPU with no loaded model is the case recover is for.

    :returns: None. A pass means the container is recreated anyway.
    :rtype: None
    """
    runner = RecordingRunner()
    runtime = FakeRuntime(("alpha",), ())
    recover(make_tools(runner, runtime))
    assert runner.calls == [RECREATE]


def test_recover_stops_when_the_runtime_cannot_be_asked() -> None:
    """
    If the unload fails, the container is not touched.

    :returns: None. A pass means ProviderUnavailable and no docker call.
    :rtype: None
    """
    runner = RecordingRunner()
    runtime = FakeRuntime(("alpha",), (), False)
    with pytest.raises(ProviderUnavailable):
        recover(make_tools(runner, runtime))
    assert runner.calls == []


def test_recover_needs_the_compose_file() -> None:
    """
    A missing Compose file is a short error before anything is run.

    :returns: None. A pass means RuntimeCommandError naming the file, and
        nothing unloaded or run.
    :rtype: None
    """
    runner = RecordingRunner()
    runtime = FakeRuntime(("alpha",), (LOADED,))
    with pytest.raises(RuntimeCommandError, match=r"compose\.yaml not found"):
        recover(make_tools(runner, runtime, file_there=False))
    assert runner.calls == []
    assert [model.id for model in runtime.running()] == ["alpha"]


def test_recover_says_when_docker_is_missing() -> None:
    """
    Docker not installed is a short error.

    :returns: None. A pass means RuntimeCommandError with DOCKER_MISSING.
    :rtype: None
    """
    runner = RecordingRunner(docker_missing=True)
    with pytest.raises(RuntimeCommandError) as caught:
        recover(make_tools(runner))
    assert str(caught.value) == DOCKER_MISSING


def test_recover_reports_a_failed_recreate() -> None:
    """
    A non-zero compose exit is an error with the code.

    :returns: None. A pass means RuntimeCommandError naming exit code 3.
    :rtype: None
    """
    runner = RecordingRunner(exit_code=3)
    with pytest.raises(RuntimeCommandError, match="exit code 3"):
        recover(make_tools(runner))


def test_recover_checks_the_compose_file_path() -> None:
    """
    The file check is asked about the Compose file, not another path.

    :returns: None. A pass means a check true only for the Compose file
        lets the recover run.
    :rtype: None
    """
    runner = RecordingRunner()
    tools = RecoverTools(
        FakeRuntime(("alpha",), (LOADED,)),
        runner,
        COMPOSE,
        lambda path: path == COMPOSE,
    )
    recover(tools)
    assert runner.calls == [RECREATE]
