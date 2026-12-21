"""Tests for `crisol model apply`.

They run on real files in a temporary directory. The docker command that
validates the generated config and the runtime are replaced by fakes, so
nothing touches docker, llama-swap or the network.

The file is ordered constants, classes, functions, then tests.
"""

import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from crisol.domain.models import RunningModel
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.exec_result import ExecResult
from crisol.infrastructure.fakes.runtime import FakeRuntime
from tests.unit.bootstrap_support import patch_bootstrap
from tests.unit.entrypoints.cli.docker_support import Docker

RUNNER = CliRunner()
BASE_ID = "qwen3-8b-q4_k_m"
OLD_CONFIG = "old: config\n"
APPLY = ["model", "apply"]
MODELS = """\
# Keep this comment.
shared:
  base: llama-server --port ${PORT}
  ttl: 900
models:
  - alias: qwen3-8b-q4_k_m
    id: qwen3-8b-q4_k_m
    file: Qwen3-8B-Q4_K_M.gguf
    roles: [chat]
    context_length: 16384
    presets:
      long:
        context_length: 32768
"""


class Project:
    """
    The files of a pretend checkout.

    :ivar Path models: The models file.
    :ivar Path config: The llama-swap config file.
    """

    def __init__(self, root: Path) -> None:
        """
        Create the files.

        :param Path root: An empty directory.
        :returns: Nothing.
        :rtype: None
        """
        self.models = root / "models.yaml"
        self.config = root / "llama-swap.yaml"
        self.models.write_text(MODELS)
        self.config.write_text(OLD_CONFIG)

    def config_models(self) -> dict[str, dict[str, Any]]:
        """
        Read the `models` of the written config.

        :returns: Runtime id to entry.
        :rtype: dict[str, dict[str, Any]]
        """
        loaded = yaml.safe_load(self.config.read_text())
        assert isinstance(loaded, dict)
        return dict(loaded["models"])


def use_docker(monkeypatch: pytest.MonkeyPatch, mode: str) -> Docker:
    """
    Replace the docker runner.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str mode: How docker behaves.
    :returns: The runner, to inspect what it received.
    :rtype: Docker
    """
    docker = Docker(mode)
    patch_bootstrap(monkeypatch, "run_captured", docker)
    return docker


def use_runtime(
    monkeypatch: pytest.MonkeyPatch,
    running: Sequence[str] = (),
    reachable: bool = True,
) -> None:
    """
    Replace the runtime the command builds.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Sequence[str] running: The loaded ids.
    :param bool reachable: False plays llama-swap being down.
    :returns: Nothing.
    :rtype: None
    """
    loaded = [RunningModel(name, "ready", None) for name in running]
    fake = FakeRuntime(available=running, running=loaded, reachable=reachable)
    patch_bootstrap(monkeypatch, "build_runtime", lambda _s: fake)


@pytest.fixture
def project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Project:
    """
    Point the settings at temporary files; nothing loaded, no container.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The files; docker is "stopped" until a test changes it.
    :rtype: Project
    """
    made = Project(tmp_path)
    (tmp_path / "none.yaml").write_text("{}\n")
    monkeypatch.setenv("CRISOL_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(made.models))
    monkeypatch.setenv("CRISOL_LLAMA_SWAP_CONFIG", str(made.config))
    use_docker(monkeypatch, "stopped")
    use_runtime(monkeypatch)
    return made


def test_apply_generates_the_config_from_models_yaml(
    project: Project,
) -> None:
    """
    The config gets one entry per model and preset, and models.yaml stays.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, the base and its preset in the
        config, models.yaml byte for byte as before, and the reload hint
        without the unload sentence (nothing was loaded).
    :rtype: None
    """
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 0, result.output
    config = project.config_models()
    assert list(config) == [BASE_ID, f"{BASE_ID}:long"]
    assert "--ctx-size 32768" in config[f"{BASE_ID}:long"]["cmd"]
    assert project.models.read_text() == MODELS
    assert "reloads it within about 2 seconds" in result.output
    assert "unloads" not in result.output
    assert "crisol ui start" in result.output


def test_apply_without_docker_writes_and_says_not_validated(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    No docker is not a failure; the output says it was not validated.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, the NOT validated line and the
        new config on disk.
    :rtype: None
    """
    use_docker(monkeypatch, "absent")
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 0, result.output
    assert "NOT validated" in result.output
    assert BASE_ID in project.config_models()


def test_a_running_container_validates_the_candidate(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The candidate config goes to `llama-swap -validate` on stdin.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means it was validated and reported as such.
    :rtype: None
    """
    docker = use_docker(monkeypatch, "valid")
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 0, result.output
    assert docker.stdin == [project.config.read_text()]
    assert "(validated with llama-swap)" in result.output
    assert "NOT" not in result.output


def test_a_config_llama_swap_rejects_changes_nothing(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    When validation fails, the config stays as it was and exit is 1.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, the message and the old config.
    :rtype: None
    """
    use_docker(monkeypatch, "invalid")
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 1
    assert "bad config line 3" in result.output
    assert project.config.read_text() == OLD_CONFIG


def test_a_failed_docker_timeout_is_not_a_pass(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A validate command that hangs is a failure, not "validated".

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1 and the old config.
    :rtype: None
    """

    def hang(argv: Sequence[str], stdin: str) -> ExecResult:
        del stdin
        if "-validate" in argv:
            raise subprocess.TimeoutExpired(list(argv), 1)
        return ExecResult(0, "abc\n")

    patch_bootstrap(monkeypatch, "run_captured", hang)
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 1
    assert "timed out" in result.output
    assert project.config.read_text() == OLD_CONFIG


def test_a_second_apply_says_already_up_to_date(project: Project) -> None:
    """
    An unchanged config is not rewritten; it only gives the migration note.

    :param Project project: The temporary files.
    :returns: None; a pass means exit 0, "already up to date", the one-time
        migration note and the same modification time.
    :rtype: None
    """
    RUNNER.invoke(app, APPLY)
    before = project.config.stat().st_mtime_ns
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 0, result.output
    assert "already up to date" in result.output
    assert "started before this change" in result.output
    assert "wrote " not in result.output
    assert project.config.stat().st_mtime_ns == before


def test_a_running_model_is_asked_about_and_no_stops_the_write(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Answering no (or just Enter) exits 1 and leaves the config alone.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 1, the question naming the model and
        the old config.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[BASE_ID])
    for answer in ("n\n", "\n"):
        result = RUNNER.invoke(app, APPLY, input=answer)
        assert result.exit_code == 1, result.output
        assert f"this unloads {BASE_ID}; continue? [y/N]" in result.output
        assert project.config.read_text() == OLD_CONFIG


def test_answering_yes_writes_the_config(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Answering y goes ahead.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 and the new config.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[BASE_ID])
    result = RUNNER.invoke(app, APPLY, input="y\n")
    assert result.exit_code == 0, result.output
    assert BASE_ID in project.config_models()


def test_yes_skips_the_question(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `--yes` writes with no prompt even with a model running.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, no question and the new config.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[BASE_ID])
    result = RUNNER.invoke(app, [*APPLY, "--yes"])
    assert result.exit_code == 0, result.output
    assert "continue?" not in result.output
    assert BASE_ID in project.config_models()


def test_an_unreachable_llama_swap_asks_and_yes_skips(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    When llama-swap cannot be asked, the user is asked; `--yes` skips it.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means the prompt says it could not check, no
        stops the write, and `--yes` writes without a prompt.
    :rtype: None
    """
    use_runtime(monkeypatch, reachable=False)
    declined = RUNNER.invoke(app, APPLY, input="n\n")
    assert declined.exit_code == 1
    assert "could not check which model is loaded" in declined.output
    assert project.config.read_text() == OLD_CONFIG
    forced = RUNNER.invoke(app, [*APPLY, "--yes"])
    assert forced.exit_code == 0, forced.output
    assert "continue?" not in forced.output
    assert BASE_ID in project.config_models()


@pytest.mark.usefixtures("project")
def test_an_up_to_date_config_does_not_ask_even_with_a_model_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No change means no unload, so no question.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0 with no prompt on the second run.
    :rtype: None
    """
    RUNNER.invoke(app, APPLY)
    use_runtime(monkeypatch, running=[BASE_ID])
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 0, result.output
    assert "continue?" not in result.output
    assert "already up to date" in result.output


def test_a_models_file_without_a_launch_macro_cannot_generate(
    project: Project,
) -> None:
    """
    No `shared.base` means no config; nothing is written and exit is 1.

    :param Project project: The temporary files.
    :returns: None; a pass means the message names `shared.base`.
    :rtype: None
    """
    project.models.write_text(
        MODELS.replace(
            "shared:\n  base: llama-server --port ${PORT}\n", ""
        ).replace("  ttl: 900\n", "")
    )
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 1
    assert "shared.base" in result.output
    assert project.config.read_text() == OLD_CONFIG


def test_a_missing_models_file_is_an_error(
    project: Project, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    No models file is reported with its path, and the config stays.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: The temporary directory.
    :returns: None; a pass means exit 1 and the path in the output.
    :rtype: None
    """
    missing = tmp_path / "nope.yaml"
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(missing))
    result = RUNNER.invoke(app, APPLY)
    assert result.exit_code == 1
    assert str(missing) in result.output
    assert project.config.read_text() == OLD_CONFIG


def test_the_short_yes_flag_skips_the_question(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `-y` is the same as `--yes`.

    :param Project project: The temporary files.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means exit 0, no prompt and the new config with
        a model running.
    :rtype: None
    """
    use_runtime(monkeypatch, running=[BASE_ID])
    result = RUNNER.invoke(app, [*APPLY, "-y"])
    assert result.exit_code == 0, result.output
    assert "continue?" not in result.output
    assert BASE_ID in project.config_models()
