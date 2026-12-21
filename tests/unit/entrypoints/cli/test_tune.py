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
    BlockResult,
    ConfirmReport,
    NoiseReport,
    RunEstimate,
    StopReason,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import ConfirmVerdict
from crisol.entrypoints.cli import tune, tune_apply, tune_confirm, tune_run
from crisol.entrypoints.cli.main import app
from tests.unit.application.tuning.tool_support import unavailable_tools
from tests.unit.entrypoints.cli.test_tune_report import analysis, report_of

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


class Spy:
    """
    What the group's tools were asked to do.

    :ivar list[Path] noise: The noise runs.
    :ivar list[tuple[Path, int | None, float | None]] blocks: The block
        runs.
    :ivar list[Path] confirms: The confirmations.
    :ivar list[tuple[Path, str]] applies: The applied presets.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.noise: list[Path] = []
        self.blocks: list[tuple[Path, int | None, float | None]] = []
        self.confirms: list[Path] = []
        self.applies: list[tuple[Path, str]] = []

    def total(self) -> int:
        """
        Count everything that was run or written.

        :returns: The number of calls to the doing tools.
        :rtype: int
        """
        return (
            len(self.noise)
            + len(self.blocks)
            + len(self.confirms)
            + len(self.applies)
        )


def spying_tools(spy: Spy) -> TuneTools:
    """
    Build tools that note what runs and that always have work to do.

    :param Spy spy: Collects the calls.
    :returns: The tools; `choose` always fails, so a command that is
        meant to print the report cannot be calling it.
    :rtype: TuneTools
    """

    def run_noise(path: Path, progress: object) -> NoiseReport:
        del progress
        spy.noise.append(path)
        return NoiseReport((), 5)

    def run_block(
        path: Path,
        block: int | None,
        max_minutes: float | None,
        progress: object,
    ) -> BlockResult:
        del progress
        spy.blocks.append((path, block, max_minutes))
        return BlockResult(block or 1, (), 0, StopReason.FINISHED)

    def confirm(path: Path, progress: object) -> ConfirmReport:
        del progress
        spy.confirms.append(path)
        return ConfirmReport(ConfirmVerdict(True, ()), (), None)

    def apply(path: Path, name: str) -> ApplyResult:
        spy.applies.append((path, name))
        return ApplyResult("m:fast", Path("applied.csv"))

    def refuse(path: Path) -> object:
        raise TuneError(f"wrong tool called for {path}")

    return replace(
        unavailable_tools(),
        estimate_noise=lambda _path: RunEstimate(5, 10.0, None),
        run_noise=run_noise,
        estimate_run=lambda _path, block: RunEstimate(3, 6.0, block),
        run_block=run_block,
        estimate_confirm=lambda _path: RunEstimate(4, 8.0, 3),
        confirm=confirm,
        apply_preview=lambda _path, _name: ApplyPreview(
            "m:fast", RunSetting(()), ()
        ),
        apply=apply,
        report=lambda _path: report_of(analysis()),
        choose=refuse,  # type: ignore[arg-type]
    )


def at_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Make every command think a person is at the keyboard.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing.
    :rtype: None
    """
    for module in (tune_run, tune_confirm, tune_apply):
        monkeypatch.setattr(module, "stdin_is_tty", lambda: True)


QUESTIONED = (
    ["noise", FILE],
    ["run", FILE],
    ["confirm", FILE],
    ["apply", FILE, "--name", "fast"],
)


@pytest.mark.parametrize("arguments", QUESTIONED)
def test_declining_the_question_runs_and_writes_nothing(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    """
    Do nothing when the person answers no to the question.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] arguments: The subcommand and its options.
    :returns: None. A pass means exit code 0, no tool that runs or writes
        was called, and the output says so.
    :rtype: None
    """
    spy = Spy()
    install(monkeypatch, spying_tools(spy))
    at_a_terminal(monkeypatch)
    result = RUNNER.invoke(app, ["tune", *arguments], input="n\n")
    assert result.exit_code == 0
    assert spy.total() == 0
    assert "nothing was" in result.output


@pytest.mark.parametrize("arguments", QUESTIONED)
def test_yes_runs_without_asking(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str]
) -> None:
    """
    Run at once when `--yes` is given.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] arguments: The subcommand and its options.
    :returns: None. A pass means exit code 0 and exactly one doing call.
    :rtype: None
    """
    spy = Spy()
    install(monkeypatch, spying_tools(spy))
    result = RUNNER.invoke(app, ["tune", *arguments, "--yes"])
    assert result.exit_code == 0, result.output
    assert spy.total() == 1


def test_run_hands_its_options_to_the_block_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Pass `--block` and `--max-minutes` through to the run.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the tool got block 2 and 5 minutes, and
        none when the options are left out.
    :rtype: None
    """
    spy = Spy()
    install(monkeypatch, spying_tools(spy))
    options = ["--yes", "--block", "2", "--max-minutes", "5"]
    RUNNER.invoke(app, ["tune", "run", FILE, *options])
    RUNNER.invoke(app, ["tune", "run", FILE, "--yes"])
    assert spy.blocks == [
        (Path(FILE), 2, 5.0),
        (Path(FILE), None, None),
    ]


@pytest.mark.parametrize(
    "options",
    [["--block", "0"], ["--max-minutes", "0"], ["--max-minutes", "0.05"]],
)
def test_run_rejects_a_block_or_a_budget_below_the_minimum(
    monkeypatch: pytest.MonkeyPatch, options: list[str]
) -> None:
    """
    Refuse a block number or a time budget that cannot be right.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] options: The bad option.
    :returns: None. A pass means a usage error and nothing was run.
    :rtype: None
    """
    spy = Spy()
    install(monkeypatch, spying_tools(spy))
    result = RUNNER.invoke(app, ["tune", "run", FILE, "--yes", *options])
    assert result.exit_code == 2
    assert spy.total() == 0


def test_run_accepts_the_smallest_block_and_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Take block 1 and a budget of 0.1 minutes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit code 0 and the values reach the tool.
    :rtype: None
    """
    spy = Spy()
    install(monkeypatch, spying_tools(spy))
    options = ["--yes", "--block", "1", "--max-minutes", "0.1"]
    result = RUNNER.invoke(app, ["tune", "run", FILE, *options])
    assert result.exit_code == 0
    assert spy.blocks == [(Path(FILE), 1, 0.1)]


def test_report_prints_the_report_and_choose_prints_the_choice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Wire each read-only command to its own tool.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `report` shows the experiment of the
        report, and `choose` reaches the choose tool.
    :rtype: None
    """
    install(monkeypatch, spying_tools(Spy()))
    shown = RUNNER.invoke(app, ["tune", "report", FILE])
    assert shown.exit_code == 0, shown.output
    assert "Experiment ctx-kv-batch" in shown.output
    chosen = RUNNER.invoke(app, ["tune", "choose", FILE])
    assert chosen.exit_code == 1
    assert "wrong tool called" in chosen.output
