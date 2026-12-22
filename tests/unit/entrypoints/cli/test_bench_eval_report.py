"""Tests for `crisol bench eval report`.

They run the command through Typer's `CliRunner` on CSV files written into
a temporary directory; the user's own eval file is never touched.

The file is ordered constants, functions, then tests.
"""

from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from crisol.application.evals.compare import Rate
from crisol.application.evals.report import EvalReportRow
from crisol.application.evals.results_csv import append_eval_results
from crisol.bootstrap import Container
from crisol.config.settings import Settings
from crisol.domain.evals import EvalResult
from crisol.domain.hardware import HardwareProfile
from crisol.entrypoints.cli import bench_eval as eval_module
from crisol.entrypoints.cli.bench_eval_report import (
    delta_text,
    make_table,
    passed_text,
    print_notes,
    range_text,
    report_command,
)
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from crisol.infrastructure.files.atomic_write import write_if_changed
from tests.unit.entrypoints.cli.cli_support import ANSI_ESCAPE

RUNNER = CliRunner()
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
WIDE = {"COLUMNS": "200"}
EIGHTY = {"COLUMNS": "80"}


def make_run(
    model: str = "alpha",
    preset: str = "",
    suite: str = "gsm8k",
    passes: int = 5,
    n: int = 40,
    minutes: int = 0,
    tokens: int | None = 120,
) -> list[EvalResult]:
    """
    Build the results of one run: `passes` of `n` items passed.

    :param str model: The base model id.
    :param str preset: The preset name.
    :param str suite: The suite.
    :param int passes: Items that passed (the first ones).
    :param int n: Items in the run.
    :param int minutes: Minutes after a fixed time.
    :param int | None tokens: Completion tokens of each item.
    :returns: The results, in item order.
    :rtype: list[EvalResult]
    """
    return [
        EvalResult(
            item_id=f"i{index}",
            suite=suite,
            passed=index < passes,
            detail="d",
            model=model,
            at=NOW + timedelta(minutes=minutes),
            run_id=f"run-{minutes}",
            preset=preset,
            think=False,
            completion_tokens=tokens,
            server_build="b9-abc1234",
        )
        for index in range(n)
    ]


def write_runs(path: Path, *runs: list[EvalResult]) -> None:
    """
    Write runs to an eval CSV with the shared atomic writer.

    :param Path path: The file.
    :param list[EvalResult] runs: The runs, in order.
    :returns: Nothing.
    :rtype: None
    """
    for run in runs:
        append_eval_results(path, run, write_if_changed)


def run_report(
    path: Path, *args: str, env: dict[str, str] | None = None
) -> Result:
    """
    Run `crisol bench eval report --csv <path>`.

    :param Path path: The CSV file.
    :param str args: Extra arguments.
    :param dict[str, str] | None env: Environment, a wide terminal by
        default.
    :returns: The result.
    :rtype: Result
    """
    command = ["bench", "eval", "report", "--csv", str(path), *args]
    return RUNNER.invoke(app, command, env=env or WIDE)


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
    :returns: None; a pass means exit 0, a message with the file name and
        the command to create results, and no file created.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    result = run_report(path)
    assert result.exit_code == 0
    assert "no eval results" in plain(result)
    assert "crisol bench eval" in plain(result)
    assert not path.exists()


def test_header_only_file_prints_the_same_hint(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0 and the hint.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, [])
    result = run_report(path)
    assert result.exit_code == 0
    assert "no eval results" in plain(result)


def test_filters_that_match_nothing_say_so(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 0 and a message that names the
        filters, not a missing file.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run())
    result = run_report(path, "-m", "nobody")
    assert result.exit_code == 0
    assert "no eval results match" in plain(result)


def test_table_shows_counts_rates_ranges_and_the_base_difference(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a base row and a preset row show their
        counts out of the items, a range, the mean tokens, and the preset
        shows its points against the base.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run(passes=20, n=40),
        make_run(preset="fast", passes=30, n=40, minutes=1),
    )
    text = plain(run_report(path))
    assert "20/40" in text
    assert "30/40" in text
    assert "50%" in text
    assert "+25.0" in text
    assert "120" in text
    assert "95% range" in text


def test_default_table_fits_80_columns_and_the_model_folds(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means no line is wider than 80 columns, nothing
        ends in an ellipsis, and the whole id can be read back from its
        folded pieces.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    model = "qwen3-8b-q4_k_m-instruct-long"
    write_runs(
        path,
        make_run(model=model, passes=20),
        make_run(model=model, preset="fast", passes=25, minutes=1),
    )
    result = run_report(path, env=EIGHTY)
    text = plain(result)
    assert result.exit_code == 0
    assert "\u2026" not in text
    lines = text.splitlines()
    assert "model" in " ".join(lines[:3]).split()
    table = lines[:5]
    assert max(len(line) for line in table) <= 80
    pieces = lines[3].split(" ")[0] + lines[4].split(" ")[0]
    assert pieces == model


def test_a_small_run_gets_a_star_and_a_note(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a run of 29 items shows `*` and the note,
        and a run of 30 shows neither.
    :rtype: None
    """
    small = tmp_path / "small.csv"
    write_runs(small, make_run(passes=5, n=29))
    big = tmp_path / "big.csv"
    write_runs(big, make_run(passes=5, n=30))
    assert "5/29*" in plain(run_report(small))
    assert "fewer than 30 items" in plain(run_report(small))
    assert "*" not in plain(run_report(big))


def test_overlapping_ranges_are_flagged_and_explained(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means close pass rates on few items show `~`
        and a note that says the difference may be noise and points to
        `compare`, while far apart ones on many items do not.
    :rtype: None
    """
    near = tmp_path / "near.csv"
    write_runs(
        near,
        make_run(passes=20, n=40),
        make_run(preset="fast", passes=22, n=40, minutes=1),
    )
    text = plain(run_report(near))
    assert "+5.0~" in text
    assert "may be noise" in text
    assert "bench eval compare" in text
    far = tmp_path / "far.csv"
    write_runs(
        far,
        make_run(passes=20, n=400),
        make_run(preset="fast", passes=300, n=400, minutes=1),
    )
    far_text = plain(run_report(far))
    assert "+70.0" in far_text
    assert "~" not in far_text
    assert "may be noise" not in far_text


def test_a_base_row_has_no_difference(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a lone base run shows a dash for the
        difference and no overlap note.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run())
    text = plain(run_report(path))
    assert "may be noise" not in text
    assert "-" in text


def test_all_flag_lists_every_run_and_default_only_the_latest(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means two runs of one combination show as one
        row by default and two with `--all`.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run(passes=10), make_run(passes=30, minutes=5))
    default = plain(run_report(path))
    everything = plain(run_report(path, "--all"))
    assert "30/40" in default
    assert "10/40" not in default
    assert "10/40" in everything
    assert "30/40" in everything


def test_model_and_suite_filters_are_repeatable(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means `-m` and `--suite` keep only the named
        models and suites.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", passes=11),
        make_run("beta", passes=12, minutes=1),
        make_run("gamma", passes=13, minutes=2),
        make_run("alpha", suite="ifeval", passes=14, minutes=3),
    )
    text = plain(run_report(path, "-m", "alpha", "-m", "beta"))
    assert "11/40" in text
    assert "12/40" in text
    assert "13/40" not in text
    only = plain(run_report(path, "--suite", "ifeval"))
    assert "14/40" in only
    assert "11/40" not in only
    both = plain(run_report(path, "--suite", "ifeval", "--suite", "gsm8k"))
    assert "14/40" in both
    assert "11/40" in both


def test_wide_adds_the_build_and_the_date(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the build and the date show only with
        `--wide`.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run())
    default = plain(run_report(path))
    wide = plain(run_report(path, "--wide"))
    assert "b9-abc1234" not in default
    assert "2026-12-19" not in default
    assert "b9-abc1234" in wide
    assert "2026-12-19" in wide


def test_unknown_tokens_show_a_dash(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a run with no token counts exits 0 and
        shows a dash in that column.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run(tokens=None))
    result = run_report(path)
    assert result.exit_code == 0
    assert " -" in plain(result)


def test_report_never_writes(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the file bytes are the same afterwards.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run())
    before = path.read_bytes()
    run_report(path, "--all")
    assert path.read_bytes() == before


def test_an_unknown_header_exits_one_with_a_message(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 and one `error:` line naming the
        file.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_bytes(b"x,y\r\n1,2\r\n")
    result = run_report(path)
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert "eval.csv" in result.stderr
    assert "Traceback" not in result.output


def test_a_bad_row_exits_one_naming_the_file(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a row with an unreadable flag gives exit
        1 and a message with the line.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run(n=1))
    path.write_text(
        path.read_text(encoding="utf-8").replace("true", "maybe"),
        encoding="utf-8",
    )
    result = run_report(path)
    assert result.exit_code == 1
    assert "row 2" in result.stderr


def test_report_does_not_run_an_eval(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the group callback sent no request and
        wrote nothing when the subcommand was named.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["id-a"])
    container = Container(
        provider=provider,
        registry=InMemoryRegistry([]),
        runtime=FakeRuntime(["id-a"]),
        hardware=FakeHardware(HardwareProfile((), 0)),
        model_config=FakeModelConfigSource([]),
    )

    seen: list[Settings] = []

    def build(settings: Settings) -> Container:
        seen.append(settings)
        return container

    monkeypatch.setattr(eval_module, "build_container", build)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("CRISOL_EVAL_CSV", str(tmp_path / "default.csv"))
    result = run_report(tmp_path / "other.csv")
    assert result.exit_code == 0
    assert provider.requests == []
    assert seen == []
    assert not (tmp_path / "default.csv").exists()


def test_help_lists_report_beside_the_eval_options() -> None:
    """
    :returns: None; a pass means `bench eval --help` names `report`.
    :rtype: None
    """
    text = ANSI_ESCAPE.sub(
        "", RUNNER.invoke(app, ["bench", "eval", "--help"]).output
    )
    assert "report" in text
    assert "--suite" in text


def test_the_range_is_written_in_whole_percent(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 20 of 40 shows its Wilson range 35-65%.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run(passes=20, n=40))
    assert "35-65%" in plain(run_report(path))


def make_row(
    n: int = 40,
    delta: float | None = None,
    overlaps: bool | None = None,
) -> EvalReportRow:
    """
    Build one report row with a known rate and range.

    :param int n: Items scored.
    :param float | None delta: Points against the base, or None.
    :param bool | None overlaps: Whether the ranges overlap, or None.
    :returns: The row, 30 passed, range 20 to 80 percent.
    :rtype: EvalReportRow
    """
    return EvalReportRow(
        model="alpha",
        preset="",
        think=False,
        suite="gsm8k",
        rate=Rate(passes=30, n=n, rate=0.75, low=0.2, high=0.8),
        mean_tokens=None,
        server_build="",
        at=NOW,
        delta_points=delta,
        overlaps=overlaps,
    )


def notes_of(*rows: EvalReportRow) -> list[str]:
    """
    Print the notes of some rows and read the lines back.

    :param EvalReportRow rows: The report rows.
    :returns: The printed lines.
    :rtype: list[str]
    """
    buffer = StringIO()
    print_notes(Console(file=buffer, width=400), rows)
    return buffer.getvalue().splitlines()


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
        shows only the newest of two runs and no build or date column.
    :rtype: None
    """
    monkeypatch.setenv("COLUMNS", "400")
    path = tmp_path / "eval.csv"
    write_runs(
        path, make_run(passes=7, n=40), make_run(passes=9, n=40, minutes=5)
    )
    report_command(csv=path)
    text = capsys.readouterr().out
    assert "9/40" in text
    assert "7/40" not in text
    assert "build" not in text
    assert "date" not in text


def test_make_table_leaves_out_the_wide_columns_by_default() -> None:
    """
    :returns: None; a pass means the default table has no build or date.
    :rtype: None
    """
    titles = [
        str(column.header) for column in make_table([make_row()]).columns
    ]
    assert "build" not in titles
    assert "date" not in titles
    assert "passed" in titles


def test_the_cells_of_a_plain_row() -> None:
    """
    :returns: None; a pass means a row of 30 items out of 40 with no small
        or overlap marker has bare cells, and the range is in whole percent.
    :rtype: None
    """
    row = make_row(n=40, delta=6.0, overlaps=False)
    assert passed_text(row) == "30/40"
    assert range_text(row) == "20-80%"
    assert delta_text(row) == "+6.0"


def test_the_notes_without_markers() -> None:
    """
    :returns: None; a pass means rows with no marker give the two fixed
        notes, word for word.
    :rtype: None
    """
    assert notes_of(make_row()) == [
        "passed is items passed out of items scored; 95% range is the "
        "Wilson score range of the pass rate. '-' means unknown or not "
        "shown.",
        "vs base pts: pass rate minus the base model's newest run of the "
        "same suite and think switch, in percentage points. The two runs "
        "are not paired item by item.",
    ]


def test_the_notes_for_small_and_overlapping_rows() -> None:
    """
    :returns: None; a pass means a small row and an overlapping row each
        add their note, word for word, after the two fixed ones.
    :rtype: None
    """
    lines = notes_of(make_row(n=10), make_row(delta=1.0, overlaps=True))
    assert lines[2:] == [
        "* fewer than 30 items: the range is wide, do not rank close results.",
        "~ the ranges overlap, so the difference may be noise. `crisol "
        "bench eval compare` compares the same items one by one and can "
        "tell.",
    ]
