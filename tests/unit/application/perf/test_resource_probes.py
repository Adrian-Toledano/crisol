"""Tests for the resource probes."""

from crisol.application.perf.resource_probes import (
    VramStages,
    children_peak_kb,
    measure_vram_stages,
    peak_child_rss_mb,
)
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.infrastructure.fakes.hardware import FakeHardware


class ScriptedHardware:
    """
    A `HardwareDetector` that answers a scripted VRAM value per call.

    :ivar list[int] values: The values not yet reported.
    """

    def __init__(self, values: tuple[int, ...]) -> None:
        """
        Store the script.

        :param tuple[int, ...] values: VRAM in use per call, in order.
        :returns: Nothing.
        :rtype: None
        """
        self.values = list(values)

    def detect(self) -> HardwareProfile:
        """
        Report the next scripted value on one GPU.

        :returns: A one-GPU profile.
        :rtype: HardwareProfile
        """
        used = self.values.pop(0)
        gpu = GpuInfo(0, "gpu", 12000, used, None, ())
        return HardwareProfile((gpu,), 0)


def make_hardware(*used_mb: int) -> ScriptedHardware:
    """
    Build a detector that reports each used-memory value in turn.

    :param int used_mb: VRAM in use at each successive detect call.
    :returns: The scripted detector.
    :rtype: ScriptedHardware
    """
    return ScriptedHardware(used_mb)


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


def test_vram_stages_read_before_load_after_load_after_unload() -> None:
    """
    Check the three readings are taken around load and unload.

    :returns: None. A pass means the stages hold 100, 9000 and 200 MiB and
        the load and unload ran between the reads, in order.
    :rtype: None
    """
    events: list[str] = []
    hardware = make_hardware(100, 9000, 200)

    stages = measure_vram_stages(
        hardware,
        lambda: events.append("load"),
        lambda: events.append("unload"),
    )

    assert stages == VramStages(100, 9000, 200)
    assert events == ["load", "unload"]


def test_vram_stages_are_none_without_a_gpu() -> None:
    """
    Check a machine with no GPU gives no readings and still runs both.

    :returns: None. A pass means every stage is None and load and unload
        ran once each.
    :rtype: None
    """
    events: list[str] = []
    hardware = FakeHardware(HardwareProfile((), 0))

    stages = measure_vram_stages(
        hardware,
        lambda: events.append("load"),
        lambda: events.append("unload"),
    )

    assert stages == VramStages(None, None, None)
    assert events == ["load", "unload"]
