"""Tests for the resource probes."""

from crisol.application.perf.resource_probes import (
    SittingBaseline,
    VramStages,
    children_peak_kb,
    foreign_gpu_blocker,
    measure_vram_stages,
    peak_child_rss_mb,
    vram_used_mb,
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


class LoadAwareHardware:
    """
    A detector that reports 9000 MiB once the model is loaded, else 100.

    :ivar bool loaded: Whether the load callable already ran.
    """

    def __init__(self) -> None:
        """
        Start with nothing loaded.

        :returns: Nothing.
        :rtype: None
        """
        self.loaded = False

    def detect(self) -> HardwareProfile:
        """
        Report the memory that matches the loaded flag.

        :returns: A one-GPU profile.
        :rtype: HardwareProfile
        """
        used = 9000 if self.loaded else 100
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


def two_gpus(first_mb: int, second_mb: int) -> FakeHardware:
    """
    Build a detector with two GPUs.

    :param int first_mb: VRAM in use on GPU 0.
    :param int second_mb: VRAM in use on GPU 1.
    :returns: The detector.
    :rtype: FakeHardware
    """
    gpus = (
        GpuInfo(0, "first", 12000, first_mb, None, ("1:a",)),
        GpuInfo(1, "second", 12000, second_mb, None, ("2:b",)),
    )
    return FakeHardware(HardwareProfile(gpus, 0))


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
    assert "a model may be loaded" not in reason


def test_blocker_one_mib_over_the_threshold_is_refused() -> None:
    """
    :returns: None. A pass means 301 MiB with a 300 MiB limit is refused.
    :rtype: None
    """
    reason = foreign_gpu_blocker(make_hardware(301), 300, 0.0, lambda _s: None)
    assert reason is not None
    assert "301" in reason


def test_blocker_reads_the_first_gpu_only() -> None:
    """
    :returns: None. A pass means a busy second GPU does not refuse, and a
        busy first GPU does even when the second is idle.
    :rtype: None
    """
    idle_first = two_gpus(0, 5000)
    busy_first = two_gpus(5000, 0)
    assert foreign_gpu_blocker(idle_first, 300, 0.0, lambda _s: None) is None
    reason = foreign_gpu_blocker(busy_first, 300, 0.0, lambda _s: None)
    assert reason is not None
    assert "1:a" in reason
    assert "2:b" not in reason


def test_blocker_without_process_names_says_unknown_programs() -> None:
    """
    :returns: None. A pass means no compute process listed gives the
        words "unknown programs" as the holder.
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, ())
    hardware = FakeHardware(HardwareProfile((gpu,), 0))
    reason = foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None)
    assert reason is not None
    assert reason.endswith(": unknown programs")


def test_blocker_with_unknown_compute_says_list_unreadable() -> None:
    """
    :returns: None. A pass means a failed compute query gives "could not
        read the process list" as the holder, not "unknown programs".
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, (), False)
    hardware = FakeHardware(HardwareProfile((gpu,), 0))
    reason = foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None)
    assert reason is not None
    assert reason.endswith(": could not read the process list")


def test_vram_used_is_the_first_gpu_of_two() -> None:
    """
    :returns: None. A pass means 111 from GPU 0, not 222 from GPU 1.
    :rtype: None
    """
    assert vram_used_mb(two_gpus(111, 222)) == 111


def test_peak_child_rss_keeps_the_fraction_of_a_mebibyte() -> None:
    """
    :returns: None. A pass means 1536 KiB is 1.5 MiB, not rounded.
    :rtype: None
    """
    assert peak_child_rss_mb(lambda: None, lambda: 1536) == 1.5


def test_the_before_reading_is_taken_before_the_load() -> None:
    """
    :returns: None. A pass means the first stage is the memory seen
        before load ran (100), the second the memory with it loaded
        (9000), and the third the same detector after the unload.
    :rtype: None
    """
    hardware = LoadAwareHardware()

    def load() -> None:
        hardware.loaded = True

    def unload() -> None:
        hardware.loaded = False

    stages = measure_vram_stages(hardware, load, unload)

    assert stages == VramStages(100, 9000, 100)


def test_blocker_lists_the_holders_separated_by_commas() -> None:
    """
    :returns: None. A pass means two processes are written with a comma
        and a space between them.
    :rtype: None
    """
    gpu = GpuInfo(0, "gpu", 12000, 4000, None, ("1:a", "2:b"))
    hardware = FakeHardware(HardwareProfile((gpu,), 0))
    reason = foreign_gpu_blocker(hardware, 300, 0.0, lambda _s: None)
    assert reason is not None
    assert reason.endswith(": 1:a, 2:b")


def test_blocker_records_the_first_reading_as_the_baseline() -> None:
    """
    :returns: None. A pass means a reading within the limit is kept in
        the holder and a later reading does not replace it.
    :rtype: None
    """
    baseline = SittingBaseline()
    hardware = make_hardware(200, 250)
    for _ in range(2):
        reason = foreign_gpu_blocker(
            hardware, 1000, 0.0, lambda _s: None, baseline=baseline
        )
        assert reason is None
    assert baseline.mb == 200


def test_blocker_refuses_memory_grabbed_after_the_start() -> None:
    """
    :returns: None. A pass means 600 MiB over a 200 baseline refuses under
        a 1000 ceiling and the reason gives 600, 200 and the 500 limit.
    :rtype: None
    """
    reason = foreign_gpu_blocker(
        make_hardware(600),
        1000,
        0.0,
        lambda _s: None,
        baseline=SittingBaseline(200),
    )
    assert reason is not None
    for number in ("600", "200", "500"):
        assert number in reason


def test_blocker_keeps_the_ceiling_over_a_high_baseline() -> None:
    """
    :returns: None. A pass means a 900 baseline never allows more than
        the 1000 ceiling, and 500 over a 200 baseline is allowed.
    :rtype: None
    """
    high = foreign_gpu_blocker(
        make_hardware(1100),
        1000,
        0.0,
        lambda _s: None,
        baseline=SittingBaseline(900),
    )
    edge = foreign_gpu_blocker(
        make_hardware(500),
        1000,
        0.0,
        lambda _s: None,
        baseline=SittingBaseline(200),
    )
    assert high is not None
    assert edge is None
