"""A smoke test of the real Open WebUI stack: up, healthy, down.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_live_open_webui.py`. It uses
the real `crisol ui` code path and real Docker. It never touches a
container it did not start: it skips when port 3001 is busy (run
`crisol ui stop` first), and it skips when Docker, `deploy/runtime/.env`
or llama-swap is missing. It does not drive the web page or create
accounts.

The file is ordered constants, classes, functions, then tests.
"""

import json
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.ui import UI_HOST, UI_PORT, UI_URL
from crisol.bootstrap import build_ui_controller
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.llamaswap.config_reader import LlamaSwapConfigReader
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from tests.contracts.live_server import require_live_server

pytestmark = pytest.mark.slow

REPO_ROOT = Path(__file__).resolve().parents[2]
COMPOSE_FILE = Path("deploy/runtime/compose.yaml")
ENV_FILE = REPO_ROOT / "deploy" / "runtime" / ".env"
LLAMA_SWAP_CONFIG = REPO_ROOT / "deploy" / "runtime" / "llama-swap.yaml"

START_TIMEOUT_SECONDS = 360.0
POLL_SECONDS = 3.0
VOLUME_SUFFIX = "open-webui-data"
SERVICE_LABEL = "label=com.docker.compose.service"
PASSING_CHECKS = ("Open WebUI reachable", "Image pinned")
LISTEN_ADDRESS = f"{UI_HOST}:{UI_PORT}"


@dataclass(frozen=True, slots=True)
class Stack:
    """
    The pieces of the real stack the test needs.

    :ivar Callable[[], bool] up: Runs `crisol ui start` (real wiring).
    :ivar Callable[[], None] down: Runs `crisol ui stop` (real wiring).
    """

    up: Callable[[], bool]
    down: Callable[[], None]


@pytest.fixture
def stack(monkeypatch: pytest.MonkeyPatch) -> Stack:
    """
    The real controller, or a skip when the stack is not ready.

    :param pytest.MonkeyPatch monkeypatch: Moves to the checkout root and
        selects the llama-swap runtime for the doctor.
    :returns: The `up` and `down` actions of the real controller.
    :rtype: Stack
    """
    require_docker()
    if not ENV_FILE.is_file():
        pytest.skip(f"{ENV_FILE} not found; copy .env.example (runtime.md)")
    require_live_server()
    if port_is_busy():
        pytest.skip(
            f"port {UI_PORT} is in use (maybe your own Open WebUI); "
            "run 'crisol ui stop' first. Nothing was touched."
        )
    monkeypatch.chdir(REPO_ROOT)
    monkeypatch.setenv("CRISOL_RUNTIME", "llamaswap")
    controller = build_ui_controller(COMPOSE_FILE)
    return Stack(up=controller.up, down=controller.down)


def require_docker() -> None:
    """
    Skip the test when Docker is missing or not usable by this user.

    :returns: Nothing.
    :rtype: None
    :raises pytest.skip.Exception: If `docker info` does not succeed.
    """
    if shutil.which("docker") is None:
        pytest.skip("docker is not installed")
    probe = docker("info")
    if probe.returncode != 0:
        pytest.skip("docker is not usable by this user")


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


def port_is_busy() -> bool:
    """
    Say whether something accepts connections on the UI port.

    :returns: True when a connection to 127.0.0.1:3001 succeeds.
    :rtype: bool
    """
    with socket.socket() as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((UI_HOST, UI_PORT)) == 0


def wait_until_2xx(url: str) -> bool:
    """
    Poll a URL until it answers 2xx or the start timeout passes.

    :param str url: The URL to poll.
    :returns: True when a 2xx answer came in time.
    :rtype: bool
    """
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if answers_2xx(url):
            return True
        time.sleep(POLL_SECONDS)
    return False


def answers_2xx(url: str) -> bool:
    """
    Make one request and say whether the answer was 2xx.

    :param str url: The URL to request.
    :returns: False on any connection problem or non-2xx status.
    :rtype: bool
    """
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            status: int = response.status
            return 200 <= status < 300
    except (urllib.error.URLError, OSError):
        return False


def listening_addresses() -> list[str]:
    """
    List the local addresses that listen on the UI port.

    :returns: The `address:port` of each listener, from `ss`.
    :rtype: list[str]
    """
    out = subprocess.run(
        ("ss", "-ltnH", f"sport = :{UI_PORT}"),
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    ).stdout
    return [line.split()[3] for line in out.splitlines() if line.strip()]


def container_ids(service: str) -> list[str]:
    """
    Find the running containers of one Compose service.

    :param str service: The Compose service name.
    :returns: Their ids (empty when none runs).
    :rtype: list[str]
    """
    result = docker("ps", "-q", "--filter", f"{SERVICE_LABEL}={service}")
    return result.stdout.split()


def volume_names() -> list[str]:
    """
    List the Docker volumes whose name ends with the data volume name.

    :returns: The matching volume names.
    :rtype: list[str]
    """
    names = docker("volume", "ls", "-q").stdout.split()
    return [name for name in names if name.endswith(VOLUME_SUFFIX)]


def doctor_statuses() -> dict[str, str]:
    """
    Run the real `crisol doctor --json` and map each check to its status.

    :returns: Check name to lowercase status.
    :rtype: dict[str, str]
    """
    result = CliRunner().invoke(app, ["doctor", "--json"])
    checks = json.loads(result.output)["checks"]
    return {check["name"]: check["status"] for check in checks}


def test_open_webui_starts_on_loopback_and_down_keeps_the_rest(
    stack: Stack,
) -> None:
    """
    `ui start` gives a healthy loopback-only UI; `ui stop` leaves the rest.

    :param Stack stack: The real controller actions, from the fixture.
    :returns: Nothing. Passes when the UI answers 2xx within the timeout,
        listens on 127.0.0.1 only with host networking, llama-swap serves
        the configured models, the doctor passes its two UI checks, and
        after `down` the port is free while llama-swap and the data volume
        remain.
    :rtype: None
    """
    try:
        stack.up()
        assert wait_until_2xx(UI_URL)
        assert listening_addresses() == [LISTEN_ADDRESS]
        assert_host_networking()
        assert_models_and_doctor()
    finally:
        stack.down()
    assert not port_is_busy()
    assert container_ids("llama-swap")
    assert volume_names()


def assert_host_networking() -> None:
    """
    Check that the UI container uses host networking, no published ports.

    :returns: Nothing.
    :rtype: None
    """
    ids = container_ids("open-webui")
    assert len(ids) == 1
    fmt = "{{.HostConfig.NetworkMode}} {{json .HostConfig.PortBindings}}"
    out = docker("inspect", "-f", fmt, ids[0]).stdout.split()
    assert out[0] == "host"
    assert out[1] in ("{}", "null")


def assert_models_and_doctor() -> None:
    """
    Check llama-swap's models and the two doctor checks of the UI.

    :returns: Nothing.
    :rtype: None
    """
    runtime = LlamaSwapRuntime("http://127.0.0.1:8080/v1")
    try:
        served = set(runtime.available())
    finally:
        runtime.close()
    configured = {
        m.id for m in LlamaSwapConfigReader(LLAMA_SWAP_CONFIG).models()
    }
    assert served == configured
    statuses = doctor_statuses()
    assert [statuses.get(name) for name in PASSING_CHECKS] == ["pass", "pass"]
