"""Tests that pin the exact words of the `crisol tune` messages.

A person reads these lines to decide what to run next, so each test states
the whole line, not a fragment. The tools are hand-made; no model, GPU or
file is involved.

The file is ordered constants, functions, then tests.
"""

import io
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
import typer
from rich.console import Console

from crisol.application.tuning.tools import (
    ApplyPreview,
    ApplyResult,
    ConfirmReport,
    GuardOutcome,
    NoiseReport,
    ProgressFn,
    ResponseAnalysis,
    RunEstimate,
    TuneError,
    TuneTools,
)
from crisol.domain.tuning import RunSetting
from crisol.domain.tuning_runs import (
    ConfirmVerdict,
    FittedModel,
    Repeatability,
)
from crisol.entrypoints.cli import (
    tune_apply,
    tune_choose,
    tune_confirm,
    tune_noise,
    tune_plan,
    tune_report,
    tune_run,
)
from tests.unit.application.tuning.tool_support import unavailable_tools
from tests.unit.entrypoints.cli.test_tune_choose import (
    best_choice,
    run_choose,
)
from tests.unit.entrypoints.cli.test_tune_choose import (
    report_of as choose_report,
)
from tests.unit.entrypoints.cli.test_tune_plan import make_report
from tests.unit.entrypoints.cli.test_tune_report import (
    analysis,
    run_report,
    with_residuals,
)
from tests.unit.entrypoints.cli.test_tune_report import (
    report_of as analysis_report,
)
from tests.unit.entrypoints.cli.test_tune_run import (
    Calls,
    make_record,
    make_tools,
)

FILE = Path("experiment.yaml")
LINE_PRINTERS: list[Callable[[Console, str], None]] = [
    tune_run.say,
    tune_choose.print_line,
    tune_report.print_line,
]
EXPERIMENT = Path("exp.yaml")


def terminal_console() -> tuple[Console, io.StringIO]:
    """
    Build a narrow console that behaves like a color terminal.

    :returns: The console and the buffer it writes to.
    :rtype: tuple[Console, io.StringIO]
    """
    buffer = io.StringIO()
    console = Console(
        file=buffer, width=30, force_terminal=True, color_system="standard"
    )
    return console, buffer


@pytest.mark.parametrize("printer", LINE_PRINTERS)
def test_a_line_is_printed_plain_and_whole(
    printer: Callable[[Console, str], None],
) -> None:
    """
    Print text as it is: no markup, no colors, no wrapping.

    :param Callable[[Console, str], None] printer: A line printer.
    :returns: None. A pass means markup-like text, numbers and a long
        line all come out unchanged on one line.
    :rtype: None
    """
    console, buffer = terminal_console()
    printer(console, "[bold]x[/bold] 12 True 'a'")
    long = "word " * 20
    printer(console, long)
    assert buffer.getvalue() == f"[bold]x[/bold] 12 True 'a'\n{long}\n"


def test_choose_prints_every_line_of_a_best_point() -> None:
    """
    Print the whole conclusion with its table and closing hint.

    :returns: None. A pass means the output is exactly the expected text.
    :rtype: None
    """
    assert run_choose(choose_report()) == (
        "Experiment ctx-kv-batch.\n"
        "Baseline (measured): gen_tps 100.00, vram_mb 7500.00.\n"
        "Result: best point predicted.\n"
        "Predicted gain over the baseline: +20.00 (noise bar 2.50).\n"
        "Setting: --cache-type-k q8_0, --batch-size 512; context 8192.\n"
        "  gen_tps: 120.00 (115.00 to 125.00)\n"
        "  vram_mb: 7000.00 (6900.00 to 7100.00)\n"
        "Warning: best point sits on the edge of the range\n"
        "\n"
        "Pareto listing (measured, not modeled)\n"
        "point   runs   gen_tps       vram_mb   limits                      \n"
        "+1 -1      3    118.00   unavailable   within limits, best measured\n"
        "-1 -1      3     95.00   unavailable   outside limits              \n"
        "\n"
        "A short run is a hint, not proof: run `crisol tune confirm` to "
        "check the best point before applying it.\n"
    )


def test_choose_says_a_point_is_tight_and_a_setting_is_empty() -> None:
    """
    Name a tight point and a setting with no flags and no context.

    :returns: None. A pass means the exact result and setting lines.
    :rtype: None
    """
    report = replace(
        choose_report(best_choice(tight=True)), setting=RunSetting(())
    )
    lines = run_choose(report).splitlines()
    assert (
        "Result: best point predicted (tight: an interval crosses a "
        "limit)." in lines
    )
    assert "Setting: no flags changed; context the model's own." in lines
    plain = run_choose(choose_report()).splitlines()
    assert "Result: best point predicted." in plain


def test_choose_without_points_says_none_are_measured() -> None:
    """
    Explain an empty Pareto listing.

    :returns: None. A pass means the heading and the explanation lines.
    :rtype: None
    """
    report = replace(choose_report(), pareto=(), best_measured=None)
    lines = run_choose(report).splitlines()
    start = lines.index("Pareto listing (measured, not modeled)")
    assert lines[start + 1] == "  none: no point has been measured yet"
    assert lines[start - 1] == ""
    assert lines[start + 2] == ""


def test_choose_error_is_printed_once_on_standard_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Show the message of a failed choice.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means exit code 1 and the exact message.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        run_choose(TuneError("no runs yet"))
    assert capsys.readouterr().err == "error: no runs yet\n"


def test_report_prints_the_whole_effects_text() -> None:
    """
    Print the report of one response, line by line.

    :returns: None. A pass means the heading, both tables, the curvature
        and residual lines and the closing hint are exactly as expected.
    :rtype: None
    """
    out = run_report(analysis_report(with_residuals(analysis(), False)))
    lines = out.splitlines()
    assert lines[0] == "Experiment ctx-kv-batch: resolution IV, 12 runs used."
    assert lines[1:4] == ["", "gen_tps", "Main effects"]
    assert lines[4].split() == [
        "term",
        "effect",
        "t",
        "status",
        "mixed",
        "with",
    ]
    assert "Interactions" in lines
    assert "Curvature: not tested (no center points)." in lines
    assert (
        "Residuals against run order: slope +0.25 per run, no drift." in lines
    )
    assert lines[-2] == ""
    assert lines[-1] == (
        "A short run is a hint, not proof: confirm the best point with "
        "`crisol tune confirm` before applying it."
    )


def test_report_words_for_drift_and_missing_residuals() -> None:
    """
    Say "drift detected" for a trend and the few-runs line for none.

    :returns: None. A pass means each exact line is present.
    :rtype: None
    """
    drifting = run_report(analysis_report(with_residuals(analysis(), True)))
    assert (
        "Residuals against run order: slope +0.25 per run, drift detected."
        in drifting.splitlines()
    )
    bare = run_report(analysis_report(analysis()))
    assert (
        "Residuals against run order: too few runs to show."
        in bare.splitlines()
    )


def test_report_header_names_a_full_design_and_unknown_resolutions() -> None:
    """
    Name a design without aliasing, and show "?" for an odd resolution.

    :returns: None. A pass means "full design" for none and "resolution ?"
        above the Roman table.
    :rtype: None
    """
    base = analysis_report(analysis())
    full = tune_report.header_text(replace(base, resolution=None))
    odd = tune_report.header_text(replace(base, resolution=9))
    assert full == "Experiment ctx-kv-batch: full design, 12 runs used."
    assert odd == "Experiment ctx-kv-batch: resolution ?, 12 runs used."


def test_report_prints_a_dash_for_an_empty_table() -> None:
    """
    Fill a table that has no rows with a dash line.

    :returns: None. A pass means the section titles and "  -" appear.
    :rtype: None
    """
    model = FittedModel("gen_tps", (), 1.0, 3, 2, 12, 0.8)
    empty = ResponseAnalysis(model=model, curvature=None, residuals=None)
    lines = run_report(analysis_report(empty)).splitlines()
    start = lines.index("Main effects")
    assert lines[start : start + 3] == ["Main effects", "  -", "Interactions"]
    assert lines[start + 3] == "  -"


def test_plan_prints_the_whole_plan_with_every_section() -> None:
    """
    Write each block, alias, warning and leftover line.

    :returns: None. A pass means the lines are exactly as expected.
    :rtype: None
    """
    report = make_report(
        invalid_corners=("ctx high with kv q4_0",),
        warnings=("few runs",),
        leftover_preset="alpha-q8_0:tune",
    )
    assert tune_plan.plan_lines(report) == [
        "experiment ctx-kv on alpha-q8_0",
        "3 runs in 2 blocks, resolution III",
        "  block 1: 2 runs (1 corner, 1 center)",
        "  block 2: 1 run (1 baseline)",
        "aliased effects (cannot be told apart):",
        "  ctx = kv*batch",
        "invalid corners:",
        "  ctx high with kv q4_0",
        "warnings:",
        "  few runs",
        "leftover scratch preset from a crash: alpha-q8_0:tune "
        "(removed at the next run)",
        "estimated time: 1 h 25 min",
        "1 of 3 runs done",
        "results: /results/ctx-kv-abc12345",
    ]


def test_plan_names_a_full_design_and_a_high_resolution() -> None:
    """
    Say "full design" without a resolution, and the number above VIII.

    :returns: None. A pass means each wording.
    :rtype: None
    """
    plan = make_report().plan
    full = replace(plan, resolution=None)
    high = replace(plan, resolution=9)
    assert tune_plan.resolution_text(full) == "full design"
    assert tune_plan.resolution_text(high) == "resolution 9"
    assert tune_plan.resolution_text(plan) == "resolution III"


def test_the_block_lines_list_every_block_from_the_first() -> None:
    """
    List block 1 through the last block, and no block 0 or extra one.

    :returns: None. A pass means exactly two block lines.
    :rtype: None
    """
    lines = tune_plan.block_lines(make_report().plan)
    assert [line.split(":")[0] for line in lines] == [
        "  block 1",
        "  block 2",
    ]


def estimate() -> RunEstimate:
    """
    Build the estimate used by the question tests.

    :returns: Twelve runs in 20 minutes of block 1.
    :rtype: RunEstimate
    """
    return RunEstimate(12, 20.0, 1)


def test_run_without_a_terminal_names_the_way_out(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    Refuse to ask without a terminal, and say to add `--yes`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means exit code 1 and the exact message, with
        `yes` left at its default.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    console = Console(file=io.StringIO())
    with pytest.raises(typer.Exit):
        tune_run.run_command(console, make_tools(Calls()), EXPERIMENT)
    assert capsys.readouterr().err == (
        "error: this run asks first, but there is no terminal; add --yes "
        "to run it anyway.\n"
    )


def test_run_asks_run_it_and_says_nothing_was_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ask "Run it?" and report a refusal in plain words.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the question text and the last line.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)
    asked: list[str] = []

    def refuse(text: str, default: bool = True) -> bool:
        del default
        asked.append(text)
        return False

    monkeypatch.setattr(typer, "confirm", refuse)
    buffer = io.StringIO()
    tune_run.run_command(Console(file=buffer), make_tools(Calls()), EXPERIMENT)
    assert asked == ["Run it?"]
    assert buffer.getvalue().splitlines()[-1] == "nothing was run"


def test_run_says_when_a_block_has_nothing_left() -> None:
    """
    Name the empty block in plain words.

    :returns: None. A pass means the exact line.
    :rtype: None
    """
    tools = replace(
        make_tools(Calls()),
        estimate_run=lambda _path, _block: RunEstimate(0, 0.0, 1),
    )
    buffer = io.StringIO()
    tune_run.run_command(Console(file=buffer), tools, EXPERIMENT, yes=True)
    assert buffer.getvalue() == "nothing left to run in this block\n"


def test_run_prints_a_tool_error_on_standard_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Show the message of a failed run, not "None".

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means exit code 1 and the exact message.
    :rtype: None
    """

    def broken(path: Path, block: int | None) -> RunEstimate:
        del path, block
        raise TuneError("experiment file is invalid: factors")

    tools = replace(unavailable_tools(), estimate_run=broken)
    with pytest.raises(typer.Exit):
        tune_run.run_command(
            Console(file=io.StringIO()), tools, EXPERIMENT, yes=True
        )
    assert capsys.readouterr().err == (
        "error: experiment file is invalid: factors\n"
    )


def test_a_notice_without_a_block_leaves_the_block_out() -> None:
    """
    Say "runs" and not "of block" when the estimate has no block.

    :returns: None. A pass means the notice starts with the count and the
        time.
    :rtype: None
    """
    text = tune_run.run_notice(RunEstimate(5, 10.0, None), None)
    assert text.startswith("This will run 5 runs, about 10 minutes. The GPU")
    assert "of block" not in text


def test_a_run_line_lists_every_response_with_commas() -> None:
    """
    Separate the responses of a run with a comma and a space.

    :returns: None. A pass means two responses on one line.
    :rtype: None
    """
    record = replace(
        make_record(3), responses=(("gen_tps", 42.5), ("vram_mb", 7000.0))
    )
    assert tune_run.record_line(record) == (
        "  run 3 ok: gen_tps 42.5, vram_mb 7000"
    )


def noise_tools(seen: list[Path], estimate_runs: int) -> TuneTools:
    """
    Build noise tools that note the paths they get and report one run.

    :param list[Path] seen: Collects the paths of both calls.
    :param int estimate_runs: How many runs the estimate says are missing.
    :returns: The tools; the noise run shows one progress record.
    :rtype: TuneTools
    """

    def estimate_noise(path: Path) -> RunEstimate:
        seen.append(path)
        return RunEstimate(estimate_runs, 2.0, None)

    def run_noise(path: Path, on_progress: ProgressFn) -> NoiseReport:
        seen.append(path)
        on_progress(make_record(7))
        return NoiseReport(
            (Repeatability("gen_tps", 5, 40.0, 1.0, 2.5, 2.8),), 5
        )

    return replace(
        unavailable_tools(),
        estimate_noise=estimate_noise,
        run_noise=run_noise,
    )


def test_noise_asks_even_for_one_missing_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ask before a noise run of a single baseline, as before five.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the question was asked once, and no
        baseline ran after the answer no.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)
    asked: list[str] = []

    def refuse(text: str, default: bool = True) -> bool:
        del default
        asked.append(text)
        return False

    monkeypatch.setattr(typer, "confirm", refuse)
    seen: list[Path] = []
    buffer = io.StringIO()
    tools = noise_tools(seen, 1)
    tune_noise.noise_command(Console(file=buffer), tools, EXPERIMENT)
    assert asked == ["Run it?"]
    assert seen == [EXPERIMENT]
    assert "This will run the baseline 1 times" in buffer.getvalue()


def test_noise_hands_the_path_to_both_tools_and_shows_progress() -> None:
    """
    Give the experiment file to the estimate and to the run.

    :returns: None. A pass means both calls got the path, the progress
        line of the run is printed, and the closing sentence is exact.
    :rtype: None
    """
    seen: list[Path] = []
    buffer = io.StringIO()
    tools = noise_tools(seen, 5)
    tune_noise.noise_command(
        Console(file=buffer, width=200), tools, EXPERIMENT, yes=True
    )
    lines = buffer.getvalue().splitlines()
    assert seen == [EXPERIMENT, EXPERIMENT]
    assert "  run 7 ok: gen_tps 42.5" in lines
    assert lines[-1] == (
        "effects smaller than these cannot be told from noise; an "
        "unavailable response was not measured twice."
    )


def test_noise_without_yes_and_without_a_terminal_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Treat `yes` as false when it is not given.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit code 1 and no baseline ran.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    seen: list[Path] = []
    tools = noise_tools(seen, 5)
    with pytest.raises(typer.Exit):
        tune_noise.noise_command(
            Console(file=io.StringIO()), tools, EXPERIMENT
        )
    assert seen == [EXPERIMENT]


def test_noise_prints_a_tool_error_on_standard_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Show the message of a failed noise run, not "None".

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means exit code 1 and the exact message.
    :rtype: None
    """

    def broken(path: Path) -> RunEstimate:
        del path
        raise TuneError("experiment file is invalid: factors")

    tools = replace(unavailable_tools(), estimate_noise=broken)
    with pytest.raises(typer.Exit):
        tune_noise.noise_command(
            Console(file=io.StringIO()), tools, EXPERIMENT, yes=True
        )
    assert capsys.readouterr().err == (
        "error: experiment file is invalid: factors\n"
    )


def never(text: str) -> bool:
    """
    Fail the test if a question is asked.

    :param str text: The question.
    :returns: Never.
    :rtype: bool
    """
    raise AssertionError(f"asked {text}")


def test_confirm_without_a_terminal_names_the_way_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Refuse to ask without a terminal, and say to add `--yes`.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means exit code 1 and the exact message.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        tune_confirm.agreed(estimate(), False, never, lambda: False)
    assert capsys.readouterr().err == (
        "error: this confirmation would ask first, but there is no "
        "terminal; add --yes to run it anyway.\n"
    )


def test_confirm_asks_run_it_and_says_nothing_was_run(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Show the cost, ask "Run it?" and report a refusal.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means the exact notice, question and last line.
    :rtype: None
    """
    asked: list[str] = []

    def refuse(text: str) -> bool:
        asked.append(text)
        return False

    assert (
        tune_confirm.agreed(estimate(), False, refuse, lambda: True) is False
    )
    assert asked == ["Run it?"]
    assert capsys.readouterr().out == (
        "The confirmation runs 12 runs, about 20 minutes. The GPU must be "
        "free: close every other program that uses it, and do not use the "
        "models meanwhile.\n"
        "nothing was run\n"
    )


def test_the_confirm_question_defaults_to_no(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Ask on the terminal with "no" as the default answer.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `typer.confirm` got the question and
        `default=False`, and its answer is returned.
    :rtype: None
    """
    seen: list[tuple[str, bool]] = []

    def capture(text: str, default: bool = True) -> bool:
        seen.append((text, default))
        return True

    monkeypatch.setattr(typer, "confirm", capture)
    assert tune_confirm.ask_user("Go?") is True
    assert seen == [("Go?", False)]


def test_confirm_prints_its_verdict_words(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Say "confirmation passed" or "not passed" with the failures.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means the exact lines for both verdicts.
    :rtype: None
    """
    guard = GuardOutcome("ifeval", 20, 1, 2, 0.5, False)
    tune_confirm.print_report(
        ConfirmReport(ConfirmVerdict(True, ()), (), guard)
    )
    failed = ConfirmVerdict(False, ("too slow",))
    tune_confirm.print_report(ConfirmReport(failed, (), None))
    assert capsys.readouterr().out == (
        "confirmation passed\n"
        "quality guard ifeval: 20 items, 1 better, 2 worse, p 0.500: "
        "no loss\n"
        "not passed\n"
        "  - too slow\n"
    )


def preview() -> ApplyPreview:
    """
    Build a preview with one flag and a context.

    :returns: The preview.
    :rtype: ApplyPreview
    """
    return ApplyPreview("m:fast", RunSetting(("--x 1",), 4096), ("hash a",))


def test_apply_preview_lines_are_exact(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Print the preset, its flags, its context and its evidence.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means the exact lines.
    :rtype: None
    """
    tune_apply.print_preview(preview())
    assert capsys.readouterr().out == (
        "preset m:fast would carry:\n"
        "  flag: --x 1\n"
        "  context length: 4096\n"
        "evidence:\n"
        "  hash a\n"
    )


def test_apply_without_a_terminal_names_the_way_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Refuse to ask without a terminal, and say to add `--yes`.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means exit code 1 and the exact message.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        tune_apply.agreed(False, never, lambda: False)
    assert capsys.readouterr().err == (
        "error: this would ask before writing the preset, but there is no "
        "terminal; add --yes to write it anyway.\n"
    )


def test_apply_asks_to_write_and_says_nothing_was_written(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Ask "Write this preset?" and report a refusal.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means the exact question and last line.
    :rtype: None
    """
    asked: list[str] = []

    def refuse(text: str) -> bool:
        asked.append(text)
        return False

    assert tune_apply.agreed(False, refuse, lambda: True) is False
    assert asked == ["Write this preset?"]
    assert capsys.readouterr().out == "nothing was written\n"


def test_apply_ends_by_naming_the_next_command(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Tell the person how to make the new preset available.

    :param pytest.CaptureFixture[str] capsys: The capture fixture.
    :returns: None. A pass means the three closing lines are exact.
    :rtype: None
    """
    tools = replace(
        unavailable_tools(),
        apply_preview=lambda _path, _name: preview(),
        apply=lambda _path, _name: ApplyResult("m:fast", Path("applied.csv")),
    )
    tune_apply.apply_command(tools, EXPERIMENT, "fast", True)
    assert capsys.readouterr().out.splitlines()[-3:] == [
        "wrote the preset m:fast",
        "evidence recorded in applied.csv",
        "run `crisol model apply` to make it available",
    ]


def test_report_tables_are_aligned_exactly() -> None:
    """
    Align the effect tables: names left, numbers right, no outer frame.

    :returns: None. A pass means the table lines match character for
        character, including the padding between columns.
    :rtype: None
    """
    lines = run_report(analysis_report(analysis())).splitlines()
    assert lines[3:10] == [
        "Main effects",
        "term   effect     t   status        mixed with",
        "ctx     -6.00   5.0   kept          batch*kv  ",
        "kv      +8.50     -   below noise   -         ",
        "Interactions",
        "term     effect     t   status   mixed with",
        "ctx*kv    +3.00   5.0   kept     -         ",
    ]


def test_report_joins_several_aliases_with_a_comma() -> None:
    """
    Write the labels an effect is mixed with, separated by commas.

    :returns: None. A pass means "batch*kv, ubatch*kv" on one cell.
    :rtype: None
    """
    item = analysis()
    first = item.model.coefficients[2]
    mixed = replace(first, aliases=("batch*kv", "ubatch*kv"))
    cells = tune_report.effect_cells(mixed)
    assert cells[-1] == "batch*kv, ubatch*kv"
