"""Tests for min, median and max of repeated timings and importtime parse.

The file is ordered constants, functions, then tests.
"""

import pytest

from crisol.application.perf.stats import (
    ModuleImport,
    empty_summary,
    parse_importtime,
    summarize,
)
from crisol.domain.perf import PerfProbe, PerfSample

PROBE = PerfProbe(name="cli.help", group="cli", needs_gpu=False)
IMPORTTIME = """\
import time: self [us] | cumulative | imported package
import time:       136 |        136 |   _io
import time:        50 |         50 |   marshal
import time:       900 |       1086 | os
a warning that is not a timing line
import time:      2000 |       5000 | crisol.cli
import time:        50 |         70 |   zlib
import time:       bad |        136 |   broken
"""


def samples_of(*seconds: float) -> tuple[PerfSample, ...]:
    """
    Build samples from plain seconds.

    :param float seconds: The wall times.
    :returns: One sample each.
    :rtype: tuple[PerfSample, ...]
    """
    return tuple(PerfSample(seconds=s) for s in seconds)


def test_odd_count_median_is_the_middle_value() -> None:
    """
    Check min, median and max of an unordered odd set.

    :returns: None. A pass means 1.0, 2.0, 9.0 and n of 3.
    :rtype: None
    """
    summary = summarize(PROBE, samples_of(9.0, 1.0, 2.0), warmup=1)
    figures = (summary.min_s, summary.median_s, summary.max_s, summary.n)
    assert figures == (1.0, 2.0, 9.0, 3)
    assert summary.warmup == 1


def test_even_count_median_is_the_mean_of_the_two_middle_values() -> None:
    """
    Check the median of four values is the mean of the middle two.

    :returns: None. A pass means 2.5.
    :rtype: None
    """
    summary = summarize(PROBE, samples_of(4.0, 1.0, 3.0, 2.0), warmup=0)
    assert summary.median_s == 2.5


def test_one_sample_has_equal_figures() -> None:
    """
    Check a single run gives min, median and max the same.

    :returns: None. A pass means all three are 0.75.
    :rtype: None
    """
    summary = summarize(PROBE, samples_of(0.75), warmup=0)
    assert (summary.min_s, summary.median_s, summary.max_s) == (
        0.75,
        0.75,
        0.75,
    )


def test_probe_name_group_status_and_note_are_carried() -> None:
    """
    Check the summary names the probe and keeps status and note.

    :returns: None. A pass means the fields match what was passed.
    :rtype: None
    """
    summary = summarize(
        PROBE, samples_of(1.0), warmup=0, status="partial", note="n"
    )
    assert (summary.probe, summary.group) == ("cli.help", "cli")
    assert (summary.status, summary.note) == ("partial", "n")


def test_memory_is_the_peak_over_the_samples_that_have_it() -> None:
    """
    Check rss and vram take the largest measured value, None when none.

    :returns: None. A pass means 60.0 and 300 with memory, None without.
    :rtype: None
    """
    with_memory = (
        PerfSample(seconds=1.0, rss_peak_mb=50.0, vram_mb=300),
        PerfSample(seconds=2.0),
        PerfSample(seconds=3.0, rss_peak_mb=60.0, vram_mb=200),
    )
    summary = summarize(PROBE, with_memory, warmup=0)
    assert (summary.rss_peak_mb, summary.vram_mb) == (60.0, 300)
    bare = summarize(PROBE, samples_of(1.0), warmup=0)
    assert (bare.rss_peak_mb, bare.vram_mb) == (None, None)


def test_no_samples_are_refused() -> None:
    """
    Check an empty run cannot be summarized.

    :returns: None. A pass means ValueError naming the samples.
    :rtype: None
    """
    with pytest.raises(ValueError, match="samples"):
        summarize(PROBE, (), warmup=0)


def test_importtime_lines_become_modules_sorted_by_own_time() -> None:
    """
    Check parsing keeps names, both times, and sorts by own time.

    :returns: None. A pass means crisol.cli first and os second, with the
        indent stripped and the ties broken by name.
    :rtype: None
    """
    modules = parse_importtime(IMPORTTIME, top=15)
    assert modules[0] == ModuleImport("crisol.cli", 2000, 5000)
    assert modules[1] == ModuleImport("os", 900, 1086)
    tail = [m.module for m in modules[2:]]
    assert tail == ["_io", "marshal", "zlib"]


def test_importtime_skips_the_header_noise_and_unparsable_lines() -> None:
    """
    Check the header, foreign text and a non-numeric line are ignored.

    :returns: None. A pass means 5 modules from 8 lines.
    :rtype: None
    """
    assert len(parse_importtime(IMPORTTIME, top=15)) == 5


def test_importtime_keeps_only_the_top_n() -> None:
    """
    Check the list is cut to `top` entries.

    :returns: None. A pass means the two slowest by own time.
    :rtype: None
    """
    modules = parse_importtime(IMPORTTIME, top=2)
    assert [m.module for m in modules] == ["crisol.cli", "os"]


def test_importtime_of_empty_text_is_empty() -> None:
    """
    Check no timing lines give no modules.

    :returns: None. A pass means an empty tuple.
    :rtype: None
    """
    assert parse_importtime("", top=15) == ()


def test_importtime_ties_are_broken_by_name_not_by_input_order() -> None:
    """
    Check equal own times are listed by module name.

    :returns: None. A pass means "a" before "b" though "b" came first.
    :rtype: None
    """
    text = "import time: 7 | 9 | b\nimport time: 7 | 9 | a\n"
    modules = parse_importtime(text, top=2)
    assert [m.module for m in modules] == ["a", "b"]


def test_importtime_top_below_one_is_refused() -> None:
    """
    Check a `top` of zero cannot silently return nothing.

    :returns: None. A pass means ValueError naming `top`.
    :rtype: None
    """
    with pytest.raises(ValueError, match="top"):
        parse_importtime(IMPORTTIME, top=0)


def test_importtime_skips_a_name_with_a_bar_and_a_bad_cumulative() -> None:
    """
    Check a line with an extra bar or a non-numeric cumulative is skipped.

    :returns: None. A pass means only the well formed line is kept.
    :rtype: None
    """
    text = (
        "import time: 5 | 6 | a|b\n"
        "import time: 5 | x | broken\n"
        "import time: 5 | 6 | fine\n"
    )
    modules = parse_importtime(text, top=5)
    assert modules == (ModuleImport("fine", 5, 6),)


def test_a_summary_without_a_note_has_an_empty_one() -> None:
    """
    :returns: None. A pass means the default note and status are an empty
        text and `ok`.
    :rtype: None
    """
    summary = summarize(PROBE, samples_of(1.0), warmup=0)
    assert (summary.status, summary.note) == ("ok", "")


def test_the_refusal_of_no_samples_says_so() -> None:
    """
    :returns: None. A pass means the error is the whole sentence.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^samples must not be empty$"):
        summarize(PROBE, (), warmup=0)


def test_the_refusal_of_a_low_top_says_what_is_needed() -> None:
    """
    :returns: None. A pass means the error is the whole sentence.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^top must be at least 1$"):
        parse_importtime(IMPORTTIME, top=0)


def test_an_empty_summary_is_one_run_of_zero_seconds() -> None:
    """
    :returns: None. A pass means n is 1, nothing was discarded and every
        time is zero, with the status and the note given.
    :rtype: None
    """
    summary = empty_summary(PROBE, "failed", "why")
    assert (summary.n, summary.warmup) == (1, 0)
    assert (summary.min_s, summary.median_s, summary.max_s) == (0.0,) * 3
    assert (summary.status, summary.note) == ("failed", "why")
