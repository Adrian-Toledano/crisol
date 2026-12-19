"""Tests for the bench report rows (no rich, no files).

The file is ordered constants, functions, then tests.
"""

from datetime import UTC, datetime, timedelta

from crisol.application.bench.report import ReportRow, build_report
from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def make_result(
    model: str = "m1",
    case: str = "short",
    preset: str = "",
    gen: float | None = 20.0,
    prompt: float | None = 100.0,
    vram: int | None = 5000,
    minutes: int = 0,
    fingerprint: str = "abc",
    think: bool | None = False,
    repeats: int = 3,
    spread: float | None = 2.0,
) -> BenchResult:
    """
    Build a result, `minutes` after a fixed time.

    :param str model: The runtime id.
    :param str case: The case name.
    :param str preset: The preset name.
    :param float | None gen: Generation speed.
    :param float | None prompt: Prompt speed.
    :param int | None vram: VRAM after the case in MiB.
    :param int minutes: Minutes after the fixed start time.
    :param str fingerprint: The flags fingerprint.
    :param bool | None think: The thinking switch.
    :param int repeats: The repeat count.
    :param float | None spread: Generation spread in percent.
    :returns: The result.
    :rtype: BenchResult
    """
    timings = Timings(prompt, gen, timedelta(milliseconds=250))
    return BenchResult(
        model,
        case,
        timings,
        vram,
        fingerprint,
        NOW + timedelta(minutes=minutes),
        think=think,
        preset=preset,
        repeats=repeats,
        gen_spread_pct=spread,
    )


def test_latest_run_per_combination_is_kept() -> None:
    """
    Two runs of one combination give one row, the newer one.

    :returns: None; a pass means 21.0 is the only row.
    :rtype: None
    """
    old = make_result(gen=20.0, minutes=0)
    new = make_result(gen=21.0, minutes=5)
    rows = build_report((new, old))
    assert [row.gen_tps for row in rows] == [21.0]


def test_all_lists_every_run_oldest_first() -> None:
    """
    With show_all both runs appear, in time order.

    :returns: None; a pass means both speeds, oldest first.
    :rtype: None
    """
    old = make_result(gen=20.0, minutes=0)
    new = make_result(gen=21.0, minutes=5)
    rows = build_report((new, old), show_all=True)
    assert [row.gen_tps for row in rows] == [20.0, 21.0]


def test_fingerprint_think_and_case_make_separate_rows() -> None:
    """
    A different fingerprint, think switch or case is its own row.

    :returns: None; a pass means four rows.
    :rtype: None
    """
    results = (
        make_result(),
        make_result(fingerprint="other"),
        make_result(think=True),
        make_result(case="long"),
    )
    assert len(build_report(results)) == 4


def test_preset_row_shows_difference_against_the_base() -> None:
    """
    A preset row carries the generation change in percent and the VRAM
    change in MiB against the base row of the same case.

    :returns: None; a pass means +25 percent and +300 MiB.
    :rtype: None
    """
    base = make_result(gen=20.0, vram=5000, fingerprint="b")
    preset = make_result(
        model="m1:fast",
        preset="fast",
        gen=25.0,
        vram=5300,
        fingerprint="p",
        minutes=1,
    )
    rows = build_report((base, preset))
    by_preset = {row.preset: row for row in rows}
    assert by_preset["fast"].gen_delta_pct == 25.0
    assert by_preset["fast"].vram_delta_mb == 300
    assert by_preset[""].gen_delta_pct is None
    assert by_preset[""].vram_delta_mb is None


def test_base_and_preset_rows_show_the_base_id_and_blank_preset() -> None:
    """
    The model column holds the base id; the base row has a blank preset,
    even for an old row whose model is `base:preset` with no preset cell.

    :returns: None; a pass means ("m1", "") and ("m1", "fast").
    :rtype: None
    """
    base = make_result()
    legacy = make_result(model="m1:fast", preset="")
    rows = build_report((base, legacy))
    assert [(row.model, row.preset) for row in rows] == [
        ("m1", ""),
        ("m1", "fast"),
    ]


def test_no_base_row_means_no_difference() -> None:
    """
    A preset without a base run for the same case has no difference.

    :returns: None; a pass means both differences are None.
    :rtype: None
    """
    other_case = make_result(case="long")
    preset = make_result(model="m1:fast", preset="fast")
    row = build_report((other_case, preset))[1]
    assert (row.gen_delta_pct, row.vram_delta_mb) == (None, None)


def test_difference_ignores_a_base_run_made_after_the_preset() -> None:
    """
    The base used is the newest one not later than the preset run.

    :returns: None; a pass means the older base is the reference.
    :rtype: None
    """
    old_base = make_result(gen=20.0, minutes=0)
    preset = make_result(model="m1:p", preset="p", gen=30.0, minutes=1)
    new_base = make_result(gen=60.0, minutes=9)
    rows = build_report((old_base, preset, new_base))
    row = next(row for row in rows if row.preset == "p")
    assert row.gen_delta_pct == 50.0


def test_unknown_values_give_no_difference_and_no_crash() -> None:
    """
    Unknown speed or VRAM on either side gives None, never an error.

    :returns: None; a pass means None differences and None fields.
    :rtype: None
    """
    base = make_result(gen=None, vram=None, spread=None, prompt=None)
    preset = make_result(model="m1:p", preset="p", gen=10.0, vram=100)
    row = build_report((base, preset))[1]
    assert (row.gen_delta_pct, row.vram_delta_mb) == (None, None)


def test_prompt_speed_only_for_the_long_case() -> None:
    """
    The prompt speed is kept for `long` and dropped for other cases.

    :returns: None; a pass means 100.0 for long and None for short.
    :rtype: None
    """
    rows = build_report((make_result(case="short"), make_result(case="long")))
    by_case = {row.case: row.prompt_tps for row in rows}
    assert by_case == {"long": 100.0, "short": None}


def test_noisy_when_one_repeat_or_spread_above_ten() -> None:
    """
    One repeat or a spread above 10 percent is noisy; 10 exactly is not.

    :returns: None; a pass means the flags match each case.
    :rtype: None
    """
    results = (
        make_result(case="a", repeats=1, spread=None),
        make_result(case="b", repeats=3, spread=10.1),
        make_result(case="c", repeats=3, spread=10.0),
        make_result(case="d", repeats=3, spread=None),
    )
    rows = build_report(results)
    assert {row.case: row.noisy for row in rows} == {
        "a": True,
        "b": True,
        "c": False,
        "d": False,
    }


def test_model_filter_keeps_the_base_for_the_difference() -> None:
    """
    Filtering on the base id keeps its presets; the other model is left
    out, and the difference is still computed.

    :returns: None; a pass means only m1 rows, with a difference.
    :rtype: None
    """
    results = (
        make_result(gen=20.0),
        make_result(model="m1:p", preset="p", gen=30.0),
        make_result(model="m2", gen=99.0),
    )
    rows = build_report(results, models=("m1",))
    assert {row.model for row in rows} == {"m1"}
    assert rows[1].gen_delta_pct == 50.0


def test_a_base_speed_of_zero_gives_no_difference() -> None:
    """
    A base run that measured 0.0 tok/s cannot be a divisor.

    :returns: None; a pass means no difference and no error.
    :rtype: None
    """
    base = make_result(gen=0.0)
    preset = make_result(model="m1:p", preset="p", gen=10.0, minutes=1)
    row = build_report((base, preset))[1]
    assert row.gen_delta_pct is None


def test_difference_uses_the_newest_earlier_base_run() -> None:
    """
    With two base runs before the preset, the newer one is the reference.

    :returns: None; a pass means the difference is against 20.0, not 10.0.
    :rtype: None
    """
    first = make_result(gen=10.0, minutes=0, fingerprint="a")
    second = make_result(gen=20.0, minutes=1, fingerprint="b")
    preset = make_result(model="m1:p", preset="p", gen=30.0, minutes=2)
    rows = build_report((first, second, preset))
    row = next(row for row in rows if row.preset == "p")
    assert row.gen_delta_pct == 50.0


def test_two_repeats_with_a_small_spread_are_not_noisy() -> None:
    """
    Only one repeat is noisy by count; two with a low spread are fine, and
    a spread just above the limit is noisy.

    :returns: None; a pass means two repeats at 2 and 10.0 are quiet and
        10.01 is noisy.
    :rtype: None
    """
    results = (
        make_result(case="a", repeats=2, spread=2.0),
        make_result(case="b", repeats=2, spread=10.0),
        make_result(case="c", repeats=2, spread=10.01),
    )
    rows = build_report(results)
    assert {row.case: row.noisy for row in rows} == {
        "a": False,
        "b": False,
        "c": True,
    }


def test_a_full_model_id_filter_keeps_only_that_preset_row() -> None:
    """
    `alpha:fast` keeps the fast preset row, not the base or other presets.

    :returns: None; a pass means one row, the fast preset of alpha.
    :rtype: None
    """
    results = (
        make_result(model="alpha"),
        make_result(model="alpha:fast", preset="fast", minutes=1),
        make_result(model="alpha:slow", preset="slow", minutes=2),
    )
    rows = build_report(results, models=["alpha:fast"])
    assert [(row.model, row.preset) for row in rows] == [("alpha", "fast")]


def test_every_field_of_a_row_comes_from_its_own_source() -> None:
    """
    A result with a different value in every field gives a row that holds
    each one in the right place, with the differences against the base.

    :returns: None; a pass means the whole row equals the expected one.
    :rtype: None
    """
    base = make_result(
        model="alpha", case="long", gen=20.0, vram=5000, minutes=0
    )
    when = NOW + timedelta(minutes=7)
    result = BenchResult(
        "alpha:fast",
        "long",
        Timings(111.5, 25.0, timedelta(milliseconds=340)),
        5300,
        "fpX",
        when,
        think=False,
        ctx=4096,
        preset="fast",
        vram_baseline_mb=1200,
        server_build="b42-abc",
        repeats=4,
        gen_spread_pct=3.5,
        prompt_spread_pct=4.5,
        wall_ttft_s=0.77,
        load_s=8.8,
    )
    row = next(r for r in build_report((base, result)) if r.preset == "fast")
    assert row == ReportRow(
        model="alpha",
        preset="fast",
        case="long",
        fingerprint="fpX",
        think=False,
        gen_tps=25.0,
        gen_spread_pct=3.5,
        prompt_tps=111.5,
        prompt_eval_s=0.34,
        wall_ttft_s=0.77,
        load_s=8.8,
        vram_mb=5300,
        vram_baseline_mb=1200,
        repeats=4,
        server_build="b42-abc",
        at=when,
        gen_delta_pct=25.0,
        vram_delta_mb=300,
        noisy=False,
    )


def test_rows_are_sorted_by_model_preset_case_think_fingerprint_time() -> None:
    """
    Each sort key is stronger than the ones after it: the preset comes
    before the case, the case before the think switch, the think switch
    before the fingerprint, and the fingerprint before the time.

    :returns: None; a pass means the exact order of the listed runs.
    :rtype: None
    """
    results = (
        make_result(case="z", fingerprint="a"),
        make_result(model="m1:p", preset="p", case="a", fingerprint="a"),
        make_result(case="b", think=True, fingerprint="a"),
        make_result(case="b", think=None, fingerprint="z"),
        make_result(case="b", think=False, fingerprint="m"),
        make_result(case="c", fingerprint="b", minutes=1),
        make_result(case="c", fingerprint="a", minutes=9),
        make_result(case="c", fingerprint="a", minutes=2),
    )
    rows = build_report(results, show_all=True)
    keys = [
        (row.preset, row.case, row.think, row.fingerprint, row.at)
        for row in rows
    ]
    assert keys == [
        ("", "b", None, "z", NOW),
        ("", "b", False, "m", NOW),
        ("", "b", True, "a", NOW),
        ("", "c", False, "a", NOW + timedelta(minutes=2)),
        ("", "c", False, "a", NOW + timedelta(minutes=9)),
        ("", "c", False, "b", NOW + timedelta(minutes=1)),
        ("", "z", False, "a", NOW),
        ("p", "a", False, "a", NOW),
    ]


def test_a_base_speed_between_zero_and_one_still_gives_a_difference() -> None:
    """
    Only a speed of zero or less is refused as a divisor.

    :returns: None; a pass means 0.5 to 1.0 is +100 percent.
    :rtype: None
    """
    base = make_result(gen=0.5)
    preset = make_result(model="m1:p", preset="p", gen=1.0, minutes=1)
    row = build_report((base, preset))[1]
    assert row.gen_delta_pct == 100.0
