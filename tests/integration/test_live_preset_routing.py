"""Routing of preset model ids through a real, throwaway llama-swap.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_live_preset_routing.py`. It
starts its OWN llama-swap container on a free loopback port with a temp
config and a read-only model mount, and removes only that container by
name. It never touches the user's running stack. It skips when Docker, the
pinned image, the GPU, `deploy/runtime/.env` or the model file is missing.

The file is ordered constants, classes, functions, then tests.
"""

import json
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

pytestmark = pytest.mark.slow

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / "deploy" / "runtime" / ".env"
IMAGE_REPOSITORY = "ghcr.io/mostlygeek/llama-swap"
MODEL_FILE = "Qwen3-1.7B-Q8_0.gguf"
PRESET_IDS = ("qwen3-1.7b-q8_0:test", "qwen3-1.7b-q8_0@test")
CONTAINER_PREFIX = "crisol-slow-preset"
CONFIG_TEMPLATE = """\
healthCheckTimeout: 240
models:
  "{model_id}":
    cmd: |
      /app/llama-server --host 127.0.0.1 --port ${{PORT}}
      --n-gpu-layers 99 --parallel 1 --jinja
      --model /models/{model_file}
      --ctx-size 2048
    ttl: 60
"""
START_TIMEOUT_SECONDS = 120.0
REQUEST_TIMEOUT_SECONDS = 240.0
POLL_SECONDS = 2.0
CHAT_BODY_TEMPLATE = {
    "messages": [{"role": "user", "content": "Hi"}],
    "max_tokens": 4,
    "stream": False,
}


@dataclass(frozen=True, slots=True)
class Throwaway:
    """
    A throwaway llama-swap container and its settings.

    :ivar str name: The container name (the only one this test removes).
    :ivar str image: The pinned image reference.
    :ivar Path config: The temp config file.
    :ivar Path models_dir: The host folder mounted read-only.
    :ivar int port: The free loopback port that serves the API.
    """

    name: str
    image: str
    config: Path
    models_dir: Path
    port: int

    @property
    def base_url(self) -> str:
        """
        The root URL of the throwaway server.

        :returns: `http://127.0.0.1:<port>`.
        :rtype: str
        """
        return f"http://127.0.0.1:{self.port}"


def read_env() -> dict[str, str]:
    """
    Read the `KEY=value` lines of `deploy/runtime/.env`, or skip.

    :returns: The settings.
    :rtype: dict[str, str]
    :raises pytest.skip.Exception: If the file is missing.
    """
    if not ENV_FILE.is_file():
        pytest.skip(f"{ENV_FILE} not found; copy .env.example (runtime.md)")
    pairs: dict[str, str] = {}
    for line in ENV_FILE.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.startswith("#"):
            pairs[key.strip()] = value.strip()
    return pairs


def docker(
    *args: str, timeout: float = 60
) -> subprocess.CompletedProcess[str]:
    """
    Run the docker CLI and capture its text output.

    :param str args: The arguments after `docker`.
    :param float timeout: Seconds before the call is abandoned.
    :returns: The finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    return subprocess.run(
        ("docker", *args),
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def require_prerequisites(settings: dict[str, str]) -> tuple[str, Path]:
    """
    Skip unless Docker, the pinned image and the model file exist.

    :param dict[str, str] settings: The values from `.env`.
    :returns: The image reference and the models folder.
    :rtype: tuple[str, Path]
    :raises pytest.skip.Exception: If something is missing.
    """
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    if docker("info").returncode != 0:
        pytest.skip("docker is not usable by this user")
    image = f"{IMAGE_REPOSITORY}:{settings.get('LLAMA_SWAP_TAG', '')}"
    if docker("image", "inspect", image).returncode != 0:
        pytest.skip(f"image {image} is not present locally")
    models_dir = Path(settings.get("MODELS_DIR", ""))
    if not (models_dir / MODEL_FILE).is_file():
        pytest.skip(f"{models_dir / MODEL_FILE} not found")
    return image, models_dir


def free_port() -> int:
    """
    Ask the OS for a free loopback port.

    :returns: A port number nobody listens on right now.
    :rtype: int
    """
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def volume_args(box: Throwaway) -> tuple[str, ...]:
    """
    Build the read-only mounts of the container.

    :param Throwaway box: The throwaway settings.
    :returns: The `-v` arguments.
    :rtype: tuple[str, ...]
    """
    return (
        "-v",
        f"{box.models_dir}:/models:ro",
        "-v",
        f"{box.config}:/app/config.yaml:ro",
    )


def write_config(path: Path, model_id: str) -> None:
    """
    Write the temp llama-swap config with one entry.

    :param Path path: Where to write it.
    :param str model_id: The id to put in the config.
    :returns: Nothing.
    :rtype: None
    """
    path.write_text(
        CONFIG_TEMPLATE.format(model_id=model_id, model_file=MODEL_FILE)
    )


def validate(box: Throwaway) -> subprocess.CompletedProcess[str]:
    """
    Run `llama-swap -validate` on the temp config in a one-shot container.

    :param Throwaway box: The throwaway settings.
    :returns: The finished process.
    :rtype: subprocess.CompletedProcess[str]
    """
    return docker(
        "run",
        "--rm",
        "--name",
        f"{box.name}-validate",
        *volume_args(box),
        box.image,
        "--config",
        "/app/config.yaml",
        "-validate",
    )


def start(box: Throwaway) -> None:
    """
    Start the throwaway server, or skip when the GPU is not usable.

    :param Throwaway box: The throwaway settings.
    :returns: Nothing.
    :rtype: None
    :raises pytest.skip.Exception: If the container does not start.
    """
    result = docker(
        "run",
        "-d",
        "--name",
        box.name,
        "--gpus",
        "all",
        "-p",
        f"127.0.0.1:{box.port}:8080",
        *volume_args(box),
        box.image,
        "--config",
        "/app/config.yaml",
        "--listen",
        "0.0.0.0:8080",
    )
    if result.returncode != 0:
        pytest.skip(f"container did not start (GPU?): {result.stderr}")


def remove(name: str) -> None:
    """
    Force-remove the container with this exact name, if it exists.

    :param str name: The container name this test started.
    :returns: Nothing.
    :rtype: None
    """
    docker("rm", "-f", name)


def get_json(url: str) -> dict[str, object]:
    """
    GET a URL and parse the JSON body.

    :param str url: The URL to request.
    :returns: The parsed object.
    :rtype: dict[str, object]
    """
    with urllib.request.urlopen(url, timeout=10) as response:
        body: dict[str, object] = json.load(response)
        return body


def wait_until_up(box: Throwaway) -> None:
    """
    Poll `/v1/models` until it answers or the start timeout passes.

    :param Throwaway box: The throwaway settings.
    :returns: Nothing.
    :rtype: None
    :raises TimeoutError: If the server never answered.
    """
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            get_json(f"{box.base_url}/v1/models")
            return
        except (urllib.error.URLError, OSError):
            time.sleep(POLL_SECONDS)
    logs = docker("logs", box.name)
    raise TimeoutError(f"llama-swap did not start: {logs.stdout}{logs.stderr}")


def listed_ids(box: Throwaway) -> list[str]:
    """
    List the ids that `/v1/models` serves.

    :param Throwaway box: The throwaway settings.
    :returns: The model ids.
    :rtype: list[str]
    """
    data = get_json(f"{box.base_url}/v1/models")["data"]
    assert isinstance(data, list)
    return [str(entry["id"]) for entry in data]


def chat(box: Throwaway, model_id: str) -> int:
    """
    Send one non-streaming chat completion for a model id.

    :param Throwaway box: The throwaway settings.
    :param str model_id: The id to route to.
    :returns: The HTTP status.
    :rtype: int
    """
    body = {**CHAT_BODY_TEMPLATE, "model": model_id}
    request = urllib.request.Request(
        f"{box.base_url}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(
        request, timeout=REQUEST_TIMEOUT_SECONDS
    ) as response:
        status: int = response.status
        return status


def running_ids(box: Throwaway) -> list[str]:
    """
    List the models llama-swap says are running.

    :param Throwaway box: The throwaway settings.
    :returns: The ids from `/running`.
    :rtype: list[str]
    """
    running = get_json(f"{box.base_url}/running")["running"]
    assert isinstance(running, list)
    return [str(entry["model"]) for entry in running]


@pytest.fixture(params=PRESET_IDS)
def throwaway(
    request: pytest.FixtureRequest, tmp_path: Path
) -> Iterator[tuple[Throwaway, str]]:
    """
    A prepared throwaway server setup for one id, removed afterwards.

    :param pytest.FixtureRequest request: Carries the model id param.
    :param Path tmp_path: A temp folder for the config.
    :returns: The settings and the model id; the container is not started.
    :rtype: Iterator[tuple[Throwaway, str]]
    """
    image, models_dir = require_prerequisites(read_env())
    model_id: str = request.param
    config = tmp_path / "llama-swap.yaml"
    write_config(config, model_id)
    name = f"{CONTAINER_PREFIX}-{time.time_ns()}"
    box = Throwaway(name, image, config, models_dir, free_port())
    try:
        yield box, model_id
    finally:
        remove(name)


def test_preset_id_is_validated_listed_and_routed(
    throwaway: tuple[Throwaway, str],
) -> None:
    """
    A preset id passes `-validate`, is listed and routes a real request.

    :param tuple[Throwaway, str] throwaway: The setup and id, from the
        fixture.
    :returns: Nothing. Passes when `-validate` exits 0, `/v1/models` lists
        the id, a chat completion answers 200, and `/running` shows the
        id. The text is not read.
    :rtype: None
    """
    box, model_id = throwaway
    checked = validate(box)
    assert checked.returncode == 0, checked.stdout + checked.stderr
    start(box)
    wait_until_up(box)
    assert listed_ids(box) == [model_id]
    assert chat(box, model_id) == 200
    assert running_ids(box) == [model_id]
