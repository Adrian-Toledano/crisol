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
from crisol.infrastructure.llamaswap.runtime import (
    LlamaSwapRuntime,
    server_root,
)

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

    build_runtime(handler).unload("qwen3-8b-q4_k_m")
    assert seen == [("POST", "/api/models/unload/qwen3-8b-q4_k_m")]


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


def record_requests(
    seen: list[httpx.Request], reply: httpx.Response | None = None
) -> Handler:
    """
    Make a handler that stores every request and answers 200.

    :param list[httpx.Request] seen: Receives each request.
    :param httpx.Response | None reply: The reply; None sends "OK".
    :returns: The handler.
    :rtype: Handler
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return reply or httpx.Response(200, text="OK")

    return handler


@pytest.mark.parametrize(
    ("model_id", "raw_path"),
    [
        ("a b", b"/api/models/unload/a%20b"),
        ("org/model", b"/api/models/unload/org%2Fmodel"),
        ("a?b#c", b"/api/models/unload/a%3Fb%23c"),
    ],
)
def test_unload_encodes_the_id_as_one_path_segment(
    model_id: str, raw_path: bytes
) -> None:
    """
    Reserved characters in an id, "/" included, are percent-encoded.

    :param str model_id: The id to unload, from the parametrize table.
    :param bytes raw_path: The expected raw request path.
    :returns: Nothing. Passes when one POST has exactly that raw path.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    build_runtime(record_requests(seen)).unload(model_id)
    assert [(r.method, r.url.raw_path) for r in seen] == [("POST", raw_path)]


@pytest.mark.parametrize("model_id", ["", "  ", ".", ".."])
def test_unload_rejects_an_unusable_id_without_sending(
    model_id: str,
) -> None:
    """
    A blank id, "." or ".." cannot name a model, so nothing is sent.

    :param str model_id: The id, from the parametrize table.
    :returns: Nothing. Passes when ModelNotFound is raised and no request
        was made.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    with pytest.raises(ModelNotFound):
        build_runtime(record_requests(seen)).unload(model_id)
    assert seen == []


@pytest.mark.parametrize("call", ["available", "running", "unload_all"])
def test_404_without_a_model_is_a_plain_provider_error(call: str) -> None:
    """
    A 404 only means ModelNotFound when the call is about one model.

    :param str call: The method name, from the parametrize table.
    :returns: Nothing. Passes when the error type is exactly ProviderError.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(404, text="nope")))
    with pytest.raises(ProviderError) as caught:
        getattr(runtime, call)()
    assert type(caught.value) is ProviderError


@pytest.mark.parametrize("status", [502, 503, 504])
def test_gateway_statuses_are_provider_unavailable(status: int) -> None:
    """
    502, 503 and 504 each give ProviderUnavailable.

    :param int status: The status, from the parametrize table.
    :returns: Nothing. Passes when the error type is ProviderUnavailable.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(status, text="down")))
    with pytest.raises(ProviderUnavailable):
        runtime.available()


@pytest.mark.parametrize("status", [400, 500])
def test_other_error_statuses_are_plain_provider_errors(status: int) -> None:
    """
    400 and 500 give ProviderError, not ProviderUnavailable.

    :param int status: The status, from the parametrize table.
    :returns: Nothing. Passes when the error type is exactly ProviderError.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(status, text="bad")))
    with pytest.raises(ProviderError) as caught:
        runtime.available()
    assert type(caught.value) is ProviderError


def test_error_message_has_the_stripped_body() -> None:
    """
    The body is stripped of whitespace and shown after the status.

    :returns: Nothing. Passes when the message is exactly the expected one.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(500, text="  boom \n")))
    with pytest.raises(ProviderError) as caught:
        runtime.available()
    assert str(caught.value) == "llama-swap error (500): boom"


def test_error_message_truncates_a_long_body_to_200_characters() -> None:
    """
    A long body is cut so a message stays short.

    :returns: Nothing. Passes when exactly 200 body characters are kept.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(500, text="x" * 500)))
    with pytest.raises(ProviderError) as caught:
        runtime.available()
    assert str(caught.value) == "llama-swap error (500): " + "x" * 200


def test_running_without_a_ttl_key_means_never_unloads() -> None:
    """
    A missing ttl is read as None.

    :returns: Nothing. Passes when the model has ttl None.
    :rtype: None
    """
    reply = running_reply({"model": "a", "state": "ready"})
    models = build_runtime(answer(reply)).running()
    assert models == [RunningModel("a", "ready", None)]


@pytest.mark.parametrize("ttl", [-1, True, "5", 1.5, None])
def test_running_rejects_an_invalid_ttl(ttl: object) -> None:
    """
    A negative, boolean, text, float or null ttl is a ProviderError.

    :param object ttl: The ttl, from the parametrize table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    reply = running_reply({"model": "a", "state": "ready", "ttl": ttl})
    with pytest.raises(ProviderError):
        build_runtime(answer(reply)).running()


@pytest.mark.parametrize(
    "entry",
    [
        {"model": "", "state": "ready"},
        {"model": "  ", "state": "ready"},
        {"model": "a", "state": "ready", "ttl": 10**20},
    ],
)
def test_running_turns_values_the_domain_refuses_into_provider_errors(
    entry: dict[str, object],
) -> None:
    """
    A blank id or a huge ttl never leaks ValueError or OverflowError.

    :param dict[str, object] entry: The entry, from the parametrize table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    with pytest.raises(ProviderError):
        build_runtime(answer(running_reply(entry))).running()


@pytest.mark.parametrize(
    ("method", "body"),
    [
        ("running", {"running": {}}),
        ("available", {"data": [{"id": 5}]}),
        ("running", {"running": [{"model": 1, "state": "x"}]}),
        ("running", {"running": [{"model": "a", "state": 2}]}),
        ("available", {"data": {}}),
    ],
)
def test_malformed_entries_are_provider_errors(
    method: str, body: object
) -> None:
    """
    Entries of the wrong type are a ProviderError.

    :param str method: The runtime method to call.
    :param object body: The malformed JSON body.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200, json=body)))
    with pytest.raises(ProviderError):
        getattr(runtime, method)()


@pytest.mark.parametrize(
    "error", [httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow")]
)
def test_is_reachable_is_false_on_a_timeout(error: httpx.HTTPError) -> None:
    """
    A timeout while checking health is False, not an exception.

    :param httpx.HTTPError error: The error the transport raises.
    :returns: Nothing. Passes when is_reachable() is False.
    :rtype: None
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        raise error

    assert build_runtime(handler).is_reachable() is False


def test_is_reachable_gives_every_timeout_two_seconds() -> None:
    """
    The per-request timeout is 2 s for connect, read, write and pool.

    :returns: Nothing. Passes when all four timeouts are 2.0.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    build_runtime(record_requests(seen)).is_reachable()
    timeout = seen[0].extensions["timeout"]
    assert timeout == {"connect": 2.0, "read": 2.0, "write": 2.0, "pool": 2.0}


@pytest.mark.parametrize(
    ("method", "read_timeout"),
    [
        ("available", 5.0),
        ("running", 5.0),
        ("unload_all", 60.0),
    ],
)
def test_each_call_sends_its_own_timeout(
    method: str, read_timeout: float
) -> None:
    """
    List calls wait 5 s to read, unloading waits 60 s, connect is 2 s.

    :param str method: The runtime method to call.
    :param float read_timeout: The expected read timeout in seconds.
    :returns: Nothing. Passes when the request carries those timeouts.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    reply = httpx.Response(200, json={"data": [], "running": []})
    getattr(build_runtime(record_requests(seen, reply)), method)()
    timeout = seen[0].extensions["timeout"]
    assert (timeout["connect"], timeout["read"]) == (2.0, read_timeout)


def test_unload_one_model_waits_60_seconds_to_read() -> None:
    """
    Unloading a single model may wait for the process to stop.

    :returns: Nothing. Passes when connect is 2 s and read is 60 s.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    build_runtime(record_requests(seen)).unload("a")
    timeout = seen[0].extensions["timeout"]
    assert (timeout["connect"], timeout["read"]) == (2.0, 60.0)


def test_is_reachable_is_true_for_a_204_reply() -> None:
    """
    Any 2xx health reply counts, not only 200.

    :returns: Nothing. Passes when is_reachable() is True for a 204.
    :rtype: None
    """
    assert build_runtime(answer(httpx.Response(204))).is_reachable() is True


@pytest.mark.parametrize("entry", [["x"], [1]])
def test_a_running_entry_that_is_not_an_object_is_a_provider_error(
    entry: object,
) -> None:
    """
    A list or a number as a /running entry is a ProviderError.

    :param object entry: The entry, from the parametrize table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    body = {"running": [entry]}
    runtime = build_runtime(answer(httpx.Response(200, json=body)))
    with pytest.raises(ProviderError):
        runtime.running()


@pytest.mark.parametrize("entry", ["x", None])
def test_a_model_entry_that_is_not_an_object_is_a_provider_error(
    entry: object,
) -> None:
    """
    A string or null as a /v1/models entry is a ProviderError.

    :param object entry: The entry, from the parametrize table.
    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    body = {"data": [entry]}
    runtime = build_runtime(answer(httpx.Response(200, json=body)))
    with pytest.raises(ProviderError):
        runtime.available()


def test_is_reachable_is_false_for_an_invalid_url() -> None:
    """
    A base URL httpx cannot parse never makes is_reachable() raise.

    :returns: Nothing. Passes when is_reachable() is False.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200)), "http://h:bad")
    assert runtime.is_reachable() is False


def test_an_invalid_url_is_a_provider_error() -> None:
    """
    A base URL httpx cannot parse is a ProviderError, not an httpx error.

    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200)), "http://h:bad")
    with pytest.raises(ProviderError):
        runtime.available()


def test_a_non_transport_http_error_is_a_provider_error() -> None:
    """
    A decoding error is a ProviderError, and not ProviderUnavailable.

    :returns: Nothing. Passes when the error type is exactly ProviderError.
    :rtype: None
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.DecodingError("bad gzip")

    with pytest.raises(ProviderError) as caught:
        build_runtime(handler).available()
    assert type(caught.value) is ProviderError


def test_default_client_has_the_documented_timeouts_and_no_proxy_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without an injected client, one is built with connect 2 s, read 60 s,
    and trust_env off.

    :param pytest.MonkeyPatch monkeypatch: Replaces httpx.Client.
    :returns: Nothing. Passes when the constructor got those arguments.
    :rtype: None
    """
    given: dict[str, object] = {}
    real_client = httpx.Client

    def fake_client(**kwargs: object) -> httpx.Client:
        given.update(kwargs)
        return real_client()

    monkeypatch.setattr(httpx, "Client", fake_client)
    LlamaSwapRuntime("http://h:1")
    assert given == {
        "timeout": httpx.Timeout(60.0, connect=2.0),
        "trust_env": False,
    }


def test_close_closes_the_injected_client() -> None:
    """
    close() closes the HTTP client.

    :returns: Nothing. Passes when the client reports closed.
    :rtype: None
    """
    transport = httpx.MockTransport(answer(httpx.Response(200)))
    client = httpx.Client(transport=transport)
    LlamaSwapRuntime("http://h:1", client=client).close()
    assert client.is_closed


@pytest.mark.parametrize(
    "base_url",
    [
        "http://h:1",
        "http://h:1/",
        "http://h:1/v1",
        "http://h:1/v1/",
        "http://h:1//v1/",
    ],
)
def test_server_root_drops_v1_and_slashes(base_url: str) -> None:
    """
    Every spelling of the base URL gives the same root.

    :param str base_url: The URL, from the parametrize table.
    :returns: Nothing. Passes when the root is "http://h:1".
    :rtype: None
    """
    assert server_root(base_url) == "http://h:1"


def test_server_root_keeps_a_trailing_x_in_the_host() -> None:
    """
    Only "/" is stripped around "/v1", never other characters.

    :returns: Nothing. Passes when a host ending in "X" is kept whole.
    :rtype: None
    """
    for base_url in ("http://hostX/v1", "http://hostX/v1/", "http://hostX/"):
        assert server_root(base_url) == "http://hostX"


def test_gateway_error_message_names_the_status() -> None:
    """
    A 502 message says llama-swap is unavailable and gives the status.

    :returns: Nothing. Passes when the message is exactly the expected one.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(502, text="down")))
    with pytest.raises(ProviderUnavailable) as caught:
        runtime.available()
    assert str(caught.value) == "llama-swap unavailable (502)"


def test_non_json_reply_message_says_so() -> None:
    """
    The message for a body that is not JSON is the documented one.

    :returns: Nothing. Passes when the message is exactly the expected one.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200, text="<html>")))
    with pytest.raises(ProviderError) as caught:
        runtime.running()
    assert str(caught.value) == "llama-swap reply is not valid JSON"


def test_missing_list_message_names_the_key() -> None:
    """
    The message for a reply without the list names the key.

    :returns: Nothing. Passes when the message is exactly the expected one.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200, json={"data": 1})))
    with pytest.raises(ProviderError) as caught:
        runtime.available()
    assert str(caught.value) == "llama-swap reply has no 'data' list"


def test_missing_text_message_names_the_key() -> None:
    """
    The message for an entry without text names the field.

    :returns: Nothing. Passes when the message is exactly the expected one.
    :rtype: None
    """
    body = {"data": [{"id": 5}]}
    runtime = build_runtime(answer(httpx.Response(200, json=body)))
    with pytest.raises(ProviderError) as caught:
        runtime.available()
    assert str(caught.value) == "llama-swap entry has no text 'id'"


def test_invalid_ttl_message_is_the_documented_one() -> None:
    """
    The message for a bad ttl names the field.

    :returns: Nothing. Passes when the message is exactly the expected one.
    :rtype: None
    """
    reply = running_reply({"model": "a", "state": "ready", "ttl": -1})
    with pytest.raises(ProviderError) as caught:
        build_runtime(answer(reply)).running()
    assert str(caught.value) == "llama-swap entry has an invalid 'ttl'"


def test_domain_refusal_message_has_the_entry_prefix() -> None:
    """
    A value the domain refuses keeps the "entry is invalid" prefix.

    :returns: Nothing. Passes when the message starts with that prefix.
    :rtype: None
    """
    reply = running_reply({"model": "", "state": "ready"})
    with pytest.raises(ProviderError) as caught:
        build_runtime(answer(reply)).running()
    assert str(caught.value).startswith("llama-swap entry is invalid: ")


@pytest.mark.parametrize("model_id", ["", "  ", ".", ".."])
def test_unload_of_an_unusable_id_names_it_in_the_error(
    model_id: str,
) -> None:
    """
    The ModelNotFound for an unusable id carries that id.

    :param str model_id: The id, from the parametrize table.
    :returns: Nothing. Passes when the error's model is the given id.
    :rtype: None
    """
    runtime = build_runtime(answer(httpx.Response(200)))
    with pytest.raises(ModelNotFound) as caught:
        runtime.unload(model_id)
    assert caught.value.model == model_id
