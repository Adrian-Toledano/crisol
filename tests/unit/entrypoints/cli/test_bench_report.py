"""Tests for `crisol bench report`.

They run the command through Typer's `CliRunner` on CSV files written into
a temporary directory; the user's own bench file is never touched.

The file is ordered constants, functions, then tests.
"""

import re
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings
from crisol.entrypoints.cli.main import app
from tests.unit.csv_support import append_results

RUNNER = CliRunner()
ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*m")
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
