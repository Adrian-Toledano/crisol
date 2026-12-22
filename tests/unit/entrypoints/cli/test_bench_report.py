"""Tests for `crisol bench report`.

They run the command through Typer's `CliRunner` on CSV files written into
a temporary directory; the user's own bench file is never touched.

The file is ordered constants, functions, then tests.
"""

import shutil
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from crisol.application.bench.report import ReportRow
from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings
from crisol.entrypoints.cli.bench_report import (
    cells,
    gen_text,
    make_table,
    report_command,
)
from crisol.entrypoints.cli.main import app
from tests.unit.csv_support import append_results
from tests.unit.entrypoints.cli.cli_support import ANSI_ESCAPE

RUNNER = CliRunner()
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
OLD_FIXTURE = Path(__file__).parents[3] / "fixtures" / "bench_old_format.csv"
WIDE = {"COLUMNS": "400"}


def make_result(
    model: str = "alpha",
    preset: str = "",
    case: str = "long",
    gen: float = 20.0,
    minutes: int = 0,
    repeats: int = 3,
    spread: float | None = 2.0,
) -> BenchResult:
    """
    Build a result for the report tests.

    :param str model: The runtime id.
    :param str preset: The preset name.
    :param str case: The case name.
    :param float gen: Generation speed.
    :param int minutes: Minutes after a fixed time.
    :param int repeats: The repeat count.
    :param float | None spread: Generation spread in percent.
    :returns: The result.
    :rtype: BenchResult
    """
    timings = Timings(111.0, gen, timedelta(milliseconds=250))
    return BenchResult(
        model,
        case,
        timings,
        5000,
        "fp1",
        NOW + timedelta(minutes=minutes),
        think=False,
        preset=preset,
        repeats=repeats,
        gen_spread_pct=spread,
    )


def run_report(path: Path, *args: str) -> Result:
    """
    Run `crisol bench report --csv <path>` with a wide terminal.

    :param Path path: The CSV file.
    :param str args: Extra arguments.
    :returns: The result.
    :rtype: Result
    """
    command = ["bench", "report", "--csv", str(path), *args]
    return RUNNER.invoke(app, command, env=WIDE)


def plain(result: Result) -> str:
    """
    Take the output without colour codes.

    :param Result result: The result.
    :returns: The text.
    :rtype: str
    """
    return ANSI_ESCAPE.sub("", result.output)


def test_missing_file_prints_a_hint_and_exits_zero(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0 and a message naming the file.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    result = run_report(path)
    assert result.exit_code == 0
    assert "no bench results" in plain(result)
    assert not path.exists()


def test_header_only_file_prints_the_same_hint(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0 and the hint.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [])
    result = run_report(path)
    assert result.exit_code == 0
    assert "no bench results" in plain(result)


def test_table_lists_base_and_preset_with_differences(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means both rows and the +50.0% appear.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    base = make_result(gen=20.0)
    preset = make_result(
        model="alpha:fast", preset="fast", gen=30.0, minutes=1
    )
    append_results(path, [base, preset])
    result = run_report(path)
    text = plain(result)
    assert result.exit_code == 0
    assert "alpha" in text
    assert "fast" in text
    assert "+50.0%" in text


def test_default_table_fits_a_100_column_terminal(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means that at 100 columns nothing is cut with
        an ellipsis, the full model id and the base values show, and no
        line of the table is wider than the terminal.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    model = "qwen3-8b-q4_k_m"
    base = make_result(model=model, gen=20.0)
    preset = make_result(
        model=f"{model}:fast", preset="fast", gen=30.0, minutes=1
    )
    append_results(path, [base, preset])
    command = ["bench", "report", "--csv", str(path)]
    result = RUNNER.invoke(app, command, env={"COLUMNS": "100"})
    text = plain(result)
    assert result.exit_code == 0
    assert "\u2026" not in text
    assert f"{model}" in text
    assert "20.0" in text
    assert "+50.0%" in text
    assert "111.0" in text
    assert max(len(line) for line in text.splitlines()[:3]) <= 100


def test_wide_adds_the_identity_columns(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the fingerprint and the date show only
        with `--wide`.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    default = plain(run_report(path))
    wide = plain(run_report(path, "--wide"))
    assert "fp1" not in default
    assert "2026-12-19" not in default
    assert "fp1" in wide
    assert "2026-12-19" in wide
    assert "build" in wide
    assert "build" not in default


def test_prompt_speed_is_dash_for_the_short_case(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 111.0 appears for long only once.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result(case="long"), make_result(case="short")])
    text = plain(run_report(path))
    assert text.count("111.0") == 1


def test_noisy_row_gets_a_marker_and_footnote(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the marker and the word noisy appear.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result(repeats=1, spread=None)])
    text = plain(run_report(path))
    assert "noisy" in text
    assert "*" in text


def test_quiet_rows_have_no_footnote(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the word noisy is absent.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    assert "noisy" not in plain(run_report(path))


def test_all_flag_lists_every_run(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 21.0 shows only with --all.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(
        path, [make_result(gen=21.0), make_result(gen=22.0, minutes=5)]
    )
    assert "21.0" not in plain(run_report(path))
    assert "21.0" in plain(run_report(path, "--all"))


def test_model_filter_is_repeatable(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means only the chosen models show.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(
        path,
        [
            make_result(model="alpha"),
            make_result(model="beta"),
            make_result(model="gamma"),
        ],
    )
    text = plain(run_report(path, "-m", "alpha", "-m", "gamma"))
    assert "alpha" in text
    assert "gamma" in text
    assert "beta" not in text


def test_old_format_file_does_not_crash_and_is_not_changed(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0 and identical bytes after.
    :rtype: None
    """
    path = tmp_path / "old.csv"
    shutil.copy(OLD_FIXTURE, path)
    before = path.read_bytes()
    result = run_report(path)
    assert result.exit_code == 0
    assert path.read_bytes() == before


def test_unreadable_row_exits_one(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 with a message.
    :rtype: None
    """
    path = tmp_path / "bad.csv"
    path.write_text("at,model\nnot-a-date,m\n", encoding="utf-8")
    result = run_report(path)
    assert result.exit_code == 1


def test_bench_help_lists_report_and_bench_options() -> None:
    """
    :returns: None; a pass means `report` and `--repeat` are in --help.
    :rtype: None
    """
    text = ANSI_ESCAPE.sub("", RUNNER.invoke(app, ["bench", "--help"]).output)
    assert "report" in text
    assert "--repeat" in text


@pytest.mark.parametrize("flag", ["--all"])
def test_report_never_writes(tmp_path: Path, flag: str) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param str flag: An option.
    :returns: None; a pass means the file bytes are unchanged.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    before = path.read_bytes()
    run_report(path, flag)
    assert path.read_bytes() == before


FULL_ROW = ReportRow(
    model="alpha",
    preset="fast",
    case="long",
    fingerprint="fp9",
    think=True,
    gen_tps=20.0,
    gen_spread_pct=12.5,
    prompt_tps=111.5,
    prompt_eval_s=0.25,
    wall_ttft_s=0.4,
    load_s=0.0,
    vram_mb=0,
    vram_baseline_mb=1200,
    repeats=4,
    server_build="b42-abc",
    at=datetime(2026, 3, 9, 8, 30, tzinfo=UTC),
    gen_delta_pct=-5.25,
    vram_delta_mb=-300,
    noisy=True,
)
EMPTY_ROW = ReportRow(
    model="beta",
    preset="",
    case="short",
    fingerprint="unknown",
    think=None,
    gen_tps=None,
    gen_spread_pct=None,
    prompt_tps=None,
    prompt_eval_s=None,
    wall_ttft_s=None,
    load_s=None,
    vram_mb=None,
    vram_baseline_mb=None,
    repeats=1,
    server_build="",
    at=datetime(2026, 12, 1, tzinfo=UTC),
    gen_delta_pct=None,
    vram_delta_mb=None,
    noisy=False,
)


def test_cells_of_a_known_row_in_the_default_columns() -> None:
    """
    :returns: None; a pass means each default cell holds the right value in
        the right place: the noisy mark on the speed, a signed delta, zero
        shown as 0, and the identity columns left out.
    :rtype: None
    """
    assert cells(FULL_ROW) == [
        "alpha",
        "fast",
        "long",
        "on",
        "20.0*",
        "-5.2%",
        "111.5",
        "0.25",
        "0.40",
        "0.0",
        "0",
        "-300",
        "4",
    ]


def test_cells_of_a_known_row_in_the_wide_columns() -> None:
    """
    :returns: None; a pass means the wide list has the extra columns in
        their place: spread, baseline, build, date and fingerprint.
    :rtype: None
    """
    assert cells(FULL_ROW, wide=True) == [
        "alpha",
        "fast",
        "long",
        "on",
        "20.0*",
        "12.5",
        "-5.2%",
        "111.5",
        "0.25",
        "0.40",
        "0.0",
        "0",
        "1200",
        "-300",
        "4",
        "b42-abc",
        "2026-03-09",
        "fp9",
    ]


def test_cells_of_an_unknown_row_are_dashes() -> None:
    """
    :returns: None; a pass means every unknown value is "-", the think
        switch included, a positive VRAM delta has a plus sign and a
        quiet row has no mark.
    :rtype: None
    """
    row = replace(EMPTY_ROW, gen_tps=7.0, vram_delta_mb=5, think=False)
    dashes = ["-"] * 8
    assert cells(EMPTY_ROW) == ["beta", "", "short", "-", *dashes, "1"]
    assert cells(row)[3:5] == ["off", "7.0"]
    assert cells(row)[-2] == "+5"
    assert cells(EMPTY_ROW, wide=True)[15:] == ["-", "2026-12-01", "unknown"]


def test_the_table_headers_follow_the_cell_order() -> None:
    """
    :returns: None; a pass means the default headers, and the wide ones,
        are in the order of the cells.
    :rtype: None
    """
    default = [column.header for column in make_table([FULL_ROW]).columns]
    wide = [column.header for column in make_table([FULL_ROW], True).columns]
    assert default == [
        "model",
        "preset",
        "case",
        "think",
        "gen tok/s",
        "vs base %",
        "prompt tok/s",
        "prompt eval s",
        "first token s",
        "load s",
        "VRAM MiB",
        "vs base MiB",
        "runs",
    ]
    assert len(wide) == len(cells(FULL_ROW, wide=True))
    assert wide[5] == "spread %"
    assert wide[-3:] == ["build", "date", "fingerprint"]


def test_an_empty_report_prints_no_table_and_no_notes(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means only the hint is printed.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [])
    text = plain(run_report(path))
    assert text.strip().startswith("no bench results in")
    assert "tok/s" not in text.split("Run `crisol bench`")[1]
    assert "vs base" not in text


def test_the_noisy_note_shows_when_any_row_is_noisy(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means one noisy row among quiet ones is enough
        for the note, and the quiet rows carry no mark.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    quiet = make_result(case="short")
    noisy = make_result(case="long", repeats=1, spread=None)
    append_results(path, [quiet, noisy])
    text = plain(run_report(path))
    assert "noisy: one repeat" in text
    assert text.count("*") == 2


def test_the_notes_always_explain_the_dashes_and_the_base(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the two fixed notes show for quiet rows.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result()])
    text = plain(run_report(path))
    assert "prompt tok/s is shown only for the long case" in text
    assert "vs base: change against the base model" in text


def test_a_csv_that_is_a_directory_exits_one_with_a_message(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory, used as the CSV path.
    :returns: None; a pass means a clean SystemExit with a message on
        standard error, not a traceback.
    :rtype: None
    """
    result = run_report(tmp_path)
    assert isinstance(result.exception, SystemExit)
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.output


def test_invalid_settings_exit_one_with_a_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means a settings file with a bad value gives a
        clean SystemExit and a message, not a traceback.
    :rtype: None
    """
    config = tmp_path / "config.yaml"
    config.write_text("provider: nonsense\n", encoding="utf-8")
    monkeypatch.setenv("CRISOL_CONFIG", str(config))
    result = RUNNER.invoke(app, ["bench", "report"])
    assert isinstance(result.exception, SystemExit)
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.output


def test_a_bad_row_exits_one_naming_the_file(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a clean SystemExit and a message that
        names the file and the row.
    :rtype: None
    """
    path = tmp_path / "bad.csv"
    path.write_text("at,model\nnot-a-date,m\n", encoding="utf-8")
    result = run_report(path)
    assert isinstance(result.exception, SystemExit)
    assert result.exit_code == 1
    assert "bad.csv" in result.stderr
    assert "row 2" in result.stderr


def render(rows: list[ReportRow], width: int) -> list[str]:
    """
    Draw the table at a terminal width, without trailing spaces.

    :param list[ReportRow] rows: The rows.
    :param int width: The terminal width.
    :returns: The lines.
    :rtype: list[str]
    """
    console = Console(width=width, color_system=None)
    with console.capture() as captured:
        console.print(make_table(rows))
    return [line.rstrip() for line in captured.get().splitlines()]


def test_the_table_is_laid_out_with_numbers_on_the_right() -> None:
    """
    :returns: None; a pass means the exact lines at 100 columns: headers
        wrapped over three lines, text left, numbers right, one space
        between columns and no margin at the edges.
    :rtype: None
    """
    expected = """\
                                  vs               first             vs
                           gen  base prompt prompt token load VRAM base
model preset case  think tok/s     %  tok/s eval s     s    s  MiB  MiB runs
alpha fast   long  on    20.0* -5.2%  111.5   0.25  0.40  0.0    0 -300    4
beta         short -         -     -      -      -     -    -    -    -    1
"""
    assert "\n".join(render([FULL_ROW, EMPTY_ROW], 100)) + "\n" == expected


def test_a_long_model_id_folds_instead_of_ending_in_an_ellipsis() -> None:
    """
    :returns: None; a pass means at 80 columns the id continues on the next
        line, whole, and every other column keeps its full cell.
    :rtype: None
    """
    row = replace(FULL_ROW, model="qwen3-8b-q4_k_m")
    lines = render([row, EMPTY_ROW], 80)
    assert lines[3].startswith("qwen3-8b- fast   long  on    20.0* -5.2%")
    assert lines[4] == "q4_k_m"
    assert "\u2026" not in "".join(lines)


def test_the_empty_hint_names_the_file_and_is_not_wrapped(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the whole path, with square brackets in
        it, is on one line at a narrow terminal.
    :rtype: None
    """
    path = tmp_path / "[bold]" / ("d" * 60) / "none.csv"
    command = ["bench", "report", "--csv", str(path)]
    result = RUNNER.invoke(app, command, env={"COLUMNS": "40"})
    assert plain(result).strip() == (
        f"no bench results in {path}. Run `crisol bench` to create some."
    )


def test_the_notes_have_their_exact_words(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the two fixed notes and the noisy note
        read as documented.
    :rtype: None
    """
    path = tmp_path / "bench.csv"
    append_results(path, [make_result(repeats=1, spread=None)])
    lines = plain(run_report(path)).splitlines()
    assert lines[-3:] == [
        "prompt tok/s is shown only for the long case (a long prompt); a "
        "short prompt gives a meaningless speed. '-' means unknown or not "
        "shown.",
        "vs base: change against the base model's newest run of the same "
        "case and think switch, not later than the row.",
        "* noisy: one repeat (rows from before v0.6 were single runs), or "
        "a spread above 10%; do not trust small differences.",
    ]


def test_an_id_without_hyphens_is_folded_not_cut() -> None:
    """
    :returns: None; a pass means a model id with no place to break is split
        over lines at 80 columns and can be read back whole.
    :rtype: None
    """
    model = "abcdefghijklmnopqrstuvwxyz"
    lines = render([replace(FULL_ROW, model=model), EMPTY_ROW], 80)
    pieces = [lines[3].split(" ")[0], *lines[4:6]]
    assert "".join(pieces) == model


def test_report_command_defaults_list_the_latest_run_without_wide_columns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: None; a pass means calling the command with its defaults
        shows only the newest of two runs and none of the wide columns.
    :rtype: None
    """
    monkeypatch.setenv("COLUMNS", "400")
    path = tmp_path / "bench.csv"
    append_results(
        path, [make_result(gen=17.5), make_result(gen=33.5, minutes=5)]
    )
    report_command(csv=path)
    text = capsys.readouterr().out
    assert "33.5" in text
    assert "17.5" not in text
    assert "fingerprint" not in text
    assert "build" not in text


def test_the_table_columns_are_left_or_right_and_the_model_folds() -> None:
    """
    :returns: None; a pass means text columns are left-aligned, numeric
        ones right-aligned, and every column folds long cells.
    :rtype: None
    """
    table = make_table([FULL_ROW])
    by_title = {str(column.header): column for column in table.columns}
    assert by_title["model"].justify == "left"
    assert by_title["case"].justify == "left"
    assert by_title["gen tok/s"].justify == "right"
    assert {column.overflow for column in table.columns} == {"fold"}


def test_gen_text_writes_an_infinite_speed_in_lower_case() -> None:
    """
    :returns: None; a pass means the speed uses the lower-case `f` spec.
    :rtype: None
    """
    row = replace(FULL_ROW, gen_tps=float("inf"))
    assert gen_text(row) == "inf*"
