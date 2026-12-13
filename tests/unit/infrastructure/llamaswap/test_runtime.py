"""Tests for LlamaSwapRuntime: the llama-swap endpoints and their errors.

No network is used. An `httpx.MockTransport` plays the server. The contract
suite (tests/contracts) covers the port invariants; these tests cover what is
specific to llama-swap: the URLs, the wire format and the error mapping.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Callable
from datetime import timedelta

import httpx
import pytest

from crisol.domain.errors import (
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.models import RunningModel
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime

Handler = Callable[[httpx.Request], httpx.Response]


def build_runtime(
    handler: Handler, base_url: str = "http://stub.test:8080/v1"
) -> LlamaSwapRuntime:
    """
    Build a runtime whose server is `handler`.

    :param Handler handler: Answers every request.
    :param str base_url: The base URL to give the runtime.
    :returns: The runtime.
    :rtype: LlamaSwapRuntime
    """
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return LlamaSwapRuntime(base_url, client=client)


def answer(response: httpx.Response) -> Handler:
    """
    Make a handler that always sends the same reply.

    :param httpx.Response response: The reply.
    :returns: The handler.
    :rtype: Handler
    """
    return lambda _request: response


def running_reply(*entries: dict[str, object]) -> httpx.Response:
    """
    Build a `/running` reply.

    :param dict[str, object] entries: The process entries.
    :returns: A 200 reply with the entries.
    :rtype: httpx.Response
    """
    return httpx.Response(200, json={"running": list(entries)})


def test_available_reads_ids_from_v1_models() -> None:
    """
    available() asks GET /v1/models and returns the ids in order.

    :returns: Nothing. Passes when the path and the ids are as expected.
    :rtype: None
    """
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        data = [{"id": "b"}, {"id": "a"}]
        return httpx.Response(200, json={"object": "list", "data": data})

    assert build_runtime(handler).available() == ["b", "a"]
    assert seen == ["/v1/models"]


def test_base_url_may_omit_v1_or_end_with_a_slash() -> None:
    """
    The root is derived from base_url whether or not it ends in /v1 or /.

    :returns: Nothing. Passes when every form reaches /v1/models.
    :rtype: None
    """
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json={"data": []})

    for base_url in ("http://h:1", "http://h:1/", "http://h:1/v1/"):
        build_runtime(handler, base_url).available()
    assert seen == ["/v1/models"] * 3


def test_running_maps_state_and_ttl() -> None:
    """
    running() passes state through and turns ttl seconds into a timedelta.

    :returns: Nothing. Passes when the models match the reply.
    :rtype: None
    """
    reply = running_reply(
        {"model": "a", "state": "ready", "ttl": 300},
        {"model": "b", "state": "whatever", "ttl": 0},
    )
    assert build_runtime(answer(reply)).running() == [
        RunningModel("a", "ready", timedelta(seconds=300)),
        RunningModel("b", "whatever", None),
    ]


def test_running_is_empty_when_nothing_runs() -> None:
    """
    An empty list in the reply gives an empty list.

    :returns: Nothing. Passes when running() is [].
    :rtype: None
    """
    assert build_runtime(answer(running_reply())).running() == []


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        {"running": "x"},
        {"running": [{"state": "ready"}]},
        {"running": [{"model": "a", "state": "ready", "ttl": "5"}]},
    ],
)
def test_running_rejects_a_malformed_reply(body: object) -> None:
    """
    A reply of the wrong shape is a ProviderError, not a crash.

    :param object body: A malformed JSON body, from the parametrize table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200, json=body)))
    with pytest.raises(ProviderError):
        runtime.running()


def test_reply_that_is_not_json_is_a_provider_error() -> None:
    """
    A 200 whose body is not JSON is a ProviderError.

    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200, text="<html>")))
    with pytest.raises(ProviderError):
        runtime.running()


def test_unload_all_posts_to_the_unload_endpoint() -> None:
    """
    unload_all() sends POST /api/models/unload.

    :returns: Nothing. Passes when the method and path match.
    :rtype: None
    """
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        return httpx.Response(200, json={"msg": "ok"})

    build_runtime(handler).unload_all()
    assert seen == [("POST", "/api/models/unload")]


def test_unload_posts_to_the_per_model_endpoint() -> None:
    """
    unload(id) sends POST /api/models/unload/<id>.

    :returns: Nothing. Passes when the method and path match.
    :rtype: None
    """
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        return httpx.Response(200, text="OK")

    build_runtime(handler).unload("chat-dense")
    assert seen == [("POST", "/api/models/unload/chat-dense")]


@pytest.mark.parametrize(
    "text", ["model not found", "no local server found for requested model"]
)
def test_unload_maps_both_404_replies_to_model_not_found(text: str) -> None:
    """
    Both 404 messages of llama-swap mean the id is not one we can unload.

    :param str text: The 404 body, from the parametrize table.
    :returns: Nothing. Passes when ModelNotFound names the id.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(404, text=text)))
    with pytest.raises(ModelNotFound) as caught:
        runtime.unload("ghost")
    assert caught.value.model == "ghost"


def test_server_error_is_a_provider_error() -> None:
    """
    A 500 is a plain ProviderError, not ProviderUnavailable.

    :returns: Nothing. Passes when the error type is exactly ProviderError.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(500, text="boom")))
    with pytest.raises(ProviderError) as caught:
        runtime.unload_all()
    assert type(caught.value) is ProviderError


def test_bad_gateway_is_provider_unavailable() -> None:
    """
    502, 503 and 504 mean the engine is not there: ProviderUnavailable.

    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(503, text="down")))
    with pytest.raises(ProviderUnavailable):
        runtime.available()


def test_timeout_is_provider_unavailable() -> None:
    """
    A timeout becomes ProviderUnavailable, never an httpx error.

    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderUnavailable):
        build_runtime(handler).running()


def test_is_reachable_uses_health_with_a_short_timeout() -> None:
    """
    is_reachable() asks GET /health and allows at most 2 seconds.

    :returns: Nothing. Passes when the path and timeout match.
    :rtype: None
    """
    seen: list[tuple[str, float | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeout = request.extensions["timeout"]["read"]
        seen.append((request.url.path, timeout))
        return httpx.Response(200, text="OK")

    assert build_runtime(handler).is_reachable() is True
    assert seen == [("/health", 2.0)]


@pytest.mark.parametrize(
    "reply", [httpx.Response(500), httpx.Response(404), httpx.Response(503)]
)
def test_is_reachable_is_false_on_an_error_status(
    reply: httpx.Response,
) -> None:
    """
    A non-2xx health reply means not reachable, with no exception.

    :param httpx.Response reply: The health reply, from the table.
    :returns: Nothing. Passes when is_reachable() is False.
    :rtype: None
    """
    assert build_runtime(answer(reply)).is_reachable() is False
