"""Tests for `summarize_runs`, the list of runs in the eval CSV.

The file is ordered constants, functions, then tests.
"""

from datetime import UTC, datetime, timedelta

from crisol.application.evals.run_list import summarize_runs
from crisol.domain.evals import EvalResult

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def make_result(
    run_id: str,
    model: str = "alpha",
    suite: str = "gsm8k",
    mode: str = "",
    minutes: int = 0,
) -> EvalResult:
    """
    Build one result.

    :param str run_id: The run.
    :param str model: The model id.
    :param str suite: The suite.
    :param str mode: The run mode.
    :param int minutes: Minutes after a fixed time.
    :returns: The result.
    :rtype: EvalResult
    """
    return EvalResult(
        item_id=f"i{minutes}",
        suite=suite,
        passed=True,
        detail="d",
        model=model,
        at=NOW + timedelta(minutes=minutes),
        run_id=run_id,
        mode=mode,
    )


def test_each_run_id_gives_one_summary_in_first_seen_order() -> None:
    """
    :returns: None; a pass means counts, sorted distinct models, suites
        and modes, and the last time of each run.
    :rtype: None
    """
    results = (
        make_result("b", "zeta", "gsm8k", "quick", 0),
        make_result("a", "alpha", "ifeval", "", 1),
        make_result("b", "alpha", "bfcl", "quick", 5),
        make_result("b", "alpha", "gsm8k", "quick", 2),
    )
    first, second = summarize_runs(results)
    assert (first.run_id, first.rows) == ("b", 3)
    assert first.models == ("alpha", "zeta")
    assert first.suites == ("bfcl", "gsm8k")
    assert first.modes == ("quick",)
    assert first.at == NOW + timedelta(minutes=5)
    assert (second.run_id, second.rows, second.modes) == ("a", 1, ())


def test_no_results_give_no_summaries() -> None:
    """
    :returns: None; a pass means an empty tuple.
    :rtype: None
    """
    assert summarize_runs(()) == ()


def test_modes_are_listed_sorted_whatever_the_order_of_the_rows() -> None:
    """
    :returns: None; a pass means three modes seen in reverse order come out
        sorted.
    :rtype: None
    """
    results = (
        make_result("a", mode="quick", minutes=0),
        make_result("a", mode="quick-stopped", minutes=1),
        make_result("a", mode="full", minutes=2),
    )
    (summary,) = summarize_runs(results)
    assert summary.modes == ("full", "quick", "quick-stopped")
