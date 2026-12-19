"""`llama-swap -validate` through `docker exec` on a throwaway container.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_live_validate_exec.py`. It
starts its OWN llama-swap container (no GPU, no model, no published port)
and removes only that container by name. It never touches the user's
stack. It skips when Docker or the pinned image is missing.

The file is ordered constants, functions, then tests.
"""

import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from crisol.infrastructure.compose.commands import run_captured
from crisol.infrastructure.llamaswap.validate import (
    ConfigInvalid,
    ContainerTarget,
    Validation,
    validate_candidate,
    write_validated,
)

pytestmark = pytest.mark.slow

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / "deploy" / "runtime" / ".env"
IMAGE_REPOSITORY = "ghcr.io/mostlygeek/llama-swap"
CONTAINER_PREFIX = "crisol-slow-validate"
GOOD_CONFIG = """\
models:
  "m":
    cmd: /app/llama-server --port ${PORT} --model /models/x.gguf
"""
BAD_CONFIG = """\
models:
  "m":
    cmd: /app/llama-server --port ${PORT} --model ${NOPE}
"""
LIVE_TEXT = "models: {}\n"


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


def target_for(name: str) -> ContainerTarget:
    """
    Address a container by its exact name.

    :param str name: The throwaway container name.
    :returns: The probe and exec commands.
    :rtype: ContainerTarget
    """
    return ContainerTarget(
        probe=(
            "docker",
            "ps",
            "-q",
            "--filter",
            f"name=^{name}$",
            "--filter",
            "status=running",
        ),
        exec_prefix=("docker", "exec", "-i", name),
    )


@pytest.fixture
def box(tmp_path: Path) -> Iterator[ContainerTarget]:
    """
    A running throwaway llama-swap with an empty config, removed after.

    :param Path tmp_path: A temp folder for the config.
    :returns: The target addressing it.
    :rtype: Iterator[ContainerTarget]
    """
    image = pinned_image()
    name = f"{CONTAINER_PREFIX}-{time.time_ns()}"
    config = tmp_path / "config.yaml"
    config.write_text(LIVE_TEXT)
    try:
        started = docker(
            "run",
            "-d",
            "--name",
            name,
            "-v",
            f"{config}:/app/config.yaml:ro",
            image,
            "--config",
            "/app/config.yaml",
        )
        if started.returncode != 0:
            pytest.skip(f"container did not start: {started.stderr}")
        time.sleep(2)
        yield target_for(name)
    finally:
        docker("rm", "-f", name)


def test_valid_candidate_is_accepted_over_stdin(
    box: ContainerTarget,
) -> None:
    """
    A good config on stdin passes the real binary's `-validate`.

    :param ContainerTarget box: The running throwaway container.
    :returns: None; a pass means VALID.
    :rtype: None
    """
    result = validate_candidate(GOOD_CONFIG, box, run_captured)
    assert result is Validation.VALID


def test_invalid_candidate_keeps_the_live_file(
    box: ContainerTarget, tmp_path: Path
) -> None:
    """
    A bad config raises with the message and leaves the live file alone.

    :param ContainerTarget box: The running throwaway container.
    :param Path tmp_path: A temp folder for the live file.
    :returns: None; a pass means ConfigInvalid naming the macro, the old
        text kept and no temp file.
    :rtype: None
    """
    live = tmp_path / "live" / "llama-swap.yaml"
    live.parent.mkdir()
    live.write_text(LIVE_TEXT)
    with pytest.raises(ConfigInvalid, match="NOPE"):
        write_validated(live, BAD_CONFIG, box, run_captured)
    assert live.read_text() == LIVE_TEXT
    assert [path.name for path in live.parent.iterdir()] == [live.name]


def test_valid_candidate_replaces_the_live_file(
    box: ContainerTarget, tmp_path: Path
) -> None:
    """
    A good config is validated, then replaces the live file.

    :param ContainerTarget box: The running throwaway container.
    :param Path tmp_path: A temp folder for the live file.
    :returns: None; a pass means written, VALID and the new text.
    :rtype: None
    """
    live = tmp_path / "llama-swap.yaml"
    live.write_text(LIVE_TEXT)
    outcome = write_validated(live, GOOD_CONFIG, box, run_captured)
    assert (outcome.written, outcome.validation) == (True, Validation.VALID)
    assert live.read_text() == GOOD_CONFIG
