"""Tests for the resource probes."""

from crisol.application.perf.resource_probes import (
    VramStages,
    children_peak_kb,
    foreign_gpu_blocker,
    measure_vram_stages,
    peak_child_rss_mb,
)
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import RunningModel
from crisol.infrastructure.fakes.hardware import FakeHardware
from crisol.infrastructure.fakes.runtime import FakeRuntime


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


def test_blocker_is_none_when_gpu_memory_is_under_the_threshold() -> None:
    """
    Check a quiet GPU is not refused.

    :returns: None. A pass means 250 MiB with a 300 MiB limit gives None.
    :rtype: None
    """
    hardware = make_hardware(250)

    reason = foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None)

    assert reason is None


def test_blocker_names_the_memory_and_the_processes() -> None:
    """
    Check a busy GPU is refused with a reason that says why.

    :returns: None. A pass means the reason holds the MiB in use, the
        limit and the process holding the GPU.
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, ("42:firefox",))
    hardware = FakeHardware(HardwareProfile((gpu,), 0))

    reason = foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None)

    assert reason is not None
    assert "4000" in reason
    assert "300" in reason
    assert "42:firefox" in reason


def test_blocker_waits_the_settle_time_before_reading() -> None:
    """
    Check the wait comes first, so freed memory has time to be released.

    :returns: None. A pass means the sleep got 1.5 seconds and the read
        happened after it.
    :rtype: None
    """
    events: list[str] = []
    hardware = make_hardware(0)
    original = hardware.detect

    def spy_detect() -> HardwareProfile:
        events.append("read")
        return original()

    hardware.detect = spy_detect  # type: ignore[method-assign]

    foreign_gpu_blocker(
        hardware, 300, 1.5, lambda seconds: events.append(f"sleep {seconds}")
    )

    assert events == ["sleep 1.5", "read"]


def test_blocker_is_none_without_a_gpu() -> None:
    """
    Check a machine with no GPU is not refused by this check.

    :returns: None. A pass means no GPU gives None.
    :rtype: None
    """
    hardware = FakeHardware(HardwareProfile((), 0))

    assert foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None) is None


def test_blocker_at_the_threshold_is_not_refused() -> None:
    """
    Check the limit itself is allowed, only more than it is refused.

    :returns: None. A pass means exactly 300 MiB gives None.
    :rtype: None
    """
    hardware = make_hardware(300)

    assert foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None) is None


def test_blocker_tells_to_unload_when_a_model_is_loaded() -> None:
    """
    Check the reason when the memory may be our own model.

    :returns: None. A pass means the reason names the unload command and
        says a model may be loaded, and the runtime was only read.
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, ("42:llama-server",))
    hardware = FakeHardware(HardwareProfile((gpu,), 0))
    runtime = FakeRuntime(("qwen",), (RunningModel("qwen", "ready", None),))

    reason = foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None, runtime)

    assert reason is not None
    assert "a model may be loaded" in reason
    assert "crisol runtime unload --all" in reason
    assert runtime.running()


def test_blocker_does_not_mention_models_when_none_is_loaded() -> None:
    """
    Check the plain reason when the runtime reports nothing loaded.

    :returns: None. A pass means no unload advice for a foreign holder.
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, ("42:firefox",))
    hardware = FakeHardware(HardwareProfile((gpu,), 0))

    reason = foreign_gpu_blocker(
        hardware, 300, 0.0, lambda _s: None, FakeRuntime(("qwen",))
    )

    assert reason is not None
    assert "unload" not in reason


def test_blocker_survives_a_runtime_that_is_down() -> None:
    """
    Check a stopped engine does not hide the reason.

    :returns: None. A pass means the plain reason comes back.
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, ("42:firefox",))
    hardware = FakeHardware(HardwareProfile((gpu,), 0))

    reason = foreign_gpu_blocker(
        hardware,
        300,
        0.0,
        lambda _s: None,
        FakeRuntime(("qwen",), reachable=False),
    )

    assert reason is not None
    assert "4000" in reason
