"""Tests for the `crisol tune` group: registration and wiring.

The commands themselves are tested in `test_tune_*.py`; here the tools
are hand-made recorders, so the tests check that each subcommand passes
its arguments to the right tool and that setting errors end cleanly.

The file is ordered constants, functions, then tests.
"""

import re
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.tuning.tools import (
    ApplyPreview,
    ApplyResult,
    RunEstimate,
    TuneError,
    TuneTools,
    unavailable_tools,
)
from crisol.domain.tuning import RunSetting
from crisol.entrypoints.cli import tune
from crisol.entrypoints.cli.main import app

RUNNER = CliRunner()
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SUBCOMMANDS = ("plan", "noise", "run", "report", "choose", "confirm", "apply")
FILE = "experiment.yaml"


def install(monkeypatch: pytest.MonkeyPatch, tools: TuneTools) -> list[str]:
    """
    Make the group build the given tools.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param TuneTools tools: The tools to use.
    :returns: A list that records each time the tools were built.
    :rtype: list[str]
    """
    built: list[str] = []

    def build(_settings: object) -> TuneTools:
        built.append("built")
        return tools

    monkeypatch.setattr(tune, "build_tune_tools", build)
    return built


def test_the_group_lists_every_subcommand() -> None:
    """
    Show the seven subcommands in `crisol tune --help`.

    :returns: None. A pass means each name is listed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["tune", "--help"])
    text = ANSI.sub("", result.output)
    assert result.exit_code == 0
    for name in SUBCOMMANDS:
        assert name in text


def test_the_root_help_lists_the_tune_group() -> None:
    """
    Show the group in `crisol --help`.

    :returns: None. A pass means `tune` is listed.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["--help"])
    assert "tune" in ANSI.sub("", result.output)


def test_plan_passes_the_file_to_the_plan_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Call the plan tool with the file and show its error.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the tool's message reaches standard
        error with exit code 1.
    :rtype: None
    """
    seen: list[Path] = []

    def plan(path: Path) -> object:
        seen.append(path)
        raise TuneError("plan said no")

    install(monkeypatch, replace(unavailable_tools(), plan=plan))  # type: ignore[arg-type]
    result = RUNNER.invoke(app, ["tune", "plan", FILE])
    assert result.exit_code == 1
    assert seen == [Path(FILE)]
    assert "plan said no" in result.output


def test_run_passes_its_options(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Pass `--block` and `--max-minutes` to the run tools.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the estimate saw block 2 and, with
        nothing to run, the command stopped cleanly.
    :rtype: None
    """
    asked: list[int | None] = []

    def estimate(_path: Path, block: int | None) -> RunEstimate:
        asked.append(block)
        return RunEstimate(0, 0.0, block)

    tools = replace(unavailable_tools(), estimate_run=estimate)
    install(monkeypatch, tools)
    result = RUNNER.invoke(
        app, ["tune", "run", FILE, "--block", "2", "--max-minutes", "5"]
    )
    assert result.exit_code == 0
    assert asked == [2]


def test_apply_passes_the_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Pass `--name` and `--yes` to the apply tools.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the preview and the apply saw the name
        and the result is printed.
    :rtype: None
    """
    names: list[str] = []

    def preview(_path: Path, name: str) -> ApplyPreview:
        names.append(name)
        return ApplyPreview("m:fast", RunSetting(()), ())

    def apply(_path: Path, name: str) -> ApplyResult:
        names.append(name)
        return ApplyResult("m:fast", Path("applied.csv"))

    tools = replace(unavailable_tools(), apply_preview=preview, apply=apply)
    install(monkeypatch, tools)
    result = RUNNER.invoke(
        app, ["tune", "apply", FILE, "--name", "fast", "--yes"]
    )
    assert result.exit_code == 0
    assert names == ["fast", "fast"]
    assert "wrote the preset m:fast" in result.output


def test_apply_needs_a_name() -> None:
    """
    Refuse `tune apply` without `--name`.

    :returns: None. A pass means a usage error, not a crash.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["tune", "apply", FILE])
    assert result.exit_code == 2


def test_a_settings_error_ends_with_a_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Report an invalid settings file instead of a traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means exit code 1 and the file named.
    :rtype: None
    """
    broken = tmp_path / "config.yaml"
    broken.write_text("provider: [\n", encoding="utf-8")
    monkeypatch.setenv("CRISOL_CONFIG", str(broken))
    result = RUNNER.invoke(app, ["tune", "plan", FILE])
    assert result.exit_code == 1
    assert "config.yaml" in result.output
