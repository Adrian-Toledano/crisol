"""Tests for the resource probes."""

from crisol.application.perf.resource_probes import (
    children_peak_kb,
    peak_child_rss_mb,
)


def test_peak_child_rss_is_the_reader_value_in_mib() -> None:
    """
    Check the peak is read after the child ran and converted to MiB.

    :returns: None. A pass means the reader was called once after the
        child finished and 2048 KiB became 2.0 MiB.
    :rtype: None
    """
    events: list[str] = []

    def run_child() -> None:
        events.append("run")

    def reader() -> int:
        events.append("read")
        return 2048

    peak = peak_child_rss_mb(run_child, reader)

    assert peak == 2.0
    assert events == ["run", "read"]


def test_peak_child_rss_never_negative_when_peak_did_not_grow() -> None:
    """
    Check a smaller reading than before the run gives the reading itself.

    :returns: None. A pass means the result is the value read after the
        run, not a difference that could be negative.
    :rtype: None
    """
    assert peak_child_rss_mb(lambda: None, lambda: 1024) == 1.0


def test_children_peak_kb_reads_a_non_negative_number() -> None:
    """
    Check the real reader answers without starting a process.

    :returns: None. A pass means the value is an int of zero or more.
    :rtype: None
    """
    assert children_peak_kb() >= 0
