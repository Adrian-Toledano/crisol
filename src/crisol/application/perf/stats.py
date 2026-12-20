"""Summaries of repeated timings.

Standard library only. The median is the figure to read; the range says
whether a difference is real.
"""

import statistics
from collections.abc import Sequence
from dataclasses import dataclass

from crisol.domain.perf import PerfProbe, PerfSample, PerfSummary

IMPORTTIME_PREFIX = "import time:"
IMPORTTIME_FIELDS = 3


@dataclass(frozen=True, slots=True)
class ModuleImport:
    """
    The import time of one module.

    :ivar str module: The dotted module name.
    :ivar int self_us: Microseconds spent in the module itself.
    :ivar int cumulative_us: Microseconds with the modules it imported.
    """

    module: str
    self_us: int
    cumulative_us: int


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


def parse_importtime(text: str, top: int) -> tuple[ModuleImport, ...]:
    """
    Parse the stderr of `python -X importtime` into the slowest modules.

    Lines that are not timing lines (the header, warnings, a value that is
    not a number) are skipped.

    :param str text: The captured stderr.
    :param int top: How many modules to keep, 1 or greater.
    :returns: The `top` modules with the most own time, ties by name.
    :rtype: tuple[ModuleImport, ...]
    :raises ValueError: If `top` is below 1.
    """
    if top < 1:
        raise ValueError("top must be at least 1")
    parsed = (parse_importtime_line(line) for line in text.splitlines())
    modules = [module for module in parsed if module is not None]
    modules.sort(key=lambda m: (-m.self_us, m.module))
    return tuple(modules[:top])


def parse_importtime_line(line: str) -> ModuleImport | None:
    """
    Parse one line, or return None when it is not a timing line.

    :param str line: One line of the `-X importtime` output.
    :returns: The module record, or None.
    :rtype: ModuleImport | None
    """
    if not line.startswith(IMPORTTIME_PREFIX):
        return None
    fields = line[len(IMPORTTIME_PREFIX) :].split("|")
    if len(fields) != IMPORTTIME_FIELDS:
        return None
    own, cumulative, name = (field.strip() for field in fields)
    if not (own.isdigit() and cumulative.isdigit() and name):
        return None
    return ModuleImport(name, int(own), int(cumulative))
