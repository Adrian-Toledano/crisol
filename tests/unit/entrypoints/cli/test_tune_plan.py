"""Tests for `crisol tune plan`.

They drive `show_plan` with a hand-made `TuneTools`; no adapter, file or
GPU is involved. The command callback that builds the real tools belongs
to the integration piece.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest
import typer
from typer.testing import CliRunner

from crisol.application.tuning.tools import (
    PlanReport,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning_runs import (
    AliasGroup,
    DesignPlan,
    PlannedRun,
    RunKind,
)
from crisol.entrypoints.cli.tune_plan import (
    minutes_text,
    plan_lines,
    show_plan,
)
from tests.unit.application.tuning.tool_support import unavailable_tools

RUNNER = CliRunner()
FILE = Path("experiment.yaml")


def planned(order: int, block: int, kind: RunKind) -> PlannedRun:
    """
    Build one planned run of a two-factor design.

    :param int order: The run order.
    :param int block: The block.
    :param RunKind kind: What the run is for.
    :returns: The run.
    :rtype: PlannedRun
    """
    return PlannedRun(
        order=order,
        block=block,
        std_order=order,
        kind=kind,
        replicate=1,
        coded=(-1.0, 1.0),
    )


def make_report(**changes: object) -> PlanReport:
    """
    Build a plan report: 2 blocks, 3 runs, one aliased pair.

    :param object changes: Fields to replace.
    :returns: The report.
    :rtype: PlanReport
    """
    plan = DesignPlan(
        factor_names=("ctx", "kv"),
        runs=(
            planned(1, 1, RunKind.CORNER),
            planned(2, 1, RunKind.CENTER),
            planned(3, 2, RunKind.BASELINE),
        ),
        blocks=2,
        resolution=3,
        aliases=(
            AliasGroup("ctx", ("kv*batch",)),
            AliasGroup("kv", ()),
        ),
    )
    report = PlanReport(
        experiment="ctx-kv",
        model="alpha-q8_0",
        plan=plan,
        runs_done=1,
        minutes_estimate=85.0,
        invalid_corners=(),
        warnings=(),
        leftover_preset=None,
        results_dir=Path("/results/ctx-kv-abc12345"),
    )
    return replace(report, **changes)  # type: ignore[arg-type]


def tools_for(report: PlanReport) -> TuneTools:
    """
    Build tools whose `plan` returns a fixed report.

    :param PlanReport report: What `plan` returns.
    :returns: The tools; every other tool refuses.
    :rtype: TuneTools
    """
    return replace(unavailable_tools(), plan=lambda _path: report)


def refusing_tools(message: str) -> TuneTools:
    """
    Build tools whose `plan` raises `TuneError`.

    :param str message: The error message.
    :returns: The tools.
    :rtype: TuneTools
    """

    def fail(_path: Path) -> PlanReport:
        """
        Raise the error.

        :param Path _path: Ignored.
        :returns: Never.
        :rtype: PlanReport
        :raises TuneError: Always.
        """
        raise TuneError(message)

    return replace(unavailable_tools(), plan=fail)


def run_plan(tools: TuneTools) -> tuple[int, str, str]:
    """
    Run `show_plan` inside a one-command app.

    :param TuneTools tools: The tools to use.
    :returns: Exit code, standard output and standard error.
    :rtype: tuple[int, str, str]
    """
    app = typer.Typer()

    @app.command()
    def plan() -> None:
        """
        Call `show_plan`.

        :returns: Nothing.
        :rtype: None
        """
        show_plan(tools, FILE)

    result = RUNNER.invoke(app, [])
    return result.exit_code, result.stdout, result.stderr


def test_plan_prints_name_model_runs_blocks_and_resolution() -> None:
    """
    The header names the experiment, model, run and block counts.

    :returns: None. A pass means the facts are printed.
    :rtype: None
    """
    code, out, _ = run_plan(tools_for(make_report()))
    assert code == 0
    assert "ctx-kv" in out
    assert "alpha-q8_0" in out
    assert "3 runs in 2 blocks" in out
    assert "resolution III" in out


def test_plan_says_full_design_when_there_is_no_resolution() -> None:
    """
    A design without a resolution is called full.

    :returns: None. A pass means "full design" is printed.
    :rtype: None
    """
    plan = replace(make_report().plan, resolution=None, aliases=())
    _, out, _ = run_plan(tools_for(make_report(plan=plan)))
    assert "full design" in out
    assert "aliased" not in out


def test_plan_lists_runs_of_each_block_by_kind() -> None:
    """
    Each block line gives its run count and kinds.

    :returns: None. A pass means block 1 and 2 lines are right.
    :rtype: None
    """
    _, out, _ = run_plan(tools_for(make_report()))
    assert "block 1: 2 runs (1 corner, 1 center)" in out
    assert "block 2: 1 run (1 baseline)" in out


def test_plan_lists_only_aliased_effects() -> None:
    """
    An effect mixed with others is listed; a clean one is not.

    :returns: None. A pass means only the aliased pair appears.
    :rtype: None
    """
    _, out, _ = run_plan(tools_for(make_report()))
    assert "ctx = kv*batch" in out
    assert "kv =" not in out


def test_plan_prints_time_estimate_and_progress() -> None:
    """
    The estimate is in hours and minutes, with the runs already done.

    :returns: None. A pass means both lines are printed.
    :rtype: None
    """
    _, out, _ = run_plan(tools_for(make_report()))
    assert "1 h 25 min" in out
    assert "1 of 3 runs done" in out
    assert "/results/ctx-kv-abc12345" in out


def test_plan_short_estimate_has_no_hours() -> None:
    """
    An estimate under an hour is written in minutes only.

    :returns: None. A pass means "40 min" and no "h".
    :rtype: None
    """
    _, out, _ = run_plan(tools_for(make_report(minutes_estimate=40.0)))
    assert "40 min" in out
    assert " h " not in out


def test_plan_prints_invalid_corners_warnings_and_leftover() -> None:
    """
    Invalid corners, warnings and a leftover preset are each printed.

    :returns: None. A pass means all three texts appear.
    :rtype: None
    """
    report = make_report(
        invalid_corners=("run 4: ubatch above batch",),
        warnings=("threads has no effect with all layers on the GPU",),
        leftover_preset="alpha-q8_0:tune-scratch",
    )
    _, out, _ = run_plan(tools_for(report))
    assert "run 4: ubatch above batch" in out
    assert "threads has no effect" in out
    assert "alpha-q8_0:tune-scratch" in out


def test_plan_stays_quiet_about_what_is_absent() -> None:
    """
    Without invalid corners, warnings or a leftover, nothing is said.

    :returns: None. A pass means none of the section words appear.
    :rtype: None
    """
    _, out, _ = run_plan(tools_for(make_report()))
    assert "invalid" not in out
    assert "warning" not in out
    assert "leftover" not in out


def test_plan_refuses_an_invalid_file_and_names_the_field() -> None:
    """
    A TuneError becomes `error: <message>` on standard error, code 1.

    :returns: None. A pass means exit code 1, the message on stderr and
        nothing on stdout.
    :rtype: None
    """
    message = "experiment.yaml: factors[1].low: must be below high"
    code, out, err = run_plan(refusing_tools(message))
    assert code == 1
    assert f"error: {message}" in err
    assert out == ""


def test_plan_passes_the_file_path_to_the_tool() -> None:
    """
    The tool receives the path the command was given.

    :returns: None. A pass means the recorded path equals FILE.
    :rtype: None
    """
    seen: list[Path] = []

    def record(path: Path) -> PlanReport:
        """
        Record the path and return a report.

        :param Path path: The path.
        :returns: A report.
        :rtype: PlanReport
        """
        seen.append(path)
        return make_report()

    run_plan(replace(unavailable_tools(), plan=record))
    assert seen == [FILE]


@pytest.mark.parametrize("minutes", [0.4, 59.6])
def test_plan_rounds_estimate_to_whole_minutes(minutes: float) -> None:
    """
    The estimate never shows decimals and never says "60 min".

    :param float minutes: The estimate.
    :returns: None. A pass means the text has no decimal point.
    :rtype: None
    """
    _, out, _ = run_plan(tools_for(make_report(minutes_estimate=minutes)))
    assert "60 min" not in out
    assert "." not in out.split("estimate")[1].splitlines()[0]


@pytest.mark.parametrize(
    ("minutes", "text"),
    [
        (0.5, "0 min"),
        (0.6, "1 min"),
        (59.5, "1 h 0 min"),
        (89.6, "1 h 30 min"),
    ],
)
def test_minutes_text_rounds_to_the_nearest_minute(
    minutes: float, text: str
) -> None:
    """
    The estimate is rounded, not truncated, and hours carry over.

    :param float minutes: The estimate.
    :param str text: The expected text.
    :returns: None. A pass means 0.6 gives "1 min" (not 0), 59.5 carries
        into "1 h 0 min" (not "59 min") and 89.6 gives "1 h 30 min".
    :rtype: None
    """
    assert minutes_text(minutes) == text


@pytest.mark.parametrize(
    ("resolution", "text"),
    [(3, "resolution III"), (4, "resolution IV"), (5, "resolution V")],
)
def test_plan_names_each_resolution(resolution: int, text: str) -> None:
    """
    The resolution is written in Roman numerals.

    :param int resolution: The design resolution.
    :param str text: The expected words.
    :returns: None. A pass means the header line ends with the text.
    :rtype: None
    """
    plan = replace(make_report().plan, resolution=resolution)
    lines = plan_lines(make_report(plan=plan))
    assert lines[1] == f"3 runs in 2 blocks, {text}"


def test_plan_joins_several_aliased_labels_with_equals() -> None:
    """
    An effect mixed with two others lists all three.

    :returns: None. A pass means the line reads "A = B = C".
    :rtype: None
    """
    aliases = (AliasGroup("A", ("B", "C")),)
    plan = replace(make_report().plan, aliases=aliases)
    lines = plan_lines(make_report(plan=plan))
    assert "  A = B = C" in lines
