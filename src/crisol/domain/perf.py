"""Performance records: what is timed and what was measured.

Pure data. The timing, the CSV and the report are built on these records
in the application layer.
"""

from dataclasses import dataclass

PROBE_GROUPS = ("cli", "stack", "memory", "tooling")
PROBE_STATUSES = ("ok", "partial", "failed", "refused")


@dataclass(frozen=True, slots=True)
class PerfProbe:
    """
    One thing that can be timed.

    :ivar str name: A short dotted label, such as `cli.help`, not blank.
    :ivar str group: One of `PROBE_GROUPS`.
    :ivar bool needs_gpu: True when the probe needs a free GPU.
    """

    name: str
    group: str
    needs_gpu: bool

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
    status: str = "ok"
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
