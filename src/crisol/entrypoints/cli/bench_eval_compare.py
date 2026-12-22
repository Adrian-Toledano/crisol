"""`crisol bench eval compare`: two runs, item by item, read only.

It takes the newest run of each of two ids on one suite and compares the
items both have, so the difference carries a confidence range that two
separate pass rates cannot give. It never writes.

The file is ordered constants, then functions.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from crisol.application.evals.compare import (
    PairedComparison,
    compare_paired,
    summary_line,
)
from crisol.application.evals.report import EvalRun, eval_ids, find_run
from crisol.application.evals.results_csv import (
    EvalCsvError,
    read_eval_results,
)
from crisol.config.settings import load_settings
from crisol.domain.errors import ConfigError
from crisol.domain.evals import EvalResult, RunMode
from crisol.entrypoints.cli.bench_report import think_text
from crisol.entrypoints.cli.common import SuiteChoice, exit_with_error

MAX_LISTED_IDS = 20
LABEL_WIDTH = 15


def compare_command(
    a: Annotated[str, typer.Argument(help="A model id or `model:preset` id.")],
    b: Annotated[
        str,
        typer.Argument(
            help="The model id or `model:preset` id to set against A."
        ),
    ],
    suite: Annotated[
        SuiteChoice,
        typer.Option("--suite", help="The suite to compare on."),
    ],
    csv: Annotated[
        Path | None,
        typer.Option(
            "--csv",
            help="Read this eval CSV instead of the one in the settings.",
        ),
    ] = None,
) -> None:
    """
    Compare the newest runs of two ids on one suite, item by item.

    :param str a: The first id.
    :param str b: The second id.
    :param SuiteChoice suite: The suite.
    :param Path | None csv: The CSV to read, or None for the settings.
    :returns: Nothing. Prints the four cells, the difference with its 95
        percent range and a plain sentence. On a settings or CSV problem,
        an unknown id or a missing run writes a message to standard error
        and exits with code 1.
    :rtype: None
    :raises typer.Exit: With code 1 on those problems.
    """
    try:
        path = csv or load_settings().eval_csv
        results = read_eval_results(path)
    except (ConfigError, EvalCsvError, OSError) as error:
        exit_with_error(str(error))
    run_a, run_b = pick_runs(results, path, (a, b), suite.value)
    comparison = compare_paired(run_a.results, run_b.results)
    console = Console()
    print_sides(console, suite.value, (a, run_a), (b, run_b))
    print_comparison(console, comparison)


def pick_runs(
    results: Sequence[EvalResult],
    path: Path,
    ids: tuple[str, str],
    suite: str,
) -> tuple[EvalRun, EvalRun]:
    """
    Find the newest run of each id, or exit with a clear message.

    :param Sequence[EvalResult] results: Every CSV row.
    :param Path path: The file, for the messages.
    :param tuple[str, str] ids: The ids of A and B.
    :param str suite: The suite.
    :returns: The runs of A and B.
    :rtype: tuple[EvalRun, EvalRun]
    :raises typer.Exit: With code 1 when the file has no rows, the ids are
        the same or unknown, or an id has no run on the suite.
    """
    if not results:
        exit_with_error(
            f"no eval results in {path}. Run `crisol bench eval` to "
            "create some."
        )
    if ids[0] == ids[1]:
        exit_with_error("A and B are the same id; give two different ones")
    known = eval_ids(results)
    for run_id in ids:
        if run_id not in known:
            exit_with_error(
                f"unknown id {run_id!r}; ids in {path}: {', '.join(known)}"
            )
    return (
        require_run(results, path, ids[0], suite),
        require_run(results, path, ids[1], suite),
    )


def require_run(
    results: Sequence[EvalResult], path: Path, run_id: str, suite: str
) -> EvalRun:
    """
    Find the newest run of an id on the suite, or exit with a message.

    :param Sequence[EvalResult] results: Every CSV row.
    :param Path path: The file, for the message.
    :param str run_id: `model` or `model:preset`.
    :param str suite: The suite.
    :returns: The run.
    :rtype: EvalRun
    :raises typer.Exit: With code 1 when the id has no run on the suite.
    """
    run = find_run(results, run_id, suite)
    if run is None:
        exit_with_error(f"no {suite} run for {run_id} in {path}")
    return run


def print_sides(
    console: Console,
    suite: str,
    first: tuple[str, EvalRun],
    second: tuple[str, EvalRun],
) -> None:
    """
    Say which two runs are compared.

    :param Console console: Where output goes.
    :param str suite: The suite.
    :param tuple[str, EvalRun] first: The id and run of A.
    :param tuple[str, EvalRun] second: The id and run of B.
    :returns: Nothing.
    :rtype: None
    """
    print_line(console, f"{suite}, A minus B")
    for side, (run_id, run) in (("A", first), ("B", second)):
        think = think_text(run.key[2])
        mode = f"mode {run.key[4]}, " if run.key[4] else ""
        print_line(
            console,
            f"{side}: {run_id} (think {think}, {mode}"
            f"{len(run.results)} items, {run.at:%Y-%m-%d})",
        )
    print_mode_note(console, first[1].key[4], second[1].key[4])


def print_mode_note(console: Console, mode_a: str, mode_b: str) -> None:
    """
    Warn when one side is a quick run and the other a full one.

    :param Console console: Where output goes.
    :param str mode_a: The mode of A, possibly empty.
    :param str mode_b: The mode of B, possibly empty.
    :returns: Nothing; prints nothing unless one is quick and the other
        full (the paired items are then the sample only).
    :rtype: None
    """
    quick_and_full = {RunMode.QUICK, RunMode.FULL}
    if {mode_a, mode_b} == quick_and_full:
        print_line(
            console,
            f"note: A is a {mode_a} run and B a {mode_b} run; only the "
            "items both have are paired, and a quick score is no-think "
            "unless asked otherwise",
        )


def print_comparison(console: Console, comparison: PairedComparison) -> None:
    """
    Print the four cells, the sentence and the items one side lacks.

    :param Console console: Where output goes.
    :param PairedComparison comparison: The paired result.
    :returns: Nothing.
    :rtype: None
    """
    cells = (
        ("both pass", comparison.both_pass),
        ("only A passes", comparison.only_a),
        ("only B passes", comparison.only_b),
        ("both fail", comparison.both_fail),
    )
    for label, count in cells:
        print_line(console, f"{label:<{LABEL_WIDTH}}{count}")
    print_line(console, summary_line(comparison))
    print_missing(console, "A", comparison.missing_in_a)
    print_missing(console, "B", comparison.missing_in_b)


def print_missing(console: Console, side: str, ids: Sequence[str]) -> None:
    """
    List the item ids one run does not have, cut after a few.

    :param Console console: Where output goes.
    :param str side: "A" or "B", the run that lacks them.
    :param Sequence[str] ids: The ids, sorted.
    :returns: Nothing; prints nothing when `ids` is empty.
    :rtype: None
    """
    if not ids:
        return
    shown = ", ".join(ids[:MAX_LISTED_IDS])
    left_out = len(ids) - MAX_LISTED_IDS
    suffix = f", and {left_out} more" if left_out > 0 else ""
    print_line(console, f"not in {side}'s run: {shown}{suffix}")


def print_line(console: Console, text: str) -> None:
    """
    Print one line without wrapping or markup.

    :param Console console: Where output goes.
    :param str text: The text.
    :returns: Nothing.
    :rtype: None
    """
    console.print(text, markup=False, highlight=False, soft_wrap=True)
