"""Tests for quickstart.sh, run in a sandbox (no real HOME, GPU or Docker).

The file is ordered constants, functions, tests.
"""

from pathlib import Path

from tests.unit.script_support import Sandbox, make_sandbox, run_script

MODEL_NAME = "Qwen3-1.7B-Q8_0.gguf"
REAL_CONFIG = "provider: openai_compat\n"


def ready_box(tmp_path: Path, *, with_model: bool) -> Sandbox:
    """
    Build a sandbox with GPU, Docker and real-server settings.

    :param Path tmp_path: the pytest temporary folder.
    :param bool with_model: whether the default GGUF already exists.
    :returns: the sandbox.
    :rtype: Sandbox
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    config = box.home / ".config/crisol/config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(REAL_CONFIG)
    models = box.home / "models"
    models.mkdir()
    if with_model:
        (models / MODEL_NAME).write_text("x")
    return box


def uv_calls(box: Sandbox) -> list[str]:
    """
    Keep the recorded calls that start with uv.

    :param Sandbox box: the sandbox.
    :returns: the uv call lines.
    :rtype: list[str]
    """
    return [call for call in box.calls() if call.startswith("uv ")]


def test_quickstart_falls_back_to_fake_without_gpu(tmp_path: Path) -> None:
    """
    Check no GPU gives a plain message and a fake-provider chat only.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the fake chat ran and nothing else did.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=False, docker=True)
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 0, done.stderr
    assert "Real server not available" in done.stdout
    assert uv_calls(box) == ["uv run crisol chat hello --provider fake"]


def test_quickstart_falls_back_without_docker(tmp_path: Path) -> None:
    """
    Check a missing Docker compose also gives the fake chat.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the fake chat and no docker start.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=False)
    run_script(box, "quickstart.sh")
    assert "uv run crisol chat hello --provider fake" in box.calls()
    assert not any("up -d" in call for call in box.calls())


def test_quickstart_falls_back_when_settings_are_fake(
    tmp_path: Path,
) -> None:
    """
    Check GPU and Docker without real-server settings still fall back.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the message names the settings file.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    done = run_script(box, "quickstart.sh")
    assert "run ./install.sh" in done.stdout
    assert "uv run crisol chat hello --provider fake" in box.calls()


def test_quickstart_runs_the_real_path_when_model_exists(
    tmp_path: Path,
) -> None:
    """
    Check the server start, the doctor and the chat run in order.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the three calls, in order, no download.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    done = run_script(box, "quickstart.sh")
    calls = uv_calls(box)
    started = [call for call in box.calls() if "up -d" in call]
    assert done.returncode == 0, done.stderr
    assert started == ["docker compose -f deploy/runtime/compose.yaml up -d"]
    assert calls == ["uv run crisol doctor", "uv run crisol chat hello"]
    assert not any(call.startswith("curl") for call in box.calls())


def test_quickstart_without_a_terminal_aborts_before_download(
    tmp_path: Path,
) -> None:
    """
    Check a missing model with no terminal and no --yes downloads nothing.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 1, the size is shown, no curl call.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 1
    assert "about 1.8 GB" in done.stdout
    assert not any(call.startswith("curl") for call in box.calls())


def test_quickstart_yes_downloads_without_asking(tmp_path: Path) -> None:
    """
    Check --yes starts the download without a prompt.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means one curl call to the models folder.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    run_script(box, "quickstart.sh", "--yes")
    downloads = [call for call in box.calls() if call.startswith("curl")]
    assert len(downloads) == 1
    assert str(box.home / "models" / MODEL_NAME) in downloads[0]


def test_quickstart_dry_run_prints_commands_only(tmp_path: Path) -> None:
    """
    Check --dry-run prints the commands and runs none of them.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means dry-run lines and no stub calls.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh", "--yes", "--dry-run")
    assert "[dry-run] uv run crisol doctor" in done.stdout
    assert not any(call.startswith(("uv", "curl")) for call in box.calls())


def test_quickstart_never_calls_sudo(tmp_path: Path) -> None:
    """
    Check sudo is never invoked on the real path or the fallback.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no sudo line in the stub log.
    :rtype: None
    """
    ready = ready_box(tmp_path / "ready", with_model=False)
    run_script(ready, "quickstart.sh", "--yes")
    bare = make_sandbox(tmp_path / "bare", gpu=False, docker=False)
    run_script(bare, "quickstart.sh")
    for box in (ready, bare):
        assert not any(call.startswith("sudo") for call in box.calls())
