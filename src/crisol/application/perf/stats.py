"""Summaries of repeated timings.

Standard library only. The median is the figure to read; the range says
whether a difference is real.
"""

import statistics
from collections.abc import Sequence

from crisol.domain.perf import PerfProbe, PerfSample, PerfSummary


def summarize(
    probe: PerfProbe,
    samples: Sequence[PerfSample],
    warmup: int,
    status: str = "ok",
    note: str = "",
) -> PerfSummary:
    """
    Reduce the samples of one probe to min, median and max.

    :param PerfProbe probe: The probe that was timed.
    :param Sequence[PerfSample] samples: The measured runs, not empty.
    :param int warmup: How many runs were discarded first.
    :param str status: One of the summary statuses.
    :param str note: Free text about the run.
    :returns: The summary; memory is the peak over the samples.
    :rtype: PerfSummary
    :raises ValueError: If there are no samples.
    """
    if not samples:
        raise ValueError("samples must not be empty")
    times = [sample.seconds for sample in samples]
    return PerfSummary(
        probe=probe.name,
        group=probe.group,
        n=len(times),
        warmup=warmup,
        min_s=min(times),
        median_s=statistics.median(times),
        max_s=max(times),
        rss_peak_mb=peak_float([s.rss_peak_mb for s in samples]),
        vram_mb=peak_int([s.vram_mb for s in samples]),
        status=status,
        note=note,
    )


def peak_float(values: Sequence[float | None]) -> float | None:
    """
    Return the largest measured value.

    :param Sequence[float | None] values: Readings, None when unmeasured.
    :returns: The maximum, or None when nothing was measured.
    :rtype: float | None
    """
    measured = [value for value in values if value is not None]
    return max(measured) if measured else None


def peak_int(values: Sequence[int | None]) -> int | None:
    """
    Return the largest measured integer value.

    :param Sequence[int | None] values: Readings, None when unmeasured.
    :returns: The maximum, or None when nothing was measured.
    :rtype: int | None
    """
    measured = [value for value in values if value is not None]
    return max(measured) if measured else None
