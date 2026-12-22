"""The backend setting reaches the tools that need it.

The file is ordered constants, then tests.
"""

import shutil
from pathlib import Path

import pytest

from crisol import bootstrap
from crisol.application.model_apply import run_apply
from crisol.application.runtime_control import run_status
from crisol.config.settings import Settings
from crisol.domain.hardware import HardwareProfile
from crisol.infrastructure.fakes import FakeHardware
from tests.unit.bootstrap_support import patch_bootstrap

REPO = Path(__file__).resolve().parents[2]
RAM_MB = 16000


def test_runtime_tools_get_the_backend(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `status` prints the RAM line when the backend is cpu.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the text has the RAM line and no GPU
        line.
    :rtype: None
    """
    hardware = FakeHardware(HardwareProfile((), RAM_MB))
    patch_bootstrap(monkeypatch, "build_hardware", lambda _s: hardware)
    tools = bootstrap.build_runtime_tools(Settings(backend="cpu"))
    text = run_status(tools)
    assert f"System RAM: {RAM_MB} MiB total" in text
    assert "GPU" not in text


def test_edit_tools_get_the_backend(tmp_path: Path) -> None:
    """
    `model apply` writes CPU flags when the backend is cpu.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the written config sets no GPU layers
        and drops the GPU-only flash attention flag.
    :rtype: None
    """
    models = tmp_path / "models.yaml"
    shutil.copy(REPO / "config" / "models.yaml", models)
    live = tmp_path / "llama-swap.yaml"
    settings = Settings(
        registry="yaml",
        models_file=models,
        llama_swap_config=live,
        backend="cpu",
    )
    run_apply(bootstrap.build_apply_tools(settings), lambda _q: True, True)
    text = live.read_text(encoding="utf-8")
    assert "--n-gpu-layers 0" in text
    assert "--flash-attn" not in text
