"""The ttl really unloads a model, checked in about a minute.

Opt-in: it is `slow` (`make check` and CI skip it) and it also skips unless
`CRISOL_LIVE_TTL_MODEL` names a `.gguf` file. Run it with
`make live-ttl MODEL=<path to a .gguf> [BACKEND=cpu]`.

It uses a ttl of 5 s, not the shipped 900 s, so the whole run is short. It
runs `crisol model apply`, starts its OWN llama-swap container (own name,
free loopback port, never 8080), chats once, reads `crisol runtime status`
and polls it until the model is gone. Everything lives under `tmp_path`:
HOME, the XDG folders and every `CRISOL_*` path are set there, so the
real config and stack are never read or written. Only the container this
test started is removed, by name, even when the test fails.

`CRISOL_LIVE_TTL_BACKEND` is `cuda` (default, needs the NVIDIA runtime) or
`cpu` (no GPU).

The file is ordered constants, classes, functions, then tests.
"""

import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from crisol.application.runtime_control import NOTHING_LOADED
from crisol.entrypoints.cli.main import app

pytestmark = pytest.mark.slow

MODEL_VARIABLE = "CRISOL_LIVE_TTL_MODEL"
BACKEND_VARIABLE = "CRISOL_LIVE_TTL_BACKEND"
BACKENDS = ("cuda", "cpu")
REPO_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_DIR = REPO_ROOT / "deploy" / "runtime"
ENV_FILES = (RUNTIME_DIR / ".env", RUNTIME_DIR / ".env.example")
IMAGE_REPOSITORY = "ghcr.io/mostlygeek/llama-swap"
TAG_KEYS = {"cuda": "LLAMA_SWAP_TAG", "cpu": "LLAMA_SWAP_CPU_TAG"}
HARDWARE = {"cuda": "nvidia-smi", "cpu": "fake"}
CONTAINER_PREFIX = "crisol-slow-live-ttl"
ALIAS = "live-ttl"
TTL_SECONDS = 5
LOADED_TEXT = f"unloads after {TTL_SECONDS} s idle"
START_TIMEOUT_SECONDS = 60.0
UNLOAD_DEADLINE_SECONDS = 40.0
POLL_SECONDS = 2.0
DOCKER_TIMEOUT_SECONDS = 120


@dataclass(frozen=True, slots=True)
class LiveSetup:
    """
    What the run needs: the image, the model and the isolated settings.

    :ivar str name: The container name (the only one this test removes).
    :ivar str backend: `cuda` or `cpu`.
    :ivar str image: The pinned image reference.
    :ivar Path model: The `.gguf` file.
    :ivar Path swap_config: The llama-swap config `model apply` writes.
    :ivar int port: The free loopback port that serves the API.
    :ivar dict[str, str] environment: The `CRISOL_*`, HOME and XDG values.
    """

    name: str
    backend: str
    image: str
    model: Path
    swap_config: Path
    port: int
    environment: dict[str, str]


def read_backend() -> str:
    """
    Read the backend from the environment, `cuda` by default.

    :returns: `cuda` or `cpu`.
    :rtype: str
    :raises pytest.fail.Exception: If the value is neither.
    """
    backend = os.environ.get(BACKEND_VARIABLE, "cuda")
    if backend not in BACKENDS:
        pytest.fail(f"{BACKEND_VARIABLE} must be one of {BACKENDS}")
    return backend


def read_model() -> Path:
    """
    Read the model file from the environment, or skip.

    :returns: The `.gguf` path.
    :rtype: Path
    :raises pytest.skip.Exception: If it is unset or not a file.
    """
    value = os.environ.get(MODEL_VARIABLE)
    if not value:
        pytest.skip(f"{MODEL_VARIABLE} is not set (opt-in: make live-ttl)")
    model = Path(value).resolve()
    if not model.is_file():
        pytest.skip(f"{model} is not a file")
    return model


def pinned_image(backend: str) -> str:
    """
    Build the pinned image reference for the backend, or skip.

    :param str backend: `cuda` or `cpu`.
    :returns: The image reference, present locally.
    :rtype: str
    :raises pytest.skip.Exception: If docker, the tag or the image is
        missing.
    """
    if shutil.which("docker") is None or docker("info").returncode != 0:
        pytest.skip("docker is not usable")
    tag = read_tag(TAG_KEYS[backend])
    image = f"{IMAGE_REPOSITORY}:{tag}"
    if docker("image", "inspect", image).returncode != 0:
        pytest.skip(f"image {image} is not present locally")
    return image


def read_tag(key: str) -> str:
    """
    Read a tag from `.env`, falling back to `.env.example`.

    :param str key: The variable name.
    :returns: The tag.
    :rtype: str
    :raises pytest.skip.Exception: If neither file has it.
    """
    for env_file in ENV_FILES:
        if not env_file.is_file():
            continue
        for line in env_file.read_text().splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == key:
                return value.strip()
    pytest.skip(f"{key} not found in {ENV_FILES}")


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
        timeout=DOCKER_TIMEOUT_SECONDS,
    )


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


def models_yaml_text(model: Path) -> str:
    """
    Write the models file: the shared block of the repo and one model.

    :param Path model: The `.gguf` file.
    :returns: The YAML text, with `ttl: 5` on the model and none shared.
    :rtype: str
    """
    shipped = yaml.safe_load((REPO_ROOT / "config/models.yaml").read_text())
    shared = {k: v for k, v in shipped["shared"].items() if k != "ttl"}
    entry = {
        "alias": ALIAS,
        "id": ALIAS,
        "file": model.name,
        "roles": ["chat"],
        "context_length": 2048,
        "ttl": TTL_SECONDS,
    }
    return yaml.safe_dump({"shared": shared, "models": [entry]})


def build_setup(tmp_path: Path) -> LiveSetup:
    """
    Gather the prerequisites and the isolated settings, or skip.

    :param Path tmp_path: Holds every file and folder of the run.
    :returns: The setup.
    :rtype: LiveSetup
    """
    backend = read_backend()
    model = read_model()
    image = pinned_image(backend)
    port = free_port()
    models_file = tmp_path / "models.yaml"
    models_file.write_text(models_yaml_text(model))
    swap_config = tmp_path / "cfg" / "llama-swap.yaml"
    swap_config.parent.mkdir()
    environment = isolated_environment(tmp_path, backend, port, swap_config)
    environment["CRISOL_MODELS_FILE"] = str(models_file)
    name = f"{CONTAINER_PREFIX}-{time.time_ns()}"
    return LiveSetup(
        name, backend, image, model, swap_config, port, environment
    )


def isolated_environment(
    tmp_path: Path, backend: str, port: int, swap_config: Path
) -> dict[str, str]:
    """
    Point HOME, XDG and every `CRISOL_*` path into the temp folder.

    :param Path tmp_path: The temp folder.
    :param str backend: `cuda` or `cpu`.
    :param int port: The free port of the throwaway server.
    :param Path swap_config: Where `model apply` writes the config.
    :returns: The variables to set.
    :rtype: dict[str, str]
    """
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    settings_file = tmp_path / "settings.yaml"
    settings_file.write_text("{}\n")
    return {
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "CRISOL_CONFIG": str(settings_file),
        "CRISOL_PROVIDER": "openai_compat",
        "CRISOL_RUNTIME": "llamaswap",
        "CRISOL_REGISTRY": "yaml",
        "CRISOL_HARDWARE": HARDWARE[backend],
        "CRISOL_BACKEND": backend,
        "CRISOL_LLAMA_SWAP_CONFIG": str(swap_config),
        "CRISOL_BASE_URL": f"http://127.0.0.1:{port}/v1",
        "CRISOL_DEFAULT_MODEL": ALIAS,
        "CRISOL_MODELS_DIR": str(tmp_path / "models"),
        "CRISOL_EVAL_CSV": str(tmp_path / "eval.csv"),
        "CRISOL_BENCH_CSV": str(tmp_path / "bench.csv"),
        "CRISOL_PERF_DIR": str(tmp_path / "perf"),
        "CRISOL_TUNE_DIR": str(tmp_path / "tune"),
    }


def start_container(setup: LiveSetup) -> None:
    """
    Start the throwaway llama-swap container.

    :param LiveSetup setup: The run's setup.
    :returns: Nothing.
    :rtype: None
    :raises pytest.skip.Exception: If the container does not start.
    """
    gpu = ("--gpus", "all") if setup.backend == "cuda" else ()
    result = docker(
        "run",
        "-d",
        "--name",
        setup.name,
        *gpu,
        "-p",
        f"127.0.0.1:{setup.port}:8080",
        "-v",
        f"{setup.model.parent}:/models:ro",
        "-v",
        f"{setup.swap_config.parent}:/app/cfg:ro",
        setup.image,
        "--config",
        "/app/cfg/llama-swap.yaml",
        "--listen",
        "0.0.0.0:8080",
    )
    if result.returncode != 0:
        pytest.skip(f"container did not start: {result.stderr}")


def remove_container(name: str) -> None:
    """
    Force-remove the container with this exact name, if it exists.

    :param str name: The name this test started.
    :returns: Nothing.
    :rtype: None
    """
    docker("rm", "-f", name)


def crisol(args: list[str]) -> str:
    """
    Run the CLI in process and return its output, failing on an error.

    :param list[str] args: The arguments after `crisol`.
    :returns: The standard output.
    :rtype: str
    """
    run = CliRunner().invoke(app, args)
    assert run.exit_code == 0, run.output
    return run.output


def wait_until_up(setup: LiveSetup) -> None:
    """
    Poll `crisol runtime status` until the server answers.

    :param LiveSetup setup: The run's setup.
    :returns: Nothing.
    :rtype: None
    :raises TimeoutError: If the server never answered.
    """
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if CliRunner().invoke(app, ["runtime", "status"]).exit_code == 0:
            return
        time.sleep(1)
    logs = docker("logs", setup.name)
    raise TimeoutError(f"llama-swap did not start: {logs.stdout}{logs.stderr}")


def unloaded_within(seconds: float) -> bool:
    """
    Poll the status until it says nothing is loaded.

    :param float seconds: How long to keep polling.
    :returns: True when "no model is loaded" appeared in time.
    :rtype: bool
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if NOTHING_LOADED in crisol(["runtime", "status"]):
            return True
        time.sleep(POLL_SECONDS)
    return False


@pytest.fixture
def live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[LiveSetup]:
    """
    An isolated environment and a running throwaway llama-swap.

    :param Path tmp_path: Holds every file of the run.
    :param pytest.MonkeyPatch monkeypatch: Sets the isolated variables.
    :returns: The setup; the container is up and answering.
    :rtype: Iterator[LiveSetup]
    """
    setup = build_setup(tmp_path)
    assert setup.port != 8080
    for key, value in setup.environment.items():
        monkeypatch.setenv(key, value)
    crisol(["model", "apply", "--yes"])
    try:
        start_container(setup)
        wait_until_up(setup)
        yield setup
    finally:
        remove_container(setup.name)


@pytest.mark.usefixtures("live")
def test_live_ttl_unloads_the_model_after_the_idle_time() -> None:
    """
    A chat loads the model, and after the 5 s ttl it is unloaded.

    The `live` fixture starts the throwaway server first.

    :returns: Nothing. Passes when the status first shows nothing loaded,
        then (right after a chat) shows the model with `unloads after 5 s
        idle`, and within `UNLOAD_DEADLINE_SECONDS` shows "no model is
        loaded". The generated text is not read.
    :rtype: None
    """
    assert NOTHING_LOADED in crisol(["runtime", "status"])
    crisol(["chat", "hi", "--no-think"])
    status = crisol(["runtime", "status"])
    assert ALIAS in status
    assert LOADED_TEXT in status
    assert unloaded_within(UNLOAD_DEADLINE_SECONDS)
