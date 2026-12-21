"""Tests for the config check at the end of `crisol model list`.

They run on real files in a temporary directory, with the runtime and
docker replaced so nothing touches llama-swap or the network.

The file is ordered constants, functions, then tests.
"""

import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.runtime import FakeRuntime
from tests.unit.bootstrap_support import patch_bootstrap
from tests.unit.entrypoints.cli.docker_support import Docker, forbid_docker

RUNNER = CliRunner()
OLD_CONFIG = "old: config\n"
MODELS = """\
shared:
  base: llama-server --port ${PORT}
  ttl: 900
models:
  - alias: qwen3-8b-q4_k_m
    id: qwen3-8b-q4_k_m
    file: Qwen3-8B-Q4_K_M.gguf
    roles: [chat]
    context_length: 16384
"""


@pytest.fixture
def files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Path, Path]:
    """
    Point the settings at temporary files.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The models file and the config file; the config file does
        not exist yet.
    :rtype: tuple[Path, Path]
    """
    models = tmp_path / "models.yaml"
    config = tmp_path / "llama-swap.yaml"
    models.write_text(MODELS)
    (tmp_path / "gguf").mkdir()
    (tmp_path / "none.yaml").write_text("{}\n")
    monkeypatch.setenv("CRISOL_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("CRISOL_REGISTRY", "yaml")
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(models))
    monkeypatch.setenv("CRISOL_LLAMA_SWAP_CONFIG", str(config))
    monkeypatch.setenv("CRISOL_MODELS_DIR", str(tmp_path / "gguf"))
    patch_bootstrap(monkeypatch, "run_captured", forbid_docker)
    patch_bootstrap(
        monkeypatch, "build_runtime", lambda _s: FakeRuntime(available=[])
    )
    return models, config


def make_unreadable(config: Path, kind: str) -> None:
    """
    Make the config file impossible to read.

    :param Path config: The config path.
    :param str kind: `directory` or `no-permission`.
    :returns: Nothing.
    :rtype: None
    """
    if kind == "directory":
        config.mkdir()
        return
    if os.geteuid() == 0:
        pytest.skip("root can read any file")
    config.write_text(OLD_CONFIG)
    config.chmod(0)


def test_list_says_when_the_config_file_is_missing(
    files: tuple[Path, Path],
) -> None:
    """
    No llama-swap config on disk is reported, with what to run.

    :param tuple[Path, Path] files: The models file and the config file.
    :returns: None; a pass means exit 0, "missing" with the path and the
        apply command, and no file created.
    :rtype: None
    """
    _, config = files
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0, result.output
    assert f"llama-swap config {config} is missing" in result.output
    assert "crisol model apply" in result.output
    assert not config.exists()


def test_list_says_when_the_config_differs_from_the_generated_one(
    files: tuple[Path, Path],
) -> None:
    """
    A config that is not what the generator writes now is out of date.

    :param tuple[Path, Path] files: The models file and the config file.
    :returns: None; a pass means the out-of-date line, and the config file
        is untouched.
    :rtype: None
    """
    _, config = files
    config.write_text(OLD_CONFIG)
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0, result.output
    assert (
        "llama-swap config is out of date: run 'crisol model apply'"
        in result.output
    )
    assert config.read_text() == OLD_CONFIG


@pytest.mark.usefixtures("files")
def test_list_says_nothing_when_the_config_is_up_to_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    After `apply` the config matches, so `list` adds no line.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means no mention of the config, and the table
        is still printed.
    :rtype: None
    """
    patch_bootstrap(monkeypatch, "run_captured", Docker("absent"))
    applied = RUNNER.invoke(app, ["model", "apply"])
    assert applied.exit_code == 0, applied.output
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0, result.output
    assert "qwen3-8b-q4_k_m" in result.output
    assert "llama-swap config" not in result.output
    assert "apply" not in result.output


def test_a_config_that_cannot_be_checked_does_not_fail_the_list(
    files: tuple[Path, Path],
) -> None:
    """
    A registry the generator cannot use is reported, not a crash.

    :param tuple[Path, Path] files: The models file and the config file.
    :returns: None; a pass means exit 0, the table, and a line saying the
        config was not checked and why.
    :rtype: None
    """
    models, config = files
    config.write_text(OLD_CONFIG)
    models.write_text(
        MODELS.replace(
            "shared:\n  base: llama-server --port ${PORT}\n", "shared:\n"
        )
    )
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0, result.output
    assert "qwen3-8b-q4_k_m" in result.output
    assert "llama-swap config not checked" in result.output
    assert "shared.base" in result.output


@pytest.mark.parametrize("kind", ["directory", "no-permission"])
def test_an_unreadable_config_goes_to_stderr_and_keeps_the_table(
    files: tuple[Path, Path], kind: str
) -> None:
    """
    A config that cannot be read is "not checked", on standard error.

    :param tuple[Path, Path] files: The models file and the config file.
    :param str kind: How the file is unreadable.
    :returns: None; a pass means exit 0, the table on standard output, the
        "not checked" line only on standard error and no traceback.
    :rtype: None
    """
    _, config = files
    make_unreadable(config, kind)
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0, result.output
    assert "qwen3-8b-q4_k_m" in result.stdout
    assert "llama-swap config not checked" not in result.stdout
    assert "llama-swap config not checked" in result.stderr
    assert "Traceback" not in result.output
    assert result.exception is None


def test_list_puts_the_configured_default_model_first(
    files: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `default_model` from the settings leads the table with `(default)`.

    :param tuple[Path, Path] files: The models file and the config file.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means the second registered model is listed
        first and marked.
    :rtype: None
    """
    models, _ = files
    models.write_text(
        MODELS
        + "  - alias: other\n    id: other\n    file: o.gguf\n"
        + "    roles: [chat]\n    context_length: 4096\n"
    )
    monkeypatch.setenv("CRISOL_DEFAULT_MODEL", "other")
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0, result.output
    rows = result.output.splitlines()[1:3]
    assert [row.split()[0] for row in rows] == ["other", "qwen3-8b-q4_k_m"]
    assert "(default)" in rows[0]
