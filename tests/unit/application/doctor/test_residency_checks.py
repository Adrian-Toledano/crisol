"""Tests for the doctor residency checks (plan section 7).

They run on the fakes, so no server, GPU or config file is needed.

The file is ordered constants, classes, functions, then tests.
"""

from datetime import timedelta
from pathlib import Path

import pytest

from crisol.application.doctor.check import Status
from crisol.application.doctor.residency_checks import (
    MultipleRunningCheck,
    OrphanedGpuProcessCheck,
    TtlPolicyCheck,
    orphan_hint,
)
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import ConfiguredModel, RunningModel
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeModelConfigSource,
    FakeRuntime,
)

FINITE = timedelta(seconds=900)
CONFIG_FILE = Path("/srv/crisol/llama-swap.yaml")
IDS = ("a", "b", "c")


class FlakyRuntime(FakeRuntime):
    """
    A runtime that answers `is_reachable()` True but fails on `running()`.
    """

    def running(self) -> list[RunningModel]:
        """
        Fail like an engine that went down between the two calls.

        :returns: Never.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: Always.
        """
        raise ProviderUnavailable("went down")


def runtime_with(count: int, reachable: bool = True) -> FakeRuntime:
    """
    Build a runtime with `count` models running.

    :param int count: How many of `IDS` are running.
    :param bool reachable: False plays an engine that is down.
    :returns: The runtime.
    :rtype: FakeRuntime
    """
    running = [RunningModel(name, "ready", FINITE) for name in IDS[:count]]
    return FakeRuntime(IDS, running, reachable)


def hardware_with(*processes: str) -> FakeHardware:
    """
    Build a detector with one GPU holding the given compute processes.

    :param str processes: The compute process strings.
    :returns: The detector.
    :rtype: FakeHardware
    """
    gpu = GpuInfo(0, "GPU", 8192, 100, None, tuple(processes))
    return FakeHardware(HardwareProfile((gpu,), 1000))


def test_ttl_policy_passes_when_every_model_has_a_finite_ttl() -> None:
    """
    Finite ttls are a PASS.

    :returns: None. A pass means PASS and no hint.
    :rtype: None
    """
    source = FakeModelConfigSource([ConfiguredModel("a", FINITE)])

    result = TtlPolicyCheck(source).run()

    assert result.status is Status.PASS
    assert result.fix_hint is None


def test_ttl_policy_warns_and_names_the_models_that_never_unload() -> None:
    """
    Models with no effective ttl are named in a WARN with the ADR hint.

    :returns: None. A pass means WARN naming only the offending ids.
    :rtype: None
    """
    source = FakeModelConfigSource(
        [
            ConfiguredModel("good", FINITE),
            ConfiguredModel("bad-one", None),
            ConfiguredModel("bad-two", None),
        ]
    )

    result = TtlPolicyCheck(source).run()

    assert result.status is Status.WARN
    assert "bad-one" in result.message
    assert "bad-two" in result.message
    assert "good" not in result.message
    assert result.fix_hint == "Model never unloads; set ttl (ADR-0005)"


def test_ttl_policy_warns_when_the_config_is_unreadable() -> None:
    """
    A missing or invalid config is a WARN pointing at the setting.

    :returns: None. A pass means WARN with the error text and the hint.
    :rtype: None
    """
    source = FakeModelConfigSource(readable=False)

    result = TtlPolicyCheck(source).run()

    assert result.status is Status.WARN
    assert "the fake model config is missing" in result.message
    assert result.fix_hint is not None
    assert "llama_swap_config" in result.fix_hint


def test_multiple_running_passes_with_none_or_one_model() -> None:
    """
    Zero and one running models are both fine (the boundary is 2).

    :returns: None. A pass means PASS for 0 and for 1.
    :rtype: None
    """
    for count in (0, 1):
        result = MultipleRunningCheck(runtime_with(count)).run()
        assert result.status is Status.PASS


@pytest.mark.parametrize("count", [2, 3])
def test_multiple_running_warns_from_two_models(count: int) -> None:
    """
    Two or more running models are a WARN naming them with the hint.

    :param int count: How many models run, from the parametrize table.
    :returns: None. A pass means WARN, ids listed, matrix hint given.
    :rtype: None
    """
    result = MultipleRunningCheck(runtime_with(count)).run()

    assert result.status is Status.WARN
    assert all(name in result.message for name in IDS[:count])
    assert result.fix_hint == (
        "Remove llama-swap groups or matrix entries; "
        "concurrent models block GPU idle"
    )


def test_multiple_running_is_skipped_when_the_server_is_down() -> None:
    """
    An unreachable server gives a "skipped" WARN, not a FAIL.

    :returns: None. A pass means WARN with "skipped".
    :rtype: None
    """
    result = MultipleRunningCheck(runtime_with(2, reachable=False)).run()

    assert result.status is Status.WARN
    assert result.message == "skipped: server not reachable"


def test_multiple_running_is_skipped_when_listing_fails() -> None:
    """
    A server that goes down while listing is also skipped.

    :returns: None. A pass means WARN with "skipped".
    :rtype: None
    """
    result = MultipleRunningCheck(FlakyRuntime(IDS)).run()

    assert result.status is Status.WARN
    assert result.message.startswith("skipped")


def test_orphaned_process_warns_when_nothing_runs() -> None:
    """
    A GPU process with no running model is a WARN listing the process.

    :returns: None. A pass means WARN with the processes and a hint naming the
        unload command and the recreate command next to the config.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(0),
        hardware_with("42:llama-server", "7:other"),
        CONFIG_FILE,
    )

    result = check.run()

    assert result.status is Status.WARN
    assert "42:llama-server" in result.message
    assert "7:other" in result.message
    assert result.fix_hint is not None
    assert "crisol runtime unload --all" in result.fix_hint
    assert "unload-all" not in result.fix_hint
    assert "docker compose -f /srv/crisol/compose.yaml" in result.fix_hint
    assert "--force-recreate llama-swap" in result.fix_hint
    assert "deploy/runtime" not in result.fix_hint


def unknown_hardware() -> FakeHardware:
    """
    Build a detector whose GPU compute processes could not be read.

    :returns: The detector.
    :rtype: FakeHardware
    """
    gpu = GpuInfo(0, "GPU", 8192, 100, None, (), compute_known=False)
    return FakeHardware(HardwareProfile((gpu,), 1000))


def test_orphaned_process_warns_it_cannot_tell_when_unknown() -> None:
    """
    With no model running and unknown processes, no idle verdict is given.

    :returns: None. A pass means a WARN that says it could not tell and
        hints at the unload command and the container restart.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(0), unknown_hardware(), CONFIG_FILE
    )

    result = check.run()

    assert result.status is Status.WARN
    assert "could not tell" in result.message
    assert "no orphaned" not in result.message
    assert result.fix_hint is not None
    assert "crisol runtime unload --all" in result.fix_hint
    assert "--force-recreate llama-swap" in result.fix_hint


def test_orphaned_process_passes_when_unknown_but_a_model_runs() -> None:
    """
    A running model explains a held GPU, so unknown processes do not matter.

    :returns: None. A pass means PASS.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(1), unknown_hardware(), CONFIG_FILE
    )

    assert check.run().status is Status.PASS


def test_orphaned_process_passes_when_a_model_is_running() -> None:
    """
    GPU processes are expected while a model runs, so no warning.

    :returns: None. A pass means PASS.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(1), hardware_with("42:llama-server"), CONFIG_FILE
    )

    assert check.run().status is Status.PASS


def test_orphaned_process_passes_when_the_gpu_is_idle() -> None:
    """
    No model and no GPU process is a PASS.

    :returns: None. A pass means PASS.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(0), hardware_with(), CONFIG_FILE
    )

    assert check.run().status is Status.PASS


def test_orphaned_process_only_looks_at_the_first_gpu() -> None:
    """
    Crisol supports one GPU, so a process on another index is ignored.

    :returns: None. A pass means PASS.
    :rtype: None
    """
    first = GpuInfo(0, "GPU", 8192, 0, None, ())
    second = GpuInfo(1, "GPU", 8192, 0, None, ("9:other",))
    hardware = FakeHardware(HardwareProfile((first, second), 0))

    result = OrphanedGpuProcessCheck(
        runtime_with(0), hardware, CONFIG_FILE
    ).run()

    assert result.status is Status.PASS


def test_orphaned_process_is_skipped_without_a_gpu() -> None:
    """
    No GPU detected gives a "skipped" WARN.

    :returns: None. A pass means WARN "skipped: no GPU detected".
    :rtype: None
    """
    hardware = FakeHardware(HardwareProfile((), 1000))

    result = OrphanedGpuProcessCheck(
        runtime_with(0), hardware, CONFIG_FILE
    ).run()

    assert result.status is Status.WARN
    assert result.message == "skipped: no GPU detected"


def test_orphaned_process_is_skipped_when_the_server_is_down() -> None:
    """
    An unreachable server gives a "skipped" WARN, even with GPU processes.

    :returns: None. A pass means WARN "skipped: server not reachable".
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(0, reachable=False),
        hardware_with("42:x"),
        CONFIG_FILE,
    )

    result = check.run()

    assert result.status is Status.WARN
    assert result.message == "skipped: server not reachable"


def test_orphaned_process_is_skipped_when_listing_fails() -> None:
    """
    A server that goes down while listing is also skipped.

    :returns: None. A pass means WARN with "skipped".
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        FlakyRuntime(IDS), hardware_with("42:x"), CONFIG_FILE
    )

    result = check.run()

    assert result.status is Status.WARN
    assert result.message.startswith("skipped")


def test_orphaned_warning_allows_another_instance() -> None:
    """
    The check cannot tell instances apart, and the message says so.

    :returns: None. A pass means the WARN text says the process may belong
        to another llama-swap instance.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(0), hardware_with("42:llama-server"), CONFIG_FILE
    )

    message = check.run().message

    assert "42:llama-server" in message
    assert "may belong to another llama-swap instance" in message


def test_ttl_policy_texts_are_exact() -> None:
    """
    The WARN texts the user reads are fixed strings, not model output.

    :returns: None. A pass means the offending ids are joined by ", " and the
        unreadable-config hint is the exact sentence.
    :rtype: None
    """
    source = FakeModelConfigSource(
        [ConfiguredModel("x", None), ConfiguredModel("y", None)]
    )
    unreadable = FakeModelConfigSource(readable=False)

    never = TtlPolicyCheck(source).run()
    cannot_read = TtlPolicyCheck(unreadable).run()

    assert never.message == "models never unload: x, y"
    assert cannot_read.fix_hint == (
        "Set llama_swap_config in the settings to the file in use"
    )


def test_multiple_running_message_joins_the_ids_with_commas() -> None:
    """
    The WARN names the count and the ids separated by ", ".

    :returns: None. A pass means the exact message.
    :rtype: None
    """
    result = MultipleRunningCheck(runtime_with(2)).run()

    assert result.message == "2 models are running: a, b"


def test_orphaned_process_texts_are_exact() -> None:
    """
    The three outcomes of the orphan check have fixed texts and one hint.

    :returns: None. A pass means exact messages for the PASS, the "could not
        tell" WARN and the held-GPU WARN, and the same exact hint on both
        WARNs.
    :rtype: None
    """
    hint = orphan_hint(CONFIG_FILE)
    held = hardware_with("42:a", "7:b")

    passed = OrphanedGpuProcessCheck(
        runtime_with(0), hardware_with(), CONFIG_FILE
    ).run()
    unknown = OrphanedGpuProcessCheck(
        runtime_with(0), unknown_hardware(), CONFIG_FILE
    ).run()
    orphan = OrphanedGpuProcessCheck(runtime_with(0), held, CONFIG_FILE).run()

    assert passed.message == "no orphaned GPU process"
    assert unknown.message == (
        "could not tell whether a process holds the GPU: the "
        "compute-process query failed"
    )
    assert orphan.message == (
        "GPU held while no model runs: 42:a, 7:b "
        "(it may belong to another llama-swap instance)"
    )
    assert unknown.fix_hint == hint
    assert orphan.fix_hint == hint


def test_orphan_hint_is_the_exact_two_step_command() -> None:
    """
    The hint gives the unload command, then the recreate command.

    :returns: None. A pass means the exact sentence with the Compose path.
    :rtype: None
    """
    assert orphan_hint(CONFIG_FILE) == (
        "Run 'crisol runtime recover', or by hand "
        "'crisol runtime unload --all'; if the GPU stays held, "
        "run 'docker compose -f /srv/crisol/compose.yaml up -d "
        "--force-recreate llama-swap'"
    )


def test_orphaned_process_is_skipped_on_the_cpu_backend() -> None:
    """
    There is no GPU to hold on the CPU backend, so the check is a skip.

    :returns: None. A pass means a PASS that says the check was skipped
        because of the CPU backend, with no hint, even with the engine
        down.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        FakeRuntime(reachable=False),
        FakeHardware(HardwareProfile((), 16000)),
        CONFIG_FILE,
        backend="cpu",
    )

    result = check.run()

    assert result.status is Status.PASS
    assert "skipped" in result.message
    assert "CPU backend" in result.message
    assert result.fix_hint is None


def test_orphaned_process_ignores_a_held_gpu_on_the_cpu_backend() -> None:
    """
    A GPU that another program holds is not this stack's business on CPU.

    :returns: None. A pass means the skip happens even when the detector
        lists a GPU with a process on it.
    :rtype: None
    """
    check = OrphanedGpuProcessCheck(
        runtime_with(0),
        hardware_with("42:other"),
        CONFIG_FILE,
        backend="cpu",
    )

    assert check.run().status is Status.PASS
