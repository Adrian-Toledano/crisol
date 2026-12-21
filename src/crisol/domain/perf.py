"""Performance records: what is timed and what was measured.

Pure data. The timing, the CSV and the report are built on these records
in the application layer.
"""

from dataclasses import dataclass
from enum import StrEnum


class ProbeGroup(StrEnum):
    """
    The probe groups, spelled as in the `group` column of `perf.csv`.
    """

    CLI = "cli"
    STACK = "stack"
    MEMORY = "memory"
    TOOLING = "tooling"


class ProbeStatus(StrEnum):
    """
    The probe statuses, spelled as in the `status` column of `perf.csv`.
    """

    OK = "ok"
    PARTIAL = "partial"
    FAILED = "failed"
    REFUSED = "refused"


PROBE_GROUPS = tuple(group.value for group in ProbeGroup)
PROBE_STATUSES = tuple(status.value for status in ProbeStatus)


@dataclass(frozen=True, slots=True)
class PerfProbe:
    """
    One thing that can be timed.

    :ivar str name: A short dotted label, such as `cli.help`, not blank.
    :ivar str group: One of `PROBE_GROUPS`.
    :ivar bool needs_gpu: True when the probe needs a free GPU.
    :ivar bool needs_stack: True when the probe needs the Crisol stack up
        or starts, stops or rewrites part of it (so it is not part of the
        default run).
    """

    name: str
    group: str
    needs_gpu: bool
    needs_stack: bool = False

    def __post_init__(self) -> None:
        """
        Validate the probe.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.name.strip():
            raise ValueError("name must not be blank")
        if self.group not in PROBE_GROUPS:
            raise ValueError(f"group must be one of {PROBE_GROUPS}")


@dataclass(frozen=True, slots=True)
class PerfSample:
    """
    One measured run of a probe.

    :ivar float seconds: Wall time in seconds, zero or greater.
    :ivar float | None rss_peak_mb: Peak resident memory of the process in
        MiB, zero or greater, or None when not measured.
    :ivar int | None vram_mb: VRAM in use in MiB, zero or greater, or None
        when not measured.
    """

    seconds: float
    rss_peak_mb: float | None = None
    vram_mb: int | None = None

    def __post_init__(self) -> None:
        """
        Validate the sample.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is negative. The message names the
            field.
        """
        if self.seconds < 0:
            raise ValueError("seconds must be zero or greater")
        if self.rss_peak_mb is not None and self.rss_peak_mb < 0:
            raise ValueError("rss_peak_mb must be zero or greater")
        if self.vram_mb is not None and self.vram_mb < 0:
            raise ValueError("vram_mb must be zero or greater")


@dataclass(frozen=True, slots=True)
class PerfSummary:
    """
    The result of one probe over its repeated runs.

    :ivar str probe: The `PerfProbe` name, not blank.
    :ivar str group: One of `PROBE_GROUPS`.
    :ivar int n: How many measured runs, 1 or greater.
    :ivar int warmup: How many runs were discarded first, zero or greater.
    :ivar float min_s: The fastest run in seconds, zero or greater.
    :ivar float median_s: The median run in seconds, the figure to read.
    :ivar float max_s: The slowest run in seconds. `min_s <= median_s <=
        max_s`.
    :ivar float | None rss_peak_mb: Peak resident memory in MiB, or None.
    :ivar int | None vram_mb: VRAM in use in MiB, or None.
    :ivar str status: One of `PROBE_STATUSES`.
    :ivar str note: Free text about the run, empty by default.
    """

    probe: str
    group: str
    n: int
    warmup: int
    min_s: float
    median_s: float
    max_s: float
    rss_peak_mb: float | None = None
    vram_mb: int | None = None
    status: str = ProbeStatus.OK
    note: str = ""

    def __post_init__(self) -> None:
        """
        Validate the summary.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.probe.strip():
            raise ValueError("probe must not be blank")
        if self.group not in PROBE_GROUPS:
            raise ValueError(f"group must be one of {PROBE_GROUPS}")
        if self.n < 1:
            raise ValueError("n must be at least 1")
        if self.warmup < 0:
            raise ValueError("warmup must be zero or greater")
        if self.min_s < 0:
            raise ValueError("min_s must be zero or greater")
        if not self.min_s <= self.median_s <= self.max_s:
            raise ValueError("order must be min_s <= median_s <= max_s")
        if self.status not in PROBE_STATUSES:
            raise ValueError(f"status must be one of {PROBE_STATUSES}")


@dataclass(frozen=True, slots=True)
class FunctionProfile:
    """
    One function as seen by a profiler.

    The numbers are inflated by the profiler itself, so they rank
    functions and are never read as real seconds.

    :ivar str module: The file or module the function lives in, not
        blank.
    :ivar str function: The function name, not blank.
    :ivar int line: The line where it is defined, zero or greater (zero
        for built-ins, which have no line).
    :ivar int ncalls: How many times it was called, 1 or greater.
    :ivar float tottime: Seconds spent in the function itself, zero or
        greater.
    :ivar float cumtime: Seconds spent in it and in what it called,
        `tottime` or greater.
    """

    module: str
    function: str
    line: int
    ncalls: int
    tottime: float
    cumtime: float

    def __post_init__(self) -> None:
        """
        Validate the profile.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.module.strip():
            raise ValueError("module must not be blank")
        if not self.function.strip():
            raise ValueError("function must not be blank")
        if self.line < 0:
            raise ValueError("line must be zero or greater")
        if self.ncalls < 1:
            raise ValueError("ncalls must be at least 1")
        if self.tottime < 0:
            raise ValueError("tottime must be zero or greater")
        if self.cumtime < self.tottime:
            raise ValueError("cumtime must be at least tottime")

    @property
    def label(self) -> str:
        """
        Name the function as `module:function:line`.

        :returns: The label.
        :rtype: str
        """
        return f"{self.module}:{self.function}:{self.line}"
