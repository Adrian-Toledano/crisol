"""Tests for the eval report rows: latest runs, ranges, base differences.

Pure functions over `EvalResult` lists, no files and no rich.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from crisol.application.evals.compare import Rate, pass_rate
from crisol.application.evals.report import (
    SMALL_RUN_ITEMS,
    build_eval_report,
    eval_ids,
    find_run,
    last_build,
    margin_line,
    ranges_meet,
)
from crisol.application.evals.runner import TRUNCATED_PREFIX
from crisol.domain.evals import EvalResult

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def make_run(
    model: str = "alpha",
    preset: str = "",
    suite: str = "gsm8k",
    passes: int = 5,
    n: int = 10,
    minutes: int = 0,
    think: bool | None = False,
    tokens: int | None = 100,
    build: str = "b1-abc",
) -> list[EvalResult]:
    """
    Build the results of one run: `passes` of `n` items passed.

    :param str model: The base model id.
    :param str preset: The preset name.
    :param str suite: The suite.
    :param int passes: Items that passed (the first ones).
    :param int n: Items in the run.
    :param int minutes: Minutes after a fixed time.
    :param bool | None think: The thinking switch.
    :param int | None tokens: Completion tokens of each item.
    :param str build: The server build.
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
            think=think,
            completion_tokens=tokens,
            server_build=build,
        )
        for index in range(n)
    ]


def test_the_latest_run_of_each_combination_is_kept() -> None:
    """
    Each run id is a run, and only the newest run of
    the same model, preset, think and suite shows.

    :returns: Nothing. Passes when one row holds the second run's count.
    :rtype: None
    """
    first = make_run(passes=2, minutes=0)
    second = make_run(passes=8, minutes=5)
    rows = build_eval_report([*first, *second])
    assert [(r.rate.passes, r.rate.n) for r in rows] == [(8, 10)]


def test_runs_with_different_ids_are_split_even_on_different_items() -> None:
    """
    A run is told by its run id, not by repeated item ids: two runs of one
    combination over different items stay two runs, and the rows of one
    run id stay together even when its item ids repeat across suites.

    :returns: Nothing. Passes when two runs show, with their own counts.
    :rtype: None
    """
    head = make_run(passes=5, n=5, minutes=0)
    tail = [
        replace(r, item_id=f"j{r.item_id}", passed=False)
        for r in make_run(passes=0, n=5, minutes=5)
    ]
    rows = build_eval_report([*head, *tail], show_all=True)
    assert [(r.rate.passes, r.rate.n) for r in rows] == [(5, 5), (0, 5)]


def test_all_lists_every_run_oldest_first() -> None:
    """
    With `show_all` every run is a row.

    :returns: Nothing. Passes when both runs show, in file order.
    :rtype: None
    """
    first = make_run(passes=2, minutes=0)
    second = make_run(passes=8, minutes=5)
    rows = build_eval_report([*first, *second], show_all=True)
    assert [r.rate.passes for r in rows] == [2, 8]


def test_runs_that_differ_in_think_suite_or_preset_are_separate() -> None:
    """
    Each combination keeps its own latest run.

    :returns: Nothing. Passes when four rows show.
    :rtype: None
    """
    results = [
        *make_run(think=False),
        *make_run(think=None),
        *make_run(suite="ifeval"),
        *make_run(preset="fast"),
    ]
    assert len(build_eval_report(results)) == 4


def test_a_row_carries_the_rate_range_tokens_build_and_time() -> None:
    """
    The row holds the Wilson rate of the run, the mean of the known token
    counts, the build, and the time of the run.

    :returns: Nothing. Passes when each value is that of the run.
    :rtype: None
    """
    run = make_run(passes=5, n=10, tokens=100, minutes=3)
    row = build_eval_report(run)[0]
    assert row.rate == pass_rate(run)
    assert row.mean_tokens == 100.0
    assert row.server_build == "b1-abc"
    assert row.at == NOW + timedelta(minutes=3)


def test_mean_tokens_ignores_unknown_counts_and_is_none_without_any() -> None:
    """
    Unknown token counts are left out of the mean; with none known the
    mean is unknown.

    :returns: Nothing. Passes for a mixed run and an all-unknown run.
    :rtype: None
    """
    mixed = make_run(n=4, tokens=10)
    mixed[0] = EvalResult(
        "i0",
        "gsm8k",
        True,
        "d",
        "alpha",
        NOW,
        think=False,
        completion_tokens=40,
        run_id="run-0",
    )
    mixed[1] = EvalResult(
        "i1",
        "gsm8k",
        True,
        "d",
        "alpha",
        NOW,
        think=False,
        completion_tokens=None,
        run_id="run-0",
    )
    assert build_eval_report(mixed)[0].mean_tokens == 20.0
    unknown = make_run(tokens=None)
    assert build_eval_report(unknown)[0].mean_tokens is None


def test_a_preset_row_shows_points_against_the_base_run() -> None:
    """
    The difference is in percentage points of the pass rate against the
    newest base run not later than the preset run; the base has none.

    :returns: Nothing. Passes when the preset is +30.0 and the base None.
    :rtype: None
    """
    base = make_run(passes=4, n=10, minutes=0)
    late_base = make_run(passes=9, n=10, minutes=30)
    preset = make_run(preset="fast", passes=7, n=10, minutes=10)
    rows = build_eval_report([*base, *preset, *late_base])
    by_preset = {r.preset: r for r in rows}
    assert by_preset["fast"].delta_points == pytest.approx(30.0)
    assert by_preset[""].delta_points is None


def test_no_base_run_means_no_difference() -> None:
    """
    A preset without a base run of the same suite and think has no
    difference and no overlap claim.

    :returns: Nothing. Passes when both are unknown.
    :rtype: None
    """
    preset = make_run(preset="fast")
    other_suite = make_run(suite="ifeval")
    row = next(
        r
        for r in build_eval_report([*preset, *other_suite])
        if r.preset == "fast"
    )
    assert row.delta_points is None
    assert row.overlaps is None


def test_overlap_is_flagged_only_when_the_ranges_meet() -> None:
    """
    Close rates on few items have overlapping ranges; far rates on many do
    not.

    :returns: Nothing. Passes when the first pair overlaps, the second not.
    :rtype: None
    """
    near = [
        *make_run(passes=5, n=10),
        *make_run(preset="fast", passes=6, n=10, minutes=1),
    ]
    far = [
        *make_run(passes=10, n=200),
        *make_run(preset="fast", passes=180, n=200, minutes=1),
    ]
    assert build_eval_report(near)[1].overlaps is True
    assert build_eval_report(far)[1].overlaps is False


def test_filters_by_model_id_or_base_and_by_suite() -> None:
    """
    `models` keeps a base (and its presets) or one full id; `suites` keeps
    the named suites. Differences still use the unfiltered base.

    :returns: Nothing. Passes for each filter.
    :rtype: None
    """
    results = [
        *make_run("alpha"),
        *make_run("alpha", preset="fast", minutes=1),
        *make_run("beta", suite="ifeval", minutes=2),
    ]
    both = build_eval_report(results, models=("alpha",))
    assert [(r.model, r.preset) for r in both] == [
        ("alpha", ""),
        ("alpha", "fast"),
    ]
    one = build_eval_report(results, models=("alpha:fast",))
    assert [r.preset for r in one] == ["fast"]
    assert one[0].delta_points == 0.0
    assert [
        r.model for r in build_eval_report(results, suites=("ifeval",))
    ] == ["beta"]


def test_small_runs_are_marked() -> None:
    """
    A run below `SMALL_RUN_ITEMS` items is small; one at the limit is not.

    :returns: Nothing. Passes at the boundary.
    :rtype: None
    """
    small = build_eval_report(make_run(n=SMALL_RUN_ITEMS - 1))[0]
    enough = build_eval_report(make_run(n=SMALL_RUN_ITEMS))[0]
    assert small.small is True
    assert enough.small is False
    assert SMALL_RUN_ITEMS == 30


def test_eval_ids_lists_each_full_id_once_sorted() -> None:
    """
    The ids are `model` or `model:preset`, once each, in sorted order.

    :returns: Nothing. Passes when repeats and suites are folded together.
    :rtype: None
    """
    results = [
        *make_run("beta"),
        *make_run("alpha", preset="fast"),
        *make_run("alpha", suite="ifeval"),
        *make_run("alpha", preset="fast", minutes=3),
    ]
    assert eval_ids(results) == ("alpha", "alpha:fast", "beta")


def test_find_run_takes_the_newest_run_of_an_id_and_suite() -> None:
    """
    The newest run in file order wins, whatever its think switch; a base id
    does not match its presets, and another suite does not match.

    :returns: Nothing. Passes for the run found and for the misses.
    :rtype: None
    """
    old = make_run(passes=2)
    new = make_run(passes=9, think=None, minutes=1)
    preset = make_run(preset="fast", passes=5, minutes=2)
    results = [*old, *new, *preset]
    found = find_run(results, "alpha", "gsm8k")
    assert found is not None
    assert found.results == tuple(new)
    other = find_run(results, "alpha:fast", "gsm8k")
    assert other is not None
    assert other.results == tuple(preset)
    assert find_run(results, "alpha", "ifeval") is None
    assert find_run(results, "beta", "gsm8k") is None


def test_a_row_keeps_the_think_switch_of_its_run() -> None:
    """
    The think switch shows in the row, as set, on or off or unknown.

    :returns: Nothing. Passes when each row carries its run's switch.
    :rtype: None
    """
    results = [
        *make_run(think=True),
        *make_run(think=False),
        *make_run(think=None),
    ]
    rows = build_eval_report(results)
    assert {row.think for row in rows} == {True, False, None}


def test_rows_of_one_model_are_ordered_by_think_none_off_then_on() -> None:
    """
    The same model, preset and suite lists unknown, off, then on.

    :returns: Nothing. Passes when the order is None, False, True.
    :rtype: None
    """
    results = [
        *make_run(think=True),
        *make_run(think=None),
        *make_run(think=False),
    ]
    rows = build_eval_report(results)
    assert [row.think for row in rows] == [None, False, True]


def test_a_base_run_of_the_same_moment_is_the_base_of_a_preset_run() -> None:
    """
    The base run that finished at the same time counts as not later.

    :returns: Nothing. Passes when the preset row has a difference.
    :rtype: None
    """
    base = make_run(passes=5, minutes=3)
    preset = make_run(preset="fast", passes=8, minutes=3)
    rows = build_eval_report([*base, *preset])
    fast = next(row for row in rows if row.preset == "fast")
    assert fast.delta_points == pytest.approx(30.0)


def test_ranges_that_only_touch_still_meet() -> None:
    """
    Ends count: a range ending where the other starts meets it.

    :returns: Nothing. Passes for touching ranges both ways and fails for
        a gap.
    :rtype: None
    """
    left = Rate(passes=1, n=2, rate=0.5, low=0.1, high=0.4)
    right = Rate(passes=1, n=2, rate=0.5, low=0.4, high=0.9)
    apart = Rate(passes=1, n=2, rate=0.5, low=0.5, high=0.9)
    assert ranges_meet(left, right) is True
    assert ranges_meet(right, left) is True
    assert ranges_meet(left, apart) is False
    assert ranges_meet(apart, left) is False


def test_last_build_is_the_last_known_one() -> None:
    """
    Unknown builds are skipped and the newest known one is taken.

    :returns: Nothing. Passes with two builds, a gap, and none.
    :rtype: None
    """
    run = make_run(n=3, build="")
    first = replace(run[0], server_build="b1")
    second = replace(run[1], server_build="b2")
    third = replace(run[2], server_build="b3")
    assert last_build([first, second, run[2]]) == "b2"
    assert last_build([first, second, third]) == "b3"
    assert last_build([second, first]) == "b1"
    assert last_build(run) == ""


def test_the_base_is_the_last_of_the_runs_not_later_than_the_preset() -> None:
    """
    With two earlier base runs the second one is the base; a third one
    that finished later is left out.

    :returns: Nothing. Passes when the difference is against the second.
    :rtype: None
    """
    first = make_run(passes=2, minutes=0)
    second = make_run(passes=4, minutes=5)
    late = make_run(passes=9, minutes=30)
    preset = make_run(preset="fast", passes=7, minutes=10)
    rows = build_eval_report([*first, *second, *preset, *late])
    fast = next(row for row in rows if row.preset == "fast")
    assert fast.delta_points == pytest.approx(30.0)


def test_the_date_of_a_run_is_its_latest_result_time() -> None:
    """
    The time of a run is the maximum of its results, whatever the order.

    :returns: Nothing. Passes when the row has the latest time.
    :rtype: None
    """
    run = make_run(n=3)
    later = NOW + timedelta(minutes=9)
    shuffled = [replace(run[0], at=later), run[1], run[2]]
    assert build_eval_report(shuffled)[0].at == later


def test_rows_are_ordered_by_model_preset_suite_then_think() -> None:
    """
    Models first, then the base before its presets, then suites.

    :returns: Nothing. Passes when the rows come in that order.
    :rtype: None
    """
    results = [
        *make_run(model="beta", suite="gsm8k"),
        *make_run(model="alpha", preset="fast", suite="gsm8k"),
        *make_run(model="alpha", suite="ifeval"),
        *make_run(model="alpha", suite="gsm8k"),
        *make_run(model="alpha", preset="fast", suite="bfcl"),
    ]
    rows = build_eval_report(results)
    assert [(r.model, r.preset, r.suite) for r in rows] == [
        ("alpha", "", "gsm8k"),
        ("alpha", "", "ifeval"),
        ("alpha", "fast", "bfcl"),
        ("alpha", "fast", "gsm8k"),
        ("beta", "", "gsm8k"),
    ]


def test_the_margin_line_names_the_sample_size_and_the_range() -> None:
    """
    Specify the margin line of a run that is part of its suite.

    :returns: None when it says n of the total, "sample", and the half of
        the 95 percent range in points.
    :rtype: None
    """
    run = make_run(passes=15, n=30)
    rate = pass_rate(run)
    half = round((rate.high - rate.low) / 2 * 100)
    line = margin_line(run, 97)
    assert line == (
        f"gsm8k sample: n=30 of 97, 95 percent range +-{half} points, "
        "0 truncated"
    )


def test_the_margin_line_does_not_say_sample_for_a_whole_suite() -> None:
    """
    Specify that a run with every item of the suite is not a sample.

    :returns: None when the line has no "sample" and says n=30 of 30.
    :rtype: None
    """
    line = margin_line(make_run(n=30), 30)
    assert "sample" not in line
    assert line.startswith("gsm8k: n=30 of 30, ")


def test_the_margin_line_says_a_suite_was_stopped_early() -> None:
    """
    Specify that rows marked `quick-stopped` give "stopped early at n=12
    of 97" and not "sample".

    :returns: None when the line starts with the stopped-early wording.
    :rtype: None
    """
    run = [replace(r, mode="quick-stopped") for r in make_run(n=12)]
    line = margin_line(run, 97)
    assert line.startswith("gsm8k stopped early at n=12 of 97, ")
    assert "sample" not in line


def test_the_margin_line_counts_the_truncated_replies() -> None:
    """
    Specify that replies cut by the token limit are counted.

    :returns: None when two cut replies out of ten give "2 truncated".
    :rtype: None
    """
    run = make_run(n=10)
    cut = [replace(r, detail=f"{TRUNCATED_PREFIX}{r.detail}") for r in run[:2]]
    line = margin_line([*cut, *run[2:]], 10)
    assert line.endswith(", 2 truncated")


def test_a_quick_and_a_full_run_are_two_rows_and_say_which_is_which() -> None:
    """
    A later quick run does not hide the earlier full run of the same
    model, preset, think switch and suite.

    :returns: Nothing. Passes when both rows show, in time order, with
        their modes.
    :rtype: None
    """
    full = [replace(r, mode="full") for r in make_run(n=10, minutes=0)]
    quick = [replace(r, mode="quick") for r in make_run(n=4, minutes=5)]
    rows = build_eval_report(full + quick)
    assert [(r.mode, r.rate.n) for r in rows] == [("full", 10), ("quick", 4)]


def test_old_rows_without_a_mode_still_group_as_one_run_kind() -> None:
    """
    Rows with an empty mode (old files) keep the earlier behavior: the
    newest of them wins.

    :returns: Nothing. Passes when one row with an empty mode remains.
    :rtype: None
    """
    rows = build_eval_report(make_run(minutes=0) + make_run(minutes=5))
    assert [r.mode for r in rows] == [""]
