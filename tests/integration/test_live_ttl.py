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

The file is ordered by the stepdown rule: constants, the class, the test,
the fixture, then the helpers in the order they are called.
"""

import os
import shutil
import socket
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from crisol.application.runtime_control import NOTHING_LOADED
from crisol.entrypoints.cli.main import app
from tests.integration.docker_support import docker, read_env_value

pytestmark = pytest.mark.slow

REPO_ROOT = Path(__file__).resolve().parents[2]
ALIAS = "live-ttl"
TTL_SECONDS = 5
SLOW_DOCKER_SECONDS = 120
# Read at import, before the autouse fixture moves HOME: docker finds its
# contexts and credentials through these, so every call must keep them.
REAL_DOCKER_ENVIRONMENT = {
    "DOCKER_CONFIG": str(Path.home() / ".docker"),
    **{
        name: os.environ[name]
        for name in ("DOCKER_CONFIG", "DOCKER_HOST", "DOCKER_CONTEXT")
        if name in os.environ
    },
}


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


@pytest.mark.usefixtures("live")
def test_live_ttl_unloads_the_model_after_the_idle_time() -> None:
    """
    A chat loads the model, and after the 5 s ttl it is unloaded.

    The `live` fixture starts the throwaway server first.

    :returns: Nothing. Passes when the status first shows nothing loaded,
        then (right after a chat) shows the model with `unloads after 5 s
        idle`, and within 40 s shows "no model is
        loaded". The generated text is not read.
    :rtype: None
    """
    loaded_text = f"unloads after {TTL_SECONDS} s idle"
    unload_deadline_seconds = 40.0
    assert NOTHING_LOADED in crisol(["runtime", "status"])
    crisol(["chat", "hi", "--no-think"])
    status = crisol(["runtime", "status"])
    assert ALIAS in status
    assert loaded_text in status
    assert unloaded_within(unload_deadline_seconds)


@pytest.fixture
def live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[LiveSetup]:
    """
    An isolated environment and a running throwaway llama-swap.

    Docker keeps the real shell's config and context, so the image check,
    the run and the removal all talk to the same daemon.

    :param Path tmp_path: Holds every file of the run.
    :param pytest.MonkeyPatch monkeypatch: Sets the isolated variables.
    :returns: The setup; the container is up and answering.
    :rtype: Iterator[LiveSetup]
    """
    for key, value in REAL_DOCKER_ENVIRONMENT.items():
        monkeypatch.setenv(key, value)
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
    environment = isolated_settings(tmp_path, backend, port, swap_config)
    environment["CRISOL_MODELS_FILE"] = str(models_file)
    container_prefix = "crisol-slow-live-ttl"
    name = f"{container_prefix}-{time.time_ns()}"
    return LiveSetup(
        name, backend, image, model, swap_config, port, environment
    )


def read_backend() -> str:
    """
    Read the backend from the environment, `cuda` by default.

    :returns: `cuda` or `cpu`.
    :rtype: str
    :raises pytest.fail.Exception: If the value is neither.
    """
    variable = "CRISOL_LIVE_TTL_BACKEND"
    backends = ("cuda", "cpu")
    backend = os.environ.get(variable, "cuda")
    if backend not in backends:
        pytest.fail(f"{variable} must be one of {backends}")
    return backend


def read_model() -> Path:
    """
    Read the model file from the environment, or skip.

    :returns: The `.gguf` path.
    :rtype: Path
    :raises pytest.skip.Exception: If it is unset or not a file.
    """
    variable = "CRISOL_LIVE_TTL_MODEL"
    value = os.environ.get(variable)
    if not value:
        pytest.skip(f"{variable} is not set (opt-in: make live-ttl)")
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
    tag_keys = {"cuda": "LLAMA_SWAP_TAG", "cpu": "LLAMA_SWAP_CPU_TAG"}
    repository = "ghcr.io/mostlygeek/llama-swap"
    tag = read_tag(tag_keys[backend])
    image = f"{repository}:{tag}"
    inspect = docker("image", "inspect", image, timeout=SLOW_DOCKER_SECONDS)
    if inspect.returncode != 0:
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
    runtime_dir = REPO_ROOT / "deploy" / "runtime"
    env_files = (runtime_dir / ".env", runtime_dir / ".env.example")
    for env_file in env_files:
        if env_file.is_file():
            value = read_env_value(env_file.read_text(), key)
            if value is not None:
                return value
    pytest.skip(f"{key} not found in {env_files}")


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


def isolated_settings(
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
    hardware = {"cuda": "nvidia-smi", "cpu": "fake"}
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
        "CRISOL_HARDWARE": hardware[backend],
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
        timeout=SLOW_DOCKER_SECONDS,
    )
    if result.returncode != 0:
        pytest.skip(f"container did not start: {result.stderr}")


def wait_until_up(setup: LiveSetup) -> None:
    """
    Poll `crisol runtime status` until the server answers.

    :param LiveSetup setup: The run's setup.
    :returns: Nothing.
    :rtype: None
    :raises TimeoutError: If the server never answered.
    """
    start_timeout_seconds = 60.0
    deadline = time.monotonic() + start_timeout_seconds
    while time.monotonic() < deadline:
        if CliRunner().invoke(app, ["runtime", "status"]).exit_code == 0:
            return
        time.sleep(1)
    logs = docker("logs", setup.name)
    raise TimeoutError(f"llama-swap did not start: {logs.stdout}{logs.stderr}")


def remove_container(name: str) -> None:
    """
    Force-remove the container with this exact name, if it exists.

    :param str name: The name this test started.
    :returns: Nothing.
    :rtype: None
    """
    docker("rm", "-f", name)


def unloaded_within(seconds: float) -> bool:
    """
    Poll the status until it says nothing is loaded.

    :param float seconds: How long to keep polling.
    :returns: True when "no model is loaded" appeared in time.
    :rtype: bool
    """
    poll_seconds = 2.0
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if NOTHING_LOADED in crisol(["runtime", "status"]):
            return True
        time.sleep(poll_seconds)
    return False
