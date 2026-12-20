"""Tests for the quality guard from the paired sign test.

The file is ordered constants, helpers, then tests.
"""

from datetime import UTC, datetime

import pytest

from crisol.application.tuning.confirm import quality_guard
from crisol.application.tuning.tools import TuneError
from crisol.domain.evals import EvalResult

SUITE = "ifeval"
NOW = datetime(2026, 12, 20, tzinfo=UTC)


def results(passes: list[bool]) -> list[EvalResult]:
    """
    Build eval results with ids `i0`, `i1`, ... and the given outcomes.

    :param list[bool] passes: Whether each item passed.
    :returns: The results.
    :rtype: list[EvalResult]
    """
    return [
        EvalResult(f"i{index}", SUITE, passed, "", "m", NOW)
        for index, passed in enumerate(passes)
    ]


def test_a_clear_loss_vetoes_the_candidate() -> None:
    """
    Flag a loss when the candidate is worse at p under 0.05.

    :returns: None; a pass means 8 worse and 0 better is a loss.
    :rtype: None
    """
    base = results([True] * 8 + [False] * 12)
    cand = results([False] * 8 + [False] * 12)
    outcome = quality_guard(SUITE, base, cand)
    assert (outcome.better, outcome.worse, outcome.items) == (0, 8, 20)
    assert outcome.p_value is not None
    assert outcome.p_value < 0.05
    assert outcome.loss is True


def test_a_small_drop_is_not_a_loss() -> None:
    """
    Report no loss when the sign test cannot tell.

    :returns: None; a pass means 2 worse and 0 better is no loss.
    :rtype: None
    """
    base = results([True, True] + [False] * 18)
    cand = results([False] * 20)
    outcome = quality_guard(SUITE, base, cand)
    assert outcome.worse == 2
    assert outcome.loss is False


def test_a_clear_gain_is_not_a_loss() -> None:
    """
    Never veto a candidate that is distinguishably better.

    :returns: None; a pass means 8 better and 0 worse is no loss.
    :rtype: None
    """
    base = results([False] * 20)
    cand = results([True] * 8 + [False] * 12)
    outcome = quality_guard(SUITE, base, cand)
    assert (outcome.better, outcome.worse) == (8, 0)
    assert outcome.loss is False


def test_no_differences_gives_no_p_value_and_no_loss() -> None:
    """
    Leave the p-value empty when no item differs.

    :returns: None; a pass means p is None and there is no loss.
    :rtype: None
    """
    same = results([True, False, True])
    outcome = quality_guard(SUITE, same, same)
    assert outcome.p_value is None
    assert outcome.loss is False
    assert outcome.suite == SUITE


def test_only_shared_items_count() -> None:
    """
    Compare on the ids both runs have.

    :returns: None; a pass means the item count is the shared ones.
    :rtype: None
    """
    outcome = quality_guard(SUITE, results([True] * 5), results([True] * 3))
    assert outcome.items == 3


def test_no_shared_items_is_an_error() -> None:
    """
    Refuse to judge when nothing was compared.

    :returns: None; a pass means a `TuneError`.
    :rtype: None
    """
    with pytest.raises(TuneError) as caught:
        quality_guard(SUITE, results([]), results([True]))
    assert str(caught.value) == "the eval runs share no items to compare"


def test_a_repeated_item_id_is_an_error() -> None:
    """
    Turn the comparison's complaint into a `TuneError`.

    :returns: None; a pass means a `TuneError` naming the id.
    :rtype: None
    """
    twice = results([True]) + results([True])
    with pytest.raises(TuneError, match="i0"):
        quality_guard(SUITE, twice, results([True]))


def test_a_tie_of_differences_is_no_loss_and_keeps_its_p_value() -> None:
    """
    Specify a candidate that wins and loses the same number of items.

    :returns: None; a pass means 3 better and 3 worse give a p-value of 1,
        which is reported, and no loss.
    :rtype: None
    """
    base = results([True] * 3 + [False] * 3)
    cand = results([False] * 3 + [True] * 3)
    outcome = quality_guard(SUITE, base, cand)
    assert (outcome.better, outcome.worse) == (3, 3)
    assert outcome.p_value == 1.0
    assert outcome.loss is False
