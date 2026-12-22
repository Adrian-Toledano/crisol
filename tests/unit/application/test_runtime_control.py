"""Tests for the text and the steps of `crisol runtime status|unload`.

The file is ordered constants, functions, then tests.
"""

from datetime import timedelta

import pytest

from crisol.application.runtime_control import (
    GPU_UNAVAILABLE,
    NOTHING_LOADED,
    RuntimeCommandError,
    RuntimeTools,
    model_line,
    render_status,
    run_status,
    run_unload,
)
from crisol.domain.errors import ModelNotFound, ProviderUnavailable
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import RunningModel
from crisol.infrastructure.fakes.hardware import FakeHardware
from crisol.infrastructure.fakes.runtime import FakeRuntime

GPU = GpuInfo(0, "RTX 4060", 8188, 5120, "550.1", ())
ALPHA = RunningModel("alpha", "ready", timedelta(seconds=900))
BETA = RunningModel("beta", "starting", None)


def make_runtime(*loaded: RunningModel) -> FakeRuntime:
    """
    Build a runtime that knows alpha, beta and gamma.

    :param RunningModel loaded: The models loaded at the start.
    :returns: The fake.
    :rtype: FakeRuntime
    """
    return FakeRuntime(("alpha", "beta", "gamma"), loaded)


def test_status_shows_state_ttl_and_gpu_memory() -> None:
    """
    Each loaded model has its state and ttl, and the GPU line its memory.

    :returns: None; a pass means ids, states, "900 s", "never unloads" and
        the used and total MiB are all in the text.
    :rtype: None
    """
    text = render_status([ALPHA, BETA], (GPU,))
    assert "alpha" in text
    assert "ready" in text
    assert "900 s" in text
    assert "beta" in text
    assert "starting" in text
    assert "never unloads" in text
    assert "5120 / 8188 MiB" in text


def test_run_status_reads_runtime_and_hardware() -> None:
    """
    `run_status` joins what the runtime and the hardware report.

    :returns: None; a pass means the model and the GPU memory are in it.
    :rtype: None
    """
    hardware = FakeHardware(HardwareProfile((GPU,), 0))
    text = run_status(RuntimeTools(make_runtime(ALPHA), hardware))
    assert "alpha" in text
    assert "5120 / 8188 MiB" in text


def test_status_with_nothing_loaded_says_so() -> None:
    """
    No loaded model gives the "nothing loaded" line.

    :returns: None; a pass means the text has that line.
    :rtype: None
    """
    assert NOTHING_LOADED in render_status([], (GPU,))


def test_status_without_a_gpu_says_it_is_unavailable() -> None:
    """
    No GPU reading is said, not hidden or failed.

    :returns: None; a pass means the unavailable line is in the text.
    :rtype: None
    """
    assert GPU_UNAVAILABLE in render_status([ALPHA], ())


def test_unload_one_unloads_only_that_model() -> None:
    """
    `unload <id>` unloads that model and names it.

    :returns: None; a pass means only beta stays loaded and the report
        names alpha.
    :rtype: None
    """
    runtime = make_runtime(ALPHA, BETA)
    report = run_unload(runtime, "alpha", False)
    assert [m.id for m in runtime.running()] == ["beta"]
    assert "alpha" in report


def test_unload_unknown_id_raises_the_runtime_error() -> None:
    """
    An id the runtime does not know is its own error.

    :returns: None; a pass means `ModelNotFound` is raised.
    :rtype: None
    """
    with pytest.raises(ModelNotFound):
        run_unload(make_runtime(), "nope", False)


def test_unload_all_names_what_was_loaded() -> None:
    """
    `--all` unloads everything and lists the ids that were loaded.

    :returns: None; a pass means nothing runs and both ids are named.
    :rtype: None
    """
    runtime = make_runtime(ALPHA, BETA)
    report = run_unload(runtime, None, True)
    assert runtime.running() == []
    assert "alpha" in report
    assert "beta" in report


def test_unload_all_with_nothing_loaded_says_so() -> None:
    """
    `--all` with nothing loaded reports that.

    :returns: None; a pass means the "nothing loaded" line.
    :rtype: None
    """
    assert run_unload(make_runtime(), None, True) == NOTHING_LOADED


@pytest.mark.parametrize(
    ("target", "everything"),
    [(None, False), ("alpha", True)],
)
def test_unload_needs_exactly_one_of_id_or_all(
    target: str | None, everything: bool
) -> None:
    """
    Neither or both is a usage error that unloads nothing.

    :param str | None target: The id given.
    :param bool everything: Whether `--all` was given.
    :returns: None; a pass means `RuntimeCommandError` with a hint and the
        loaded model still loaded.
    :rtype: None
    """
    runtime = make_runtime(ALPHA)
    with pytest.raises(RuntimeCommandError, match="--all"):
        run_unload(runtime, target, everything)
    assert [m.id for m in runtime.running()] == ["alpha"]


def test_unload_all_with_the_runtime_down_raises() -> None:
    """
    A runtime that cannot be reached is an error, not silence.

    :returns: None; a pass means `ProviderUnavailable` is raised.
    :rtype: None
    """
    runtime = FakeRuntime(reachable=False)
    with pytest.raises(ProviderUnavailable):
        run_unload(runtime, None, True)


def test_status_gpu_line_describes_the_first_gpu() -> None:
    """
    With two GPUs the memory line is the first one's.

    :returns: None; a pass means the first GPU's name and memory are in
        the text and the second's are not.
    :rtype: None
    """
    second = GpuInfo(1, "RTX 9999", 24000, 100, "550.1", ())
    text = render_status([], (GPU, second))
    assert "RTX 4060" in text
    assert "5120 / 8188 MiB" in text
    assert "RTX 9999" not in text


def test_status_gpu_line_names_the_gpu() -> None:
    """
    The memory line says which GPU it describes.

    :returns: None; a pass means the GPU name is in the text.
    :rtype: None
    """
    assert "(RTX 4060)" in render_status([ALPHA], (GPU,))


def test_unload_all_lists_the_ids_in_one_line() -> None:
    """
    `--all` with two models gives the exact report.

    :returns: None; a pass means the report is "unloaded alpha, beta".
    :rtype: None
    """
    runtime = make_runtime(ALPHA, BETA)
    assert run_unload(runtime, None, True) == "unloaded alpha, beta"


def test_status_text_is_exact_one_line_per_model_then_gpu() -> None:
    """
    The whole status text is pinned, separators included.

    :returns: None; a pass means the text is the model lines and the GPU
        line, one per row, joined by a single newline.
    :rtype: None
    """
    text = render_status([ALPHA], (GPU,))
    assert text == (
        "alpha: ready, unloads after 900 s idle\n"
        "GPU memory: 5120 / 8188 MiB (RTX 4060)"
    )


def test_model_line_without_ttl_is_exact() -> None:
    """
    A model with no idle ttl is described with the exact words.

    :returns: None; a pass means the line is the id, the state and
        "never unloads", with nothing around them.
    :rtype: None
    """
    assert model_line(BETA) == "beta: starting, never unloads"


def test_unload_of_an_idle_model_says_it_was_not_loaded() -> None:
    """
    A known model that is not loaded is reported as such.

    :returns: None; a pass means the text is `not loaded: gamma` and the
        loaded model stays.
    :rtype: None
    """
    runtime = make_runtime(ALPHA)
    assert run_unload(runtime, "gamma", False) == "not loaded: gamma"
    assert [m.id for m in runtime.running()] == ["alpha"]
    assert run_unload(runtime, "alpha", False) == "unloaded alpha"


def test_cpu_status_prints_a_ram_line_and_no_gpu_line() -> None:
    """
    On the CPU backend the memory line is about RAM, not the GPU.

    :returns: None; a pass means the RAM total is in the text and neither
        "GPU" nor "nvidia-smi" is.
    :rtype: None
    """
    hardware = FakeHardware(HardwareProfile((), 31000))
    tools = RuntimeTools(make_runtime(ALPHA), hardware, backend="cpu")
    text = run_status(tools)
    assert "alpha" in text
    assert "System RAM: 31000 MiB total" in text
    assert "GPU" not in text
    assert "nvidia-smi" not in text


def test_cpu_status_says_when_the_ram_cannot_be_read() -> None:
    """
    A zero RAM total means the detector could not read it.

    :returns: None; a pass means the line says RAM is unavailable.
    :rtype: None
    """
    text = render_status([], (), ram_total_mb=0, backend="cpu")
    assert "System RAM: unavailable" in text
