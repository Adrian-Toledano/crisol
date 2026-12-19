"""A config written by rename reaches a container that mounts its directory.

Regression test for the rename trap (ADR-0024): Crisol writes the config
with a temporary file and a rename, which gives the host path a new inode.
A single-file bind mount keeps the old one, so llama-swap's `-watch-config`
never sees the change. Compose therefore mounts the directory.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_live_config_reload.py`. It
starts its OWN llama-swap container (no GPU, no model, no published port,
so no host port is used) and removes only that container by name. It
skips when Docker or the pinned image is missing.

The file is ordered constants, functions, then tests.
"""

import re
import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from crisol.infrastructure.files.atomic_write import write_if_changed

pytestmark = pytest.mark.slow

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO_ROOT / "deploy" / "runtime" / "compose.yaml"
ENV_FILE = REPO_ROOT / "deploy" / "runtime" / ".env"
IMAGE_REPOSITORY = "ghcr.io/mostlygeek/llama-swap"
CONTAINER_PREFIX = "crisol-slow-reload"
MOUNT_TARGET = "/app/cfg"
CONFIG_IN_CONTAINER = f"{MOUNT_TARGET}/llama-swap.yaml"
FIRST_TEXT = "models: {}\n"
SECOND_TEXT = """\
models:
  "m":
    cmd: /app/llama-server --port ${PORT} --model /models/x.gguf
"""
WAIT_SECONDS = 10.0
POLL_SECONDS = 0.5


def docker(*args: str) -> subprocess.CompletedProcess[str]:
    """
    Run the docker CLI and capture its text output.

    :param str args: The arguments after `docker`.
    :returns: The finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    return subprocess.run(
        ("docker", *args),
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def pinned_image() -> str:
    """
    Return the pinned image reference, or skip.

    :returns: The image reference.
    :rtype: str
    :raises pytest.skip.Exception: If docker, `.env` or the image is
        missing.
    """
    if shutil.which("docker") is None or docker("info").returncode != 0:
        pytest.skip("docker is not usable")
    if not ENV_FILE.is_file():
        pytest.skip(f"{ENV_FILE} not found")
    tag = ""
    for line in ENV_FILE.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() == "LLAMA_SWAP_TAG":
            tag = value.strip()
    image = f"{IMAGE_REPOSITORY}:{tag}"
    if docker("image", "inspect", image).returncode != 0:
        pytest.skip(f"image {image} is not present locally")
    return image


def compose_mount() -> str:
    """
    Return the config volume of the real Compose file, without its source.

    :returns: The `target:mode` part of the volume that mounts the config
        directory, for example `/app/cfg:ro`.
    :rtype: str
    """
    text = COMPOSE_FILE.read_text()
    found = re.search(r"- \./:(?P<rest>/app/cfg:ro)", text)
    assert found is not None, "compose.yaml must mount ./ at /app/cfg"
    return found.group("rest")


@pytest.fixture
def box(tmp_path: Path) -> Iterator[str]:
    """
    A running throwaway llama-swap that mounts a directory, removed after.

    :param Path tmp_path: The directory that holds the config.
    :returns: The container name.
    :rtype: Iterator[str]
    """
    image = pinned_image()
    name = f"{CONTAINER_PREFIX}-{time.time_ns()}"
    write_if_changed(tmp_path / "llama-swap.yaml", FIRST_TEXT)
    try:
        started = docker(
            "run",
            "-d",
            "--name",
            name,
            "-v",
            f"{tmp_path}:{compose_mount()}",
            image,
            "--config",
            CONFIG_IN_CONTAINER,
        )
        if started.returncode != 0:
            pytest.skip(f"container did not start: {started.stderr}")
        time.sleep(2)
        yield name
    finally:
        docker("rm", "-f", name)


def container_sees(name: str, text: str) -> bool:
    """
    Tell whether the container reads this text at the config path.

    :param str name: The container name.
    :param str text: The expected file text.
    :returns: True when the file inside equals the text.
    :rtype: bool
    """
    shown = docker("exec", name, "cat", CONFIG_IN_CONTAINER)
    return shown.returncode == 0 and shown.stdout == text


def log_has_reload(name: str) -> bool:
    """
    Tell whether llama-swap logged that it reloaded its config.

    :param str name: The container name.
    :returns: True when a log line says `reloading`.
    :rtype: bool
    """
    logs = docker("logs", name)
    return "reloading" in (logs.stdout + logs.stderr).lower()


def wait_for_reload(name: str) -> bool:
    """
    Wait until the container has the new text and logged a reload.

    :param str name: The container name.
    :returns: True if both happened within the wait.
    :rtype: bool
    """
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        if container_sees(name, SECOND_TEXT) and log_has_reload(name):
            return True
        time.sleep(POLL_SECONDS)
    return False


def test_a_rename_write_is_seen_and_reloaded(box: str, tmp_path: Path) -> None:
    """
    An atomic write through the mounted directory makes llama-swap reload.

    :param str box: The running throwaway container.
    :param Path tmp_path: The mounted directory.
    :returns: None; a pass means the write changed the file, the container
        reads the new text and its log says it reloaded within the wait.
    :rtype: None
    """
    assert write_if_changed(tmp_path / "llama-swap.yaml", SECOND_TEXT)
    assert wait_for_reload(box), docker("logs", box).stdout
