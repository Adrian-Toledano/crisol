"""Tests for `crisol runtime status|unload`.

Runtime and hardware are fakes; no docker, network or GPU is reached.

The file is ordered constants, functions, then tests.
"""

from datetime import timedelta
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from crisol.application.runtime_recover import RecoverTools
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import RunningModel
from crisol.entrypoints.cli import runtime as runtime_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import RecordingRunner
from crisol.infrastructure.fakes.hardware import FakeHardware
from crisol.infrastructure.fakes.runtime import FakeRuntime
from tests.unit.bootstrap_support import patch_bootstrap

RUNNER = CliRunner()
GPU = GpuInfo(0, "RTX 4060", 8188, 5120, "550.1", ())
LOADED = RunningModel("alpha", "ready", timedelta(seconds=900))
NO_TERMINAL = (
    "error: this would ask before unloading every model and recreating "
    "the llama-swap container, but there is no terminal; add --yes to "
    "do it anyway."
)


def use_runtime(
    monkeypatch: pytest.MonkeyPatch,
    loaded: tuple[RunningModel, ...] = (),
    reachable: bool = True,
    gpus: tuple[GpuInfo, ...] = (GPU,),
) -> FakeRuntime:
    """
    Replace the runtime and the hardware the commands build.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param tuple[RunningModel, ...] loaded: The loaded models.
    :param bool reachable: False plays llama-swap being down.
    :param tuple[GpuInfo, ...] gpus: The GPUs the hardware reports.
    :returns: The fake runtime.
    :rtype: FakeRuntime
    """
    names = ("alpha", "beta")
    fake = FakeRuntime(names, loaded, reachable)
    hardware = FakeHardware(HardwareProfile(gpus, 0))
    patch_bootstrap(monkeypatch, "build_runtime", lambda _s: fake)
    patch_bootstrap(monkeypatch, "build_hardware", lambda _s: hardware)
    return fake


def test_runtime_help_lists_status_unload_and_recover() -> None:
    """
    The group has `status`, `unload` and `recover`, and no `restart`.

    :returns: None; a pass means exit 0 and exactly those three commands.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["runtime", "--help"])
    assert result.exit_code == 0
    group = typer.main.get_group(runtime_module.runtime_app)
    assert sorted(group.commands) == ["recover", "status", "unload"]


def test_status_prints_model_ttl_and_gpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `status` shows the loaded model with its state and the GPU memory.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 and the facts in the output.
    :rtype: None
    """
    use_runtime(monkeypatch, (LOADED,))
    result = RUNNER.invoke(app, ["runtime", "status"])
    assert result.exit_code == 0, result.output
    assert "alpha" in result.output
    assert "ready" in result.output
    assert "900 s" in result.output
    assert "5120 / 8188 MiB" in result.output


def test_status_without_gpu_still_succeeds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No GPU reading is said and does not fail the command.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 and the unavailable line.
    :rtype: None
    """
    use_runtime(monkeypatch, (LOADED,), gpus=())
    result = RUNNER.invoke(app, ["runtime", "status"])
    assert result.exit_code == 0, result.output
    assert "GPU memory: unavailable" in result.output


def test_status_with_the_runtime_down_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An unreachable llama-swap is `error: ...` with exit 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and "error:" in the output.
    :rtype: None
    """
    use_runtime(monkeypatch, reachable=False)
    result = RUNNER.invoke(app, ["runtime", "status"])
    assert result.exit_code == 1
    assert "error:" in result.output


def test_unload_one_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    `unload <id>` unloads that model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 and nothing loaded afterwards.
    :rtype: None
    """
    fake = use_runtime(monkeypatch, (LOADED,))
    result = RUNNER.invoke(app, ["runtime", "unload", "alpha"])
    assert result.exit_code == 0, result.output
    assert fake.running() == []


def test_unload_unknown_id_shows_the_runtime_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An unknown id is shown as `error: ...` with exit 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and the id in the message.
    :rtype: None
    """
    use_runtime(monkeypatch, (LOADED,))
    result = RUNNER.invoke(app, ["runtime", "unload", "nope"])
    assert result.exit_code == 1
    assert "error:" in result.output
    assert "nope" in result.output


def test_unload_without_target_does_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No id and no `--all` is an error with a hint and unloads nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, the hint and the model still
        loaded.
    :rtype: None
    """
    fake = use_runtime(monkeypatch, (LOADED,))
    result = RUNNER.invoke(app, ["runtime", "unload"])
    assert result.exit_code == 1
    assert "--all" in result.output
    assert [m.id for m in fake.running()] == ["alpha"]


def test_unload_all_says_what_was_unloaded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `--all` unloads everything and names it.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, nothing loaded and "alpha" said.
    :rtype: None
    """
    fake = use_runtime(monkeypatch, (LOADED,))
    result = RUNNER.invoke(app, ["runtime", "unload", "--all"])
    assert result.exit_code == 0, result.output
    assert fake.running() == []
    assert "alpha" in result.output


def test_unload_all_with_the_runtime_down_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An unreachable llama-swap is never silent.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and "error:" in the output.
    :rtype: None
    """
    use_runtime(monkeypatch, reachable=False)
    result = RUNNER.invoke(app, ["runtime", "unload", "--all"])
    assert result.exit_code == 1
    assert "error:" in result.output


def use_recover(
    monkeypatch: pytest.MonkeyPatch,
    runtime: FakeRuntime,
    runner: RecordingRunner,
) -> None:
    """
    Replace the tools `runtime recover` builds with fakes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param FakeRuntime runtime: The runtime to unload.
    :param RecordingRunner runner: Stands in for docker.
    :returns: Nothing.
    :rtype: None
    """
    tools = RecoverTools(
        runtime, runner, Path("compose.yaml"), lambda _path: True
    )
    monkeypatch.setattr(
        runtime_module, "build_recover_tools", lambda _s: tools
    )


def test_recover_with_yes_unloads_and_recreates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `recover --yes` does both steps without asking.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, nothing loaded and one recreate.
    :rtype: None
    """
    fake = FakeRuntime(("alpha",), (LOADED,))
    runner = RecordingRunner()
    use_recover(monkeypatch, fake, runner)
    result = RUNNER.invoke(app, ["runtime", "recover", "--yes"])
    assert result.exit_code == 0, result.output
    assert fake.running() == []
    assert len(runner.calls) == 1


def test_recover_asks_and_runs_on_yes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    On a terminal, answering yes runs it.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 and one recreate.
    :rtype: None
    """
    runner = RecordingRunner()
    use_recover(monkeypatch, FakeRuntime(("alpha",), (LOADED,)), runner)
    monkeypatch.setattr(runtime_module, "stdin_is_tty", lambda: True)
    result = RUNNER.invoke(app, ["runtime", "recover"], input="y\n")
    assert result.exit_code == 0, result.output
    assert len(runner.calls) == 1


def test_recover_does_nothing_on_no(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    On a terminal, answering no changes nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, the model still loaded, no docker
        call and "nothing was changed" said.
    :rtype: None
    """
    fake = FakeRuntime(("alpha",), (LOADED,))
    runner = RecordingRunner()
    use_recover(monkeypatch, fake, runner)
    monkeypatch.setattr(runtime_module, "stdin_is_tty", lambda: True)
    result = RUNNER.invoke(app, ["runtime", "recover"], input="n\n")
    assert result.exit_code == 0, result.output
    assert "nothing was changed" in result.output.splitlines()
    assert runtime_module.CONFIRM_QUESTION in result.output
    assert len(fake.running()) == 1
    assert runner.calls == []


def test_recover_without_terminal_or_yes_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No terminal and no `--yes` is an error and changes nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, "--yes" in the message, the model
        still loaded and no docker call.
    :rtype: None
    """
    fake = FakeRuntime(("alpha",), (LOADED,))
    runner = RecordingRunner()
    use_recover(monkeypatch, fake, runner)
    monkeypatch.setattr(runtime_module, "stdin_is_tty", lambda: False)
    result = RUNNER.invoke(app, ["runtime", "recover"])
    assert result.exit_code == 1
    assert NO_TERMINAL in " ".join(result.output.split())
    assert len(fake.running()) == 1
    assert runner.calls == []


def test_recover_failure_exits_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A failed recreate is `error: ...` with exit 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and "error:" in the output.
    :rtype: None
    """
    runner = RecordingRunner(exit_code=1)
    use_recover(monkeypatch, FakeRuntime(("alpha",), ()), runner)
    result = RUNNER.invoke(app, ["runtime", "recover", "--yes"])
    assert result.exit_code == 1
    assert "error:" in result.output


def test_recover_empty_answer_declines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Pressing enter on the question is a no.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, no docker call and the model
        still loaded.
    :rtype: None
    """
    fake = FakeRuntime(("alpha",), (LOADED,))
    runner = RecordingRunner()
    use_recover(monkeypatch, fake, runner)
    monkeypatch.setattr(runtime_module, "stdin_is_tty", lambda: True)
    result = RUNNER.invoke(app, ["runtime", "recover"], input="\n")
    assert result.exit_code == 0, result.output
    assert runner.calls == []
    assert len(fake.running()) == 1
