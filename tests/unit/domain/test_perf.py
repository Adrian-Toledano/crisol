"""Tests for the performance records.

The file is ordered tests only.
"""

import pytest

from crisol.domain.perf import (
    PROBE_GROUPS,
    PROBE_STATUSES,
    PerfProbe,
    PerfSample,
    PerfSummary,
)


def make_summary(**changes: object) -> PerfSummary:
    """
    Build a valid summary, overriding some fields.

    :param object changes: Field values to replace.
    :returns: A summary.
    :rtype: PerfSummary
    """
    fields: dict[str, object] = {
        "probe": "cli.help",
        "group": "cli",
        "n": 3,
        "warmup": 1,
        "min_s": 1.0,
        "median_s": 2.0,
        "max_s": 3.0,
    }
    fields.update(changes)
    return PerfSummary(**fields)  # type: ignore[arg-type]


def test_probe_groups_and_statuses_are_fixed() -> None:
    """
    The vocabularies match the plan.

    :returns: None. A pass means the groups and statuses are the plan's.
    :rtype: None
    """
    assert PROBE_GROUPS == ("cli", "stack", "memory", "tooling")
    assert PROBE_STATUSES == ("ok", "partial", "failed", "refused")


def test_probe_keeps_its_fields() -> None:
    """
    A probe names what is timed and whether it needs the GPU.

    :returns: None. A pass means the fields are kept.
    :rtype: None
    """
    probe = PerfProbe(name="stack.load", group="stack", needs_gpu=True)

    assert (probe.name, probe.group, probe.needs_gpu) == (
        "stack.load",
        "stack",
        True,
    )


def test_probe_rejects_a_blank_name() -> None:
    """
    A probe needs a name.

    :returns: None. A pass means a blank name raises.
    :rtype: None
    """
    with pytest.raises(ValueError, match="name"):
        PerfProbe(name=" ", group="cli", needs_gpu=False)


def test_probe_rejects_an_unknown_group() -> None:
    """
    A probe belongs to a known group.

    :returns: None. A pass means an unknown group raises.
    :rtype: None
    """
    with pytest.raises(ValueError, match="group"):
        PerfProbe(name="x", group="other", needs_gpu=False)


def test_sample_defaults_to_unknown_memory() -> None:
    """
    A sample holds one timing and leaves memory unknown by default.

    :returns: None. A pass means memory fields default to None.
    :rtype: None
    """
    sample = PerfSample(seconds=0.5)

    assert (sample.seconds, sample.rss_peak_mb, sample.vram_mb) == (
        0.5,
        None,
        None,
    )


def test_sample_rejects_negative_values() -> None:
    """
    Time and memory cannot be negative.

    :returns: None. A pass means each negative value raises.
    :rtype: None
    """
    with pytest.raises(ValueError, match="seconds"):
        PerfSample(seconds=-0.1)
    with pytest.raises(ValueError, match="rss_peak_mb"):
        PerfSample(seconds=1.0, rss_peak_mb=-1.0)
    with pytest.raises(ValueError, match="vram_mb"):
        PerfSample(seconds=1.0, vram_mb=-1)


def test_summary_defaults() -> None:
    """
    A summary is ok and has no note unless said otherwise.

    :returns: None. A pass means the defaults are ok, empty, None.
    :rtype: None
    """
    summary = make_summary()

    assert (summary.status, summary.note) == ("ok", "")
    assert (summary.rss_peak_mb, summary.vram_mb) == (None, None)


def test_summary_accepts_equal_range() -> None:
    """
    One sample gives min, median and max equal.

    :returns: None. A pass means equal values are valid.
    :rtype: None
    """
    summary = make_summary(n=1, warmup=0, min_s=1.0, median_s=1.0, max_s=1.0)

    assert summary.n == 1


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"probe": " "}, "probe"),
        ({"group": "other"}, "group"),
        ({"n": 0}, "n"),
        ({"warmup": -1}, "warmup"),
        ({"min_s": -1.0, "median_s": 0.0}, "min_s"),
        ({"median_s": 0.5}, "order"),
        ({"max_s": 1.5}, "order"),
        ({"status": "weird"}, "status"),
    ],
)
def test_summary_rejects_invalid_values(
    changes: dict[str, object], field: str
) -> None:
    """
    Each invalid value raises and the message names the field.

    :param dict changes: The fields to replace.
    :param str field: The word the message must contain.
    :returns: None. A pass means the summary is refused.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        make_summary(**changes)
