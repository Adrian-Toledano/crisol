"""Tests for the early-stop rule against a reference score (ADR-0040).

The rule is a count bound on a fixed sample, not a peek at a p-value. The
reference score comes from stored rows. No test reads model output.

The file is ordered constants, functions, then tests.
"""

from datetime import UTC, datetime

import pytest

from crisol.application.evals.compare import (
    EarlyStop,
    EarlyVerdict,
    ReferenceBuildError,
    check_reference_build,
    decision_text,
    early_verdict,
    reference_builds,
    reference_scores,
)
from crisol.domain.evals import EvalItem, EvalResult

NOW = datetime(2026, 12, 22, 9, 0, tzinfo=UTC)


def make_item(item_id: str) -> EvalItem:
    """
    Build a GSM8K item.

    :param str item_id: The id.
    :returns: The item.
    :rtype: EvalItem
    """
    return EvalItem(item_id, "gsm8k", "How many?", final_number=1)


def wanted_for(items: tuple[EvalItem, ...]) -> dict[tuple[str, str], str]:
    """
    Name the hash a stored row must carry for each item.

    :param tuple[EvalItem, ...] items: The items of the run.
    :returns: The hash by suite and item id, `h-<id>`.
    :rtype: dict[tuple[str, str], str]
    """
    return {(item.suite, item.item_id): f"h-{item.item_id}" for item in items}


def make_row(item_id: str, passed: bool, **changes: object) -> EvalResult:
    """
    Build a stored result of the reference model.

    :param str item_id: The item id.
    :param bool passed: The verdict.
    :param object changes: Other fields to set.
    :returns: The result.
    :rtype: EvalResult
    """
    fields: dict[str, object] = {
        "item_id": item_id,
        "suite": "gsm8k",
        "passed": passed,
        "detail": "x",
        "model": "ref",
        "at": NOW,
        "think": False,
        "item_hash": f"h-{item_id}",
        "mode": "quick",
    }
    fields.update(changes)
    return EvalResult(**fields)  # type: ignore[arg-type]


def test_a_candidate_that_cannot_reach_the_reference_is_worse() -> None:
    """
    With 2 passes and 3 items left the best is 5, below a reference of 6.

    :returns: None when the verdict is WORSE.
    :rtype: None
    """
    assert early_verdict(2, 3, 6) is EarlyVerdict.WORSE


def test_a_candidate_that_can_still_reach_the_reference_is_open() -> None:
    """
    With 2 passes and 4 items left the best is 6, equal to the reference.

    :returns: None when there is no verdict yet.
    :rtype: None
    """
    assert early_verdict(2, 4, 6) is None


def test_a_candidate_at_the_reference_already_matches_it() -> None:
    """
    At the reference score the candidate cannot end below it.

    :returns: None when the verdict is MATCHES, also with items left.
    :rtype: None
    """
    assert early_verdict(6, 4, 6) is EarlyVerdict.MATCHES
    assert early_verdict(7, 0, 6) is EarlyVerdict.MATCHES


def test_a_reference_of_zero_is_matched_at_once() -> None:
    """
    No candidate scores below zero, so the verdict needs no item.

    :returns: None when the verdict is MATCHES with zero passes.
    :rtype: None
    """
    assert early_verdict(0, 5, 0) is EarlyVerdict.MATCHES


def test_the_decision_text_says_where_it_was_decided() -> None:
    """
    Both verdicts say "stopped early at n=<item> of <total>"; one decided by
    the last item says so instead.

    :returns: None when the texts carry the stated phrases.
    :rtype: None
    """
    worse = decision_text(EarlyVerdict.WORSE, 7, 30)
    assert worse == "worse than the reference; stopped early at n=7 of 30"
    matches = decision_text(EarlyVerdict.MATCHES, 9, 30)
    assert matches == (
        "at least as good on this sample; stopped early at n=9 of 30"
    )
    last = decision_text(EarlyVerdict.MATCHES, 30, 30)
    assert last == "at least as good on this sample; decided at the last item"


def test_the_stop_decides_a_suite_after_the_item_that_settles_it() -> None:
    """
    A reference of 2 over 3 items: two fails leave one item, so the best
    is 1 and the suite is decided worse; another suite is not affected.

    :returns: None when the verdict comes at the second item and only for
        that suite.
    :rtype: None
    """
    stop = EarlyStop({"gsm8k": 2}, {"gsm8k": 3})
    assert stop.note("gsm8k", False, 1) == ""
    assert not stop.decided("gsm8k")
    assert stop.note("gsm8k", False, 2) == decision_text(
        EarlyVerdict.WORSE, 2, 3
    )
    assert stop.decided("gsm8k")
    assert not stop.decided("ifeval")


def test_the_stop_counts_passes_to_match() -> None:
    """
    Two passes against a reference of 2 decide the suite as matching.

    :returns: None when the second pass gives the matching text.
    :rtype: None
    """
    stop = EarlyStop({"gsm8k": 2}, {"gsm8k": 5})
    assert stop.note("gsm8k", True, 1) == ""
    assert stop.note("gsm8k", True, 2) == decision_text(
        EarlyVerdict.MATCHES, 2, 5
    )


def test_a_suite_without_a_reference_is_never_decided() -> None:
    """
    A suite the reference map does not name runs to its end.

    :returns: None when no text comes and the suite stays open.
    :rtype: None
    """
    stop = EarlyStop({}, {"gsm8k": 2})
    assert stop.note("gsm8k", False, 1) == ""
    assert stop.note("gsm8k", False, 2) == ""
    assert not stop.decided("gsm8k")


def test_the_reference_score_counts_the_passes_on_these_items() -> None:
    """
    Only the rows of the reference model, with the same thinking switch
    and the items asked for, count; the last row of an item wins.

    :returns: None when the score is the passes of those rows.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"), make_item("c"))
    rows = (
        make_row("a", False),
        make_row("a", True),
        make_row("b", True),
        make_row("c", True, model="other"),
        make_row("c", True, think=True),
        make_row("c", False, preset="p"),
        make_row("c", True),
        make_row("z", True),
    )
    assert reference_scores(
        rows, "ref", False, wanted_for(items), "quick"
    ) == {"gsm8k": 3}


def test_the_reference_score_keeps_presets_apart() -> None:
    """
    `ref:p` reads only the rows of that preset.

    :returns: None when the preset rows are the only ones counted.
    :rtype: None
    """
    items = (make_item("a"),)
    rows = (make_row("a", True), make_row("a", False, preset="p"))
    assert reference_scores(
        rows, "ref:p", False, wanted_for(items), "quick"
    ) == {"gsm8k": 0}


def test_a_reference_missing_an_item_is_an_error_that_says_so() -> None:
    """
    No stored rows for the sample cannot give a bound.

    :returns: None when ValueError names the model and the suite.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"))
    with pytest.raises(ValueError, match=r"ref.*1 of 2 gsm8k"):
        reference_scores(
            (make_row("a", True),), "ref", False, wanted_for(items), "quick"
        )
    with pytest.raises(ValueError, match="same items and budget"):
        reference_scores((), "ref", False, wanted_for(items), "quick")


def test_a_run_stopped_early_is_never_a_reference_score() -> None:
    """
    Rows marked `quick-stopped` cover part of the sample, so they are
    ignored and the reference is then missing those items.

    :returns: None when only the quick rows count and a reference with
        stopped rows alone is refused.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"))
    stopped = make_row("a", True, mode="quick-stopped")
    rows = (
        make_row("a", False, mode="quick"),
        stopped,
        make_row("b", True, mode="quick"),
    )
    assert reference_scores(
        rows, "ref", False, wanted_for(items), "quick"
    ) == {"gsm8k": 1}
    with pytest.raises(ValueError, match="same items and budget"):
        reference_scores((stopped,), "ref", False, wanted_for(items), "quick")


def test_the_reference_must_have_the_same_items_and_the_same_mode() -> None:
    """
    A row whose item hash differs (another prompt, budget or scoring
    input) or whose mode is not the run's does not count.

    :returns: None when only the matching rows are scored and a reference
        with none is refused.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"))
    rows = (
        make_row("a", True),
        make_row("b", True, item_hash="old"),
        make_row("b", False, mode="full"),
        make_row("b", True, mode=""),
    )
    wanted = wanted_for(items)
    with pytest.raises(ValueError, match=r"1 of 2 gsm8k"):
        reference_scores(rows, "ref", False, wanted, "quick")
    full = (
        make_row("a", True, mode="full"),
        make_row("b", False, mode="full"),
    )
    assert reference_scores(full, "ref", False, wanted, "full") == {"gsm8k": 1}
    with pytest.raises(ValueError, match="same items and budget"):
        reference_scores(rows[1:], "ref", False, wanted, "quick")


def test_the_message_for_a_partial_reference_says_to_run_it_again() -> None:
    """
    Both refusals tell the user the exact command to run.

    :returns: None when the partial-rows message ends with the advice.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"))
    with pytest.raises(ValueError, match=r"run it again with --quick"):
        reference_scores(
            (make_row("a", True),), "ref", False, wanted_for(items), "quick"
        )


def test_the_refusals_name_the_mode_of_the_run() -> None:
    """
    Both refusals tell a full run to run the reference in full, not with
    `--quick`, and a quick run to use `--quick`.

    :returns: None when each mode appears in its own advice only.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"))
    wanted = wanted_for(items)
    partial = (make_row("a", True, mode="full"),)
    with pytest.raises(ValueError, match="run it again in full") as full:
        reference_scores(partial, "ref", False, wanted, "full")
    assert "--quick" not in str(full.value)
    with pytest.raises(ValueError, match="run it first in full") as none:
        reference_scores((), "ref", False, wanted, "full")
    assert "--quick" not in str(none.value)
    with pytest.raises(ValueError, match="run it first with --quick"):
        reference_scores((), "ref", False, wanted, "quick")


def test_the_reference_builds_are_those_of_the_rows_that_count() -> None:
    """
    Only the last matching row of each item gives a build; rows that do
    not count (other model, other mode) are not read.

    :returns: None when the set holds the builds of the counted rows.
    :rtype: None
    """
    items = (make_item("a"), make_item("b"))
    rows = (
        make_row("a", True, server_build="b1"),
        make_row("a", True, server_build="b2"),
        make_row("b", True, server_build="b2"),
        make_row("b", True, server_build="b9", model="other"),
        make_row("b", True, server_build="b8", mode="full"),
    )
    assert reference_builds(
        rows, "ref", False, wanted_for(items), "quick"
    ) == frozenset({"b2"})


def test_the_same_build_passes_the_check() -> None:
    """
    A reference run on exactly the current build is accepted.

    :returns: None when nothing is raised.
    :rtype: None
    """
    check_reference_build(frozenset({"b1"}), "b1")


def test_another_build_is_refused_naming_both() -> None:
    """
    Another build is refused; the text names both and says what to do.

    :returns: None when the error names the builds and the advice.
    :rtype: None
    """
    with pytest.raises(ReferenceBuildError, match=r"b0.*b1") as error:
        check_reference_build(frozenset({"b0"}), "b1")
    assert "run the reference again" in str(error.value)


def test_a_mixed_or_unknown_build_is_refused() -> None:
    """
    Rows of two builds, a row with no build and a server with no build
    are all refused, and the text says the build is unknown when it is.

    :returns: None when each case raises.
    :rtype: None
    """
    with pytest.raises(ReferenceBuildError, match="b1, b2"):
        check_reference_build(frozenset({"b1", "b2"}), "b1")
    with pytest.raises(ReferenceBuildError, match="unknown"):
        check_reference_build(frozenset({""}), "b1")
    with pytest.raises(ReferenceBuildError, match="unknown"):
        check_reference_build(frozenset({"b1"}), "")
