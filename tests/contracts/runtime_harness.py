"""What a contract test needs to know about one ModelRuntime.

Each implementation describes itself with a `RuntimeHarness` and is listed in
`RUNTIME_FACTORIES` so the contract suite picks it up.

The file is ordered constants, classes, then functions.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx

from crisol.domain.models import RunningModel
from crisol.domain.ports import ModelRuntime
from crisol.infrastructure.fakes import FakeRuntime
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from tests.contracts.live_server import (
    DEAD_BASE_URL,
    LIVE_IDLE_MODEL,
    LIVE_MODEL,
    UNKNOWN_MODEL,
    load_model_with_a_tiny_request,
    require_live_server,
    track_for_closing,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
STUB_BASE_URL = "http://stub.test/v1"
LOADED_MODEL = "qwen3-8b-q4_k_m"
IDLE_MODEL = "code-moe"
UNLOAD_PATH = "/api/models/unload"


@dataclass(frozen=True, slots=True)
class RuntimeHarness:
    """
    One implementation of `ModelRuntime`, ready for the contract tests.

    :ivar ModelRuntime runtime: A reachable runtime that has `loaded_model`
        running and `idle_model` available but not running.
    :ivar str loaded_model: An available model that is running.
    :ivar str idle_model: An available model that is not running.
    :ivar str unknown_model: An id the runtime does not know.
    :ivar Callable[[], ModelRuntime] make_unreachable: Builds a runtime of
        the same kind whose engine cannot be reached.
    """

    runtime: ModelRuntime
    loaded_model: str
    idle_model: str
    unknown_model: str
    make_unreachable: Callable[[], ModelRuntime]


@dataclass(frozen=True, slots=True)
class RuntimeFactory:
    """
    A named way to build a `RuntimeHarness`.

    :ivar str name: Label shown in the test ids.
    :ivar Callable[[], RuntimeHarness] build: Builds a fresh harness.
    :ivar bool slow: True when it needs a real server or a GPU.
    """

    name: str
    build: Callable[[], RuntimeHarness]
    slow: bool = False


class StubLlamaSwap:
    """
    A stateful stand-in for llama-swap, answering from the fixtures.

    Unloading really removes models from the running list, so the
    idempotence and "running is empty" invariants can be observed.
    """

    def __init__(self) -> None:
        """
        Load the fixtures that describe the server.

        :returns: Nothing.
        :rtype: None
        """
        models = read_fixture("llamaswap_models.json")
        self._models = [entry["id"] for entry in models["data"]]
        self._running: list[dict[str, Any]] = read_fixture(
            "llamaswap_running.json"
        )["running"]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        """
        Answer one request the way llama-swap v280 does.

        :param httpx.Request request: What the runtime sent.
        :returns: The reply for that method and path.
        :rtype: httpx.Response
        """
        path = request.url.path
        if (request.method, path) == ("GET", "/health"):
            return httpx.Response(200, text="OK")
        if (request.method, path) == ("GET", "/v1/models"):
            return httpx.Response(
                200, json=read_fixture("llamaswap_models.json")
            )
        if (request.method, path) == ("GET", "/running"):
            return httpx.Response(200, json={"running": self._running})
        if request.method == "POST" and path.startswith(UNLOAD_PATH):
            return self.unload(path.removeprefix(UNLOAD_PATH).strip("/"))
        return httpx.Response(404, text="404 page not found")

    def unload(self, model_id: str) -> httpx.Response:
        """
        Unload one model, or all of them when the id is empty.

        :param str model_id: The model to unload, or "" for all.
        :returns: The reply llama-swap sends for that case.
        :rtype: httpx.Response
        """
        if not model_id:
            self._running = []
            return httpx.Response(200, json={"msg": "ok"})
        if model_id not in self._models:
            return httpx.Response(404, text="model not found")
        self._running = [e for e in self._running if e["model"] != model_id]
        return httpx.Response(200, text="OK")


def read_fixture(name: str) -> dict[str, Any]:
    """
    Read a JSON fixture.

    :param str name: File name inside tests/fixtures.
    :returns: The decoded object.
    :rtype: dict[str, Any]
    """
    decoded: dict[str, Any] = json.loads((FIXTURES / name).read_text())
    return decoded


def refuse_connection(_request: httpx.Request) -> httpx.Response:
    """
    Play a server that nobody is listening on.

    :param httpx.Request _request: Any request; it is ignored.
    :returns: Nothing; it always raises.
    :rtype: httpx.Response
    :raises httpx.ConnectError: Always.
    """
    raise httpx.ConnectError("connection refused")


def build_fake_harness() -> RuntimeHarness:
    """
    Describe FakeRuntime with one running and one idle model.

    :returns: A harness whose unreachable variant is a fake that is down.
    :rtype: RuntimeHarness
    """
    loaded = RunningModel(LOADED_MODEL, "ready", timedelta(seconds=300))
    return RuntimeHarness(
        runtime=FakeRuntime((LOADED_MODEL, IDLE_MODEL), (loaded,)),
        loaded_model=LOADED_MODEL,
        idle_model=IDLE_MODEL,
        unknown_model="not-a-model",
        make_unreachable=lambda: FakeRuntime(reachable=False),
    )


def build_llamaswap_harness() -> RuntimeHarness:
    """
    Describe LlamaSwapRuntime talking to a stub llama-swap.

    No network is used: the HTTP client's transport is the stub.

    :returns: A harness whose unreachable variant gets "connection refused".
    :rtype: RuntimeHarness
    """

    def build(
        handler: Callable[[httpx.Request], httpx.Response],
    ) -> ModelRuntime:
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return LlamaSwapRuntime(STUB_BASE_URL, client=client)

    return RuntimeHarness(
        runtime=build(StubLlamaSwap()),
        loaded_model=LOADED_MODEL,
        idle_model=IDLE_MODEL,
        unknown_model="not-a-model",
        make_unreachable=lambda: build(refuse_connection),
    )


def build_live_harness() -> RuntimeHarness:
    """
    Describe LlamaSwapRuntime talking to a real llama-swap.

    The harness loads `qwen3-8b-q4_k_m` with a one-token request, so the
    "loaded model" part of the contract holds. The conftest leaves the
    server unloaded after each test.

    :returns: A harness whose unreachable variant points at a port nobody
        listens on.
    :rtype: RuntimeHarness
    :raises pytest.skip.Exception: If no llama-swap answers.
    """
    base_url = require_live_server()
    load_model_with_a_tiny_request(base_url, LIVE_MODEL)
    return RuntimeHarness(
        runtime=track_for_closing(LlamaSwapRuntime(base_url)),
        loaded_model=LIVE_MODEL,
        idle_model=LIVE_IDLE_MODEL,
        unknown_model=UNKNOWN_MODEL,
        make_unreachable=lambda: track_for_closing(
            LlamaSwapRuntime(DEAD_BASE_URL)
        ),
    )


RUNTIME_FACTORIES: list[RuntimeFactory] = [
    RuntimeFactory("fake", build_fake_harness),
    RuntimeFactory("llamaswap-stub", build_llamaswap_harness),
    RuntimeFactory("llamaswap-live", build_live_harness, slow=True),
]
"""Every implementation the contract suite runs against.

Add one entry when you add a `ModelRuntime` implementation.
"""
