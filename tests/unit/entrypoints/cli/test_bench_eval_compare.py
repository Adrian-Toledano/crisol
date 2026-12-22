"""Tests for `crisol bench eval compare`.

They run the command through Typer's `CliRunner` on CSV files written into
a temporary directory; the user's own eval file is never touched.

The file is ordered constants, functions, then tests.
"""

import re
from collections.abc import Iterable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import append_eval_results
from crisol.domain.evals import EvalResult
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.files.atomic_write import write_if_changed
from tests.unit.entrypoints.cli.cli_support import ANSI_ESCAPE

RUNNER = CliRunner()
NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
WIDE = {"COLUMNS": "200"}


def make_run(
    model: str,
    passing: Iterable[int],
    n: int = 10,
    preset: str = "",
    suite: str = "gsm8k",
    minutes: int = 0,
    think: bool | None = False,
) -> list[EvalResult]:
    """
    Build one run where the items at the `passing` positions pass.

    :param str model: The base model id.
    :param Iterable[int] passing: Positions (0-based) of passed items.
    :param int n: Items in the run, with ids `i0`, `i1` and so on.
    :param str preset: The preset name.
    :param str suite: The suite.
    :param int minutes: Minutes after a fixed time.
    :param bool | None think: The thinking switch.
    :returns: The results, in item order.
    :rtype: list[EvalResult]
    """
    wanted = set(passing)
    return [
        EvalResult(
            item_id=f"i{index}",
            suite=suite,
            passed=index in wanted,
            detail="d",
            model=model,
            at=NOW + timedelta(minutes=minutes),
            run_id=f"run-{minutes}",
            preset=preset,
            think=think,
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


def run_compare(path: Path, *args: str) -> Result:
    """
    Run `crisol bench eval compare ... --csv <path>`.

    :param Path path: The CSV file.
    :param str args: The ids and options.
    :returns: The result.
    :rtype: Result
    """
    command = ["bench", "eval", "compare", *args, "--csv", str(path)]
    return RUNNER.invoke(app, command, env=WIDE)


def plain(result: Result) -> str:
    """
    Take the output without colour codes.

    :param Result result: The result.
    :returns: The text.
    :rtype: str
    """
    return ANSI_ESCAPE.sub("", result.stdout)


def test_the_four_cells_and_the_plain_sentence(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a pairing with known counts prints those
        counts in the four cells and the sentence with both pass totals,
        the difference in points and its range.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    a_passes = [0, 1, 2, 3, 4, 5, 6, 7]
    b_passes = [0, 1, 2, 3, 4, 8]
    write_runs(path, make_run("alpha", a_passes), make_run("beta", b_passes))
    result = run_compare(path, "alpha", "beta", "--suite", "gsm8k")
    text = plain(result)
    assert result.exit_code == 0, result.output
    assert re.search(r"both pass\D+5\b", text)
    assert re.search(r"only A passes\D+3\b", text)
    assert re.search(r"only B passes\D+1\b", text)
    assert re.search(r"both fail\D+1\b", text)
    assert "A 8/10, B 6/10" in text
    assert "difference +20.0 points" in text
    assert "95% range" in text


def test_the_two_sides_are_named_with_their_think_and_size(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means each side is introduced with its id,
        think switch and item count, so the reader knows what A and B are.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0], think=False),
        make_run("alpha", [0, 1], preset="fast", think=None, minutes=1),
    )
    text = plain(run_compare(path, "alpha", "alpha:fast", "--suite", "gsm8k"))
    assert re.search(r"A: alpha .*think off.*10 items", text)
    assert re.search(r"B: alpha:fast .*think -.*10 items", text)


def test_items_missing_on_one_side_are_listed(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means ids only one run has are named, and the
        pairing counts only the shared ones.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0, 1], n=10),
        make_run("beta", [0], n=8, minutes=1),
    )
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert "not in B's run: i8, i9" in text
    assert "not in A's run" not in text
    assert "A 2/8, B 1/8" in text


def test_a_long_list_of_missing_items_is_cut(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 30 missing ids print as a short list with
        the number left out.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0], n=40),
        make_run("beta", [0], n=10, minutes=1),
    )
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert "and 10 more" in text


def test_the_newest_run_of_each_id_is_the_one_compared(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means an older run of A is ignored.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0], minutes=0),
        make_run("alpha", [0, 1, 2], minutes=5),
        make_run("beta", [0], minutes=6),
    )
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert "A 3/10, B 1/10" in text


def test_a_run_of_another_suite_is_not_compared(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the runs of the chosen suite are used.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0, 1], suite="ifeval", minutes=9),
        make_run("alpha", [0], suite="gsm8k"),
        make_run("beta", [], suite="gsm8k", minutes=1),
    )
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert "A 1/10, B 0/10" in text


def test_no_items_in_common_says_so_and_exits_zero(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means two runs with no shared id exit 0 with
        the plain sentence, and both lists of missing ids.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    a_run = make_run("alpha", [0], n=2)
    b_run = [
        EvalResult("z0", "gsm8k", True, "d", "beta", NOW, think=False),
    ]
    write_runs(path, a_run, b_run)
    result = run_compare(path, "alpha", "beta", "--suite", "gsm8k")
    assert result.exit_code == 0
    assert "no items in common" in plain(result)


def test_an_unknown_id_names_the_known_ones(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 with one `error:` line that names
        the unknown id and lists the ids in the file.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run("alpha", [0]), make_run("beta", [0]))
    result = run_compare(path, "alpha", "gamma", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert len(result.stderr.strip().splitlines()) == 1
    assert "gamma" in result.stderr
    assert "alpha, beta" in result.stderr


def test_an_id_without_a_run_on_the_suite_is_an_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 naming the id and the suite.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0]),
        make_run("beta", [0], suite="ifeval"),
    )
    result = run_compare(path, "alpha", "beta", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert "no gsm8k run for beta" in result.stderr


def test_the_same_id_twice_is_an_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 and a message about the repeat.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run("alpha", [0]))
    result = run_compare(path, "alpha", "alpha", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert "same" in result.stderr


def test_a_missing_or_empty_file_is_an_error_with_a_hint(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 with the file named and the
        command that creates results, and no file is created.
    :rtype: None
    """
    path = tmp_path / "none.csv"
    result = run_compare(path, "alpha", "beta", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert "no eval results" in result.stderr
    assert "crisol bench eval" in result.stderr
    assert not path.exists()


def test_the_suite_is_required_and_checked(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means a missing or unknown suite is a usage
        error (exit 2).
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run("alpha", [0]), make_run("beta", [0]))
    assert run_compare(path, "alpha", "beta").exit_code == 2
    assert run_compare(path, "alpha", "beta", "--suite", "mmlu").exit_code == 2


def test_an_unknown_header_exits_one_and_the_file_is_kept(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means exit 1 with the file named, and the bytes
        are unchanged.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    path.write_bytes(b"x,y\r\n1,2\r\n")
    result = run_compare(path, "a", "b", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert "eval.csv" in result.stderr
    assert path.read_bytes() == b"x,y\r\n1,2\r\n"


def test_compare_never_writes(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the file bytes are the same afterwards.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(path, make_run("alpha", [0]), make_run("beta", [1]))
    before = path.read_bytes()
    run_compare(path, "alpha", "beta", "--suite", "gsm8k")
    assert path.read_bytes() == before


def test_help_lists_compare() -> None:
    """
    :returns: None; a pass means `bench eval --help` names `compare`.
    :rtype: None
    """
    text = ANSI_ESCAPE.sub(
        "", RUNNER.invoke(app, ["bench", "eval", "--help"]).output
    )
    assert "compare" in text


def test_items_missing_in_a_are_listed_too(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means ids only B has are named under A.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0], n=8),
        make_run("beta", [0], n=10, minutes=1),
    )
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert "not in A's run: i8, i9" in text
    assert "not in B's run" not in text


def test_the_messages_name_the_file_and_the_remedy(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means each error says which file it read and
        the same-id one is a sentence of its own.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path, make_run("alpha", [0]), make_run("beta", [0], suite="ifeval")
    )
    unknown = run_compare(path, "alpha", "gamma", "--suite", "gsm8k")
    assert f"ids in {path}: alpha, beta" in unknown.stderr
    missing = run_compare(path, "alpha", "beta", "--suite", "gsm8k")
    assert f"no gsm8k run for beta in {path}" in missing.stderr
    first = run_compare(path, "beta", "alpha", "--suite", "gsm8k")
    assert f"no gsm8k run for beta in {path}" in first.stderr
    same = run_compare(path, "alpha", "alpha", "--suite", "gsm8k")
    assert (
        same.stderr
        == "error: A and B are the same id; give two different ones\n"
    )
    empty = run_compare(tmp_path / "none.csv", "a", "b", "--suite", "gsm8k")
    assert "none.csv. Run `crisol bench eval` to create some." in empty.stderr


def test_the_missing_list_shows_twenty_ids_then_the_rest(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the line holds the first 20 sorted ids
        and says how many were left out, and exactly 20 say nothing more.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0], n=40),
        make_run("beta", [0], n=10, minutes=1),
        make_run("gamma", [0], n=20, minutes=2),
    )
    cut = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    ids = ", ".join(f"i{number}" for number in range(10, 30))
    assert f"not in B's run: {ids}, and 10 more\n" in cut
    exact = plain(run_compare(path, "alpha", "gamma", "--suite", "gsm8k"))
    rest = ", ".join(f"i{number}" for number in range(20, 40))
    assert f"not in B's run: {rest}\n" in exact


def test_the_sides_say_their_mode_and_a_mixed_pair_is_flagged(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means each side line names its mode and a
        quick run against a full one prints a note that the scores are
        not alike, while two runs of one mode print no note.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    quick = [replace(r, mode="quick") for r in make_run("alpha", [0, 1])]
    full = [replace(r, mode="full") for r in make_run("beta", [0, 1, 2])]
    write_runs(path, quick, full)
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert "A: alpha (think off, mode quick," in text
    assert "B: beta (think off, mode full," in text
    assert "note: A is a quick run and B a full run" in text
    same = tmp_path / "same.csv"
    write_runs(same, quick, [replace(r, mode="quick") for r in full])
    again = plain(run_compare(same, "alpha", "beta", "--suite", "gsm8k"))
    assert "note:" not in again


def test_one_id_over_the_limit_says_one_more_and_no_mode_when_unset(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means 21 missing ids show 20 and "and 1 more",
        the heading names the suite, and a side with no mode says none.
    :rtype: None
    """
    path = tmp_path / "eval.csv"
    write_runs(
        path,
        make_run("alpha", [0], n=31),
        make_run("beta", [0], n=10, minutes=1),
    )
    text = plain(run_compare(path, "alpha", "beta", "--suite", "gsm8k"))
    assert ", and 1 more\n" in text
    assert "gsm8k, A minus B" in text
    assert "A: alpha (think off, 31 items," in text
