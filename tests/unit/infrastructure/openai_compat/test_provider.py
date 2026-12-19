"""Tests for OpenAICompatProvider: the HTTP side of the OpenAI adapter.

No network is used. An `httpx.MockTransport` plays the server, so each test
decides exactly what the "server" sends back, including broken replies and
dropped connections. The contract suite (tests/contracts) checks that the
provider obeys the LLMProvider port; these tests cover the HTTP details.

The file is ordered constants, classes, functions, then tests.
"""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
    Timings,
    Usage,
)
from crisol.domain.errors import (
    InvalidRequest,
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.ports import LLMProvider
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider

BASE_URL = "http://server.test/v1"
RECORDED_STREAM = (
    Path(__file__).resolve().parents[3] / "fixtures" / "llamaswap_stream.sse"
)
REQUEST = ChatRequest(
    model="m",
    messages=(Message(Role.USER, "hi"),),
    options=GenerationOptions(temperature=0.0),
)
REPLY = {
    "model": "m",
    "choices": [
        {
            "message": {"role": "assistant", "content": "hello"},
            "finish_reason": "stop",
        }
    ],
    "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    "timings": {"prompt_per_second": 50.0, "predicted_per_second": 10.0},
}
STREAM_EVENTS: list[dict[str, Any]] = [
    {"choices": [{"delta": {"content": "hel"}}]},
    {"choices": [{"delta": {"content": "lo"}}]},
    {
        "choices": [{"delta": {}, "finish_reason": "stop"}],
        "timings": {"prompt_per_second": 50.0, "predicted_per_second": 10.0},
    },
    {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 2}},
]
Handler = Callable[[httpx.Request], httpx.Response]


class PiecewiseStream(httpx.SyncByteStream):
    """
    A response body delivered in pieces, optionally failing part-way.

    :ivar list[bytes] pieces: The reads to deliver, in order.
    :ivar Exception | None error: Raised after the last piece, if set.
    """

    def __init__(
        self, pieces: list[bytes], error: Exception | None = None
    ) -> None:
        """
        Remember what to deliver.

        :param list[bytes] pieces: The reads to deliver, in order.
        :param Exception | None error: Raised after the last piece, if set.
        :returns: Nothing.
        :rtype: None
        """
        self.pieces = pieces
        self.error = error

    def __iter__(self) -> Iterator[bytes]:
        """
        Deliver the pieces, then fail if an error was given.

        :returns: An iterator over the pieces.
        :rtype: Iterator[bytes]
        :raises Exception: The stored error, after the last piece.
        """
        yield from self.pieces
        if self.error is not None:
            raise self.error


def make_provider(handler: Handler) -> OpenAICompatProvider:
    """
    Build a provider whose "server" is `handler`.

    :param Handler handler: Called with each request; returns the reply.
    :returns: A provider that talks to `BASE_URL` through the handler.
    :rtype: OpenAICompatProvider
    """
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatProvider(base_url=BASE_URL, client=client)


def reply_with(response: httpx.Response) -> OpenAICompatProvider:
    """
    Build a provider whose server always sends `response`.

    :param httpx.Response response: The reply to send for every request.
    :returns: A provider talking to that server.
    :rtype: OpenAICompatProvider
    """
    return make_provider(lambda _request: response)


def failing_with(error: Exception) -> OpenAICompatProvider:
    """
    Build a provider whose server fails every request with `error`.

    :param Exception error: Raised by the transport, for example a
        `httpx.ConnectError`.
    :returns: A provider talking to that server.
    :rtype: OpenAICompatProvider
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        raise error

    return make_provider(handler)


def sse_text(events: list[dict[str, Any]], done: bool = True) -> str:
    """
    Write events as the text of an SSE stream.

    :param list[dict[str, Any]] events: The JSON events, in order.
    :param bool done: True to add the closing `[DONE]` event.
    :returns: The stream text.
    :rtype: str
    """
    lines = [f"data: {json.dumps(event)}\n\n" for event in events]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines)


def sse_response(text: str, pieces: int = 1) -> httpx.Response:
    """
    Make a streamed 200 reply whose body arrives in `pieces` reads.

    :param str text: The SSE text.
    :param int pieces: How many reads to cut the text into, at least 1.
    :returns: A response with an event-stream body.
    :rtype: httpx.Response
    """
    data = text.encode()
    size = max(1, len(data) // pieces)
    reads = [data[i : i + size] for i in range(0, len(data), size)]
    return httpx.Response(200, stream=PiecewiseStream(reads))


def test_provider_satisfies_the_port() -> None:
    """
    The provider can be used wherever an `LLMProvider` is expected.

    :returns: Nothing. Passes when `isinstance` accepts it.
    :rtype: None
    """
    assert isinstance(reply_with(httpx.Response(200, json=REPLY)), LLMProvider)


def test_chat_posts_the_request_to_chat_completions() -> None:
    """
    `chat` sends one POST to `<base_url>/chat/completions` with the JSON body.

    :returns: Nothing. Passes when method, URL and body are as expected.
    :rtype: None
    """
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=REPLY)

    make_provider(handler).chat(REQUEST)
    assert len(seen) == 1
    assert seen[0].method == "POST"
    assert str(seen[0].url) == f"{BASE_URL}/chat/completions"
    body = json.loads(seen[0].content)
    assert body["model"] == "m"
    assert body["stream"] is False
    assert body["temperature"] == 0.0


def test_trailing_slash_in_base_url_is_harmless() -> None:
    """
    `http://host/v1/` and `http://host/v1` reach the same endpoint.

    :returns: Nothing. Passes when the URL has no double slash.
    :rtype: None
    """
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json=REPLY)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    OpenAICompatProvider(BASE_URL + "/", client=client).chat(REQUEST)
    assert seen == [f"{BASE_URL}/chat/completions"]


def test_chat_returns_the_parsed_reply() -> None:
    """
    The reply text, usage and timings come back as domain objects.

    :returns: Nothing. Passes when all three match the server's reply.
    :rtype: None
    """
    result = reply_with(httpx.Response(200, json=REPLY)).chat(REQUEST)
    assert result.message.content == "hello"
    assert result.usage == Usage(3, 2)
    assert result.timings == Timings(50.0, 10.0, None)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"error": {"code": "model_not_found"}}),
        httpx.Response(
            404, json={"error": {"message": "The model `m` does not exist"}}
        ),
        httpx.Response(
            400, json={"error": "could not find real modelID for m"}
        ),
        httpx.Response(
            404,
            json={
                "src": "llama-swap",
                "error": {
                    "message": "no router for requested model",
                    "type": "invalid_request_error",
                    "param": None,
                    "code": "not_found",
                },
            },
        ),
    ],
    ids=["code", "openai-message", "llama-swap-message", "llama-swap-v280"],
)
def test_unknown_model_replies_become_model_not_found(
    response: httpx.Response,
) -> None:
    """
    The different ways servers say "no such model" give one error.

    :param httpx.Response response: The server reply, from the parametrize
        table.
    :returns: Nothing. Passes when ModelNotFound names the requested model.
    :rtype: None
    """
    with pytest.raises(ModelNotFound) as raised:
        reply_with(response).chat(REQUEST)
    assert raised.value.model == "m"


@pytest.mark.parametrize(
    "message",
    [
        "Unknown parameter 'top_k' for model qwen",
        "unknown field in request; model must be a string",
        "model qwen: max_tokens not found in allowed range",
    ],
    ids=["unknown-parameter", "unknown-field", "other-not-found"],
)
def test_other_errors_that_mention_the_model_are_not_model_not_found(
    message: str,
) -> None:
    """
    Only a missing model gives `ModelNotFound`, not any message naming one.

    :param str message: The server's message, from the parametrize table.
    :returns: Nothing. Passes when the error is `InvalidRequest`.
    :rtype: None
    """
    response = httpx.Response(400, json={"error": {"message": message}})
    with pytest.raises(InvalidRequest):
        reply_with(response).chat(REQUEST)


def test_404_that_is_not_about_a_model_points_at_the_url() -> None:
    """
    A bare 404 usually means a wrong `base_url`, not a missing model.

    :returns: Nothing. Passes when a plain ProviderError mentions the URL.
    :rtype: None
    """
    with pytest.raises(ProviderError, match="base_url") as raised:
        reply_with(httpx.Response(404, text="404 page not found")).chat(
            REQUEST
        )
    assert not isinstance(raised.value, ModelNotFound)


@pytest.mark.parametrize("status", [400, 401, 422])
def test_rejected_requests_become_invalid_request(status: int) -> None:
    """
    A 4xx that is not about the model means the request was refused.

    :param int status: The HTTP status, from the parametrize table.
    :returns: Nothing. Passes when InvalidRequest carries the server's text.
    :rtype: None
    """
    response = httpx.Response(status, json={"error": {"message": "too long"}})
    with pytest.raises(InvalidRequest, match="too long"):
        reply_with(response).chat(REQUEST)


@pytest.mark.parametrize("status", [502, 503, 504])
def test_gateway_errors_mean_the_server_is_unavailable(status: int) -> None:
    """
    Bad gateway, unavailable and timeout from a proxy are "cannot reach".

    :param int status: The HTTP status, from the parametrize table.
    :returns: Nothing. Passes when ProviderUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(ProviderUnavailable):
        reply_with(httpx.Response(status, text="down")).chat(REQUEST)


def test_other_server_errors_are_a_plain_provider_error() -> None:
    """
    A 500 is a failure, but neither "unavailable" nor "invalid request".

    :returns: Nothing. Passes when the error is exactly `ProviderError`.
    :rtype: None
    """
    response = httpx.Response(500, json={"error": {"message": "boom"}})
    with pytest.raises(ProviderError, match="boom") as raised:
        reply_with(response).chat(REQUEST)
    assert type(raised.value) is ProviderError


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("slow"),
        httpx.ReadTimeout("silent"),
        httpx.RemoteProtocolError("hung up"),
    ],
    ids=["refused", "connect-timeout", "read-timeout", "protocol"],
)
def test_transport_failures_become_provider_unavailable(
    error: Exception,
) -> None:
    """
    Raw httpx errors never escape; they become `ProviderUnavailable`.

    :param Exception error: The transport failure, from the parametrize
        table.
    :returns: Nothing. Passes when ProviderUnavailable is raised, with the
        original error as its cause.
    :rtype: None
    """
    with pytest.raises(ProviderUnavailable) as raised:
        failing_with(error).chat(REQUEST)
    assert raised.value.__cause__ is error


def test_a_200_that_is_not_json_is_a_provider_error() -> None:
    """
    A success status with a body that is not JSON is a broken server.

    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    with pytest.raises(ProviderError):
        reply_with(httpx.Response(200, text="<html>hi</html>")).chat(REQUEST)


def test_stream_chat_asks_for_a_stream_with_usage() -> None:
    """
    The body of a streamed request sets `stream` and `stream_options`.

    :returns: Nothing. Passes when both are in the posted JSON.
    :rtype: None
    """
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return sse_response(sse_text(STREAM_EVENTS))

    list(make_provider(handler).stream_chat(REQUEST))
    assert seen[0]["stream"] is True
    assert seen[0]["stream_options"] == {"include_usage": True}


def test_stream_chat_yields_chunks_then_one_final_chunk() -> None:
    """
    The text arrives in pieces; the last chunk has usage and timings.

    :returns: Nothing. Passes when the deltas join to the text and the final
        chunk carries the extras.
    :rtype: None
    """
    provider = reply_with(sse_response(sse_text(STREAM_EVENTS)))
    chunks = list(provider.stream_chat(REQUEST))
    assert "".join(chunk.delta for chunk in chunks) == "hello"
    assert [chunk.done for chunk in chunks] == [False, False, True]
    assert chunks[-1].usage == Usage(3, 2)
    assert chunks[-1].timings == Timings(50.0, 10.0, None)


def test_stream_chat_gives_the_same_chunks_however_the_body_is_cut() -> None:
    """
    Network reads of any size, down to one byte, give the same chunks.

    :returns: Nothing. Passes when each cutting gives the same chunks.
    :rtype: None
    """
    text = sse_text(STREAM_EVENTS)
    expected = list(reply_with(sse_response(text)).stream_chat(REQUEST))
    for pieces in (2, 7, len(text.encode())):
        provider = reply_with(sse_response(text, pieces))
        assert list(provider.stream_chat(REQUEST)) == expected


def test_stream_chat_reports_an_unknown_model() -> None:
    """
    An error status on a stream is read and translated, not parsed as SSE.

    :returns: Nothing. Passes when ModelNotFound names the model.
    :rtype: None
    """
    response = httpx.Response(404, json={"error": {"code": "model_not_found"}})
    with pytest.raises(ModelNotFound) as raised:
        list(reply_with(response).stream_chat(REQUEST))
    assert raised.value.model == "m"


def test_stream_chat_reads_the_body_of_an_error_reply() -> None:
    """
    An error body that arrives as a stream is read before it is inspected.

    A real server streams its error body too; without reading it first the
    message cannot be seen.

    :returns: Nothing. Passes when the message of the streamed error body
        reaches the raised InvalidRequest.
    :rtype: None
    """
    body = json.dumps({"error": {"message": "too long"}}).encode()
    response = httpx.Response(400, stream=PiecewiseStream([body]))
    with pytest.raises(InvalidRequest, match="too long"):
        list(reply_with(response).stream_chat(REQUEST))


def test_stream_chat_reports_an_unavailable_server() -> None:
    """
    A failing connection on a stream is `ProviderUnavailable`.

    :returns: Nothing. Passes when it is raised on the first read.
    :rtype: None
    """
    with pytest.raises(ProviderUnavailable):
        list(failing_with(httpx.ConnectError("refused")).stream_chat(REQUEST))


def test_a_connection_lost_mid_stream_is_provider_unavailable() -> None:
    """
    Chunks that arrived are kept; then the dropped connection is reported.

    :returns: Nothing. Passes when the first chunk is delivered and the next
        read raises ProviderUnavailable.
    :rtype: None
    """
    first = sse_text(STREAM_EVENTS[:1], done=False).encode()
    stream = PiecewiseStream([first], error=httpx.ReadError("reset"))
    provider = reply_with(httpx.Response(200, stream=stream))
    chunks: Iterator[ChatChunk] = provider.stream_chat(REQUEST)
    assert next(chunks).delta == "hel"
    with pytest.raises(ProviderUnavailable):
        next(chunks)


def test_a_stream_without_done_is_a_provider_error() -> None:
    """
    A reply that stops before `[DONE]` is not mistaken for a finished one.

    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    text = sse_text(STREAM_EVENTS, done=False)
    with pytest.raises(ProviderError, match=r"\[DONE\]"):
        list(reply_with(sse_response(text)).stream_chat(REQUEST))


def test_an_error_event_in_the_stream_is_a_provider_error() -> None:
    """
    The server may report a failure inside a 200 stream.

    :returns: Nothing. Passes when the first chunk arrives, then the error.
    :rtype: None
    """
    events = [STREAM_EVENTS[0], {"error": {"message": "out of memory"}}]
    provider = reply_with(sse_response(sse_text(events)))
    chunks = provider.stream_chat(REQUEST)
    assert next(chunks).delta == "hel"
    with pytest.raises(ProviderError, match="out of memory"):
        next(chunks)


def test_invalid_utf8_in_a_stream_is_a_provider_error() -> None:
    """
    Garbled bytes from the server do not escape as a `UnicodeDecodeError`.

    :returns: Nothing. Passes when ProviderError is raised.
    :rtype: None
    """
    stream = PiecewiseStream([b"data: \xff\xfe\n\n"])
    provider = reply_with(httpx.Response(200, stream=stream))
    with pytest.raises(ProviderError, match="UTF-8"):
        list(provider.stream_chat(REQUEST))


def test_default_client_ignores_proxy_environment_variables() -> None:
    """
    A proxy set in the shell must not capture requests to a local server.

    :returns: Nothing. Passes when the default client does not trust the
        environment.
    :rtype: None
    """
    provider = OpenAICompatProvider(BASE_URL)
    try:
        assert provider._client.trust_env is False
    finally:
        provider.close()


def test_close_releases_the_http_client() -> None:
    """
    `close()` closes the underlying client, so no connection is left open.

    :returns: Nothing. Passes when the client reports it is closed.
    :rtype: None
    """
    client = httpx.Client(transport=httpx.MockTransport(lambda r: r))
    OpenAICompatProvider(BASE_URL, client=client).close()
    assert client.is_closed


def test_a_stream_recorded_from_llama_swap_ends_with_usage_and_timings() -> (
    None
):
    """
    A real v280 stream has a null-content first event, reasoning deltas and a
    last event with no choices that holds usage and timings.

    :returns: Nothing. Passes when only the last chunk is done, and it
        carries both usage and timings.
    :rtype: None
    """
    body = RECORDED_STREAM.read_bytes()
    provider = reply_with(httpx.Response(200, content=body))
    chunks = list(provider.stream_chat(REQUEST))
    assert [c.done for c in chunks[:-1]] == [False] * (len(chunks) - 1)
    assert chunks[-1].done
    assert chunks[-1].usage is not None
    assert chunks[-1].timings is not None


def test_the_recorded_stream_keeps_its_thinking_out_of_the_text() -> None:
    """
    The recorded Qwen3 stream only thinks (it was cut by max_tokens): the
    reasoning deltas are parsed and the reply text stays empty.

    :returns: Nothing. Passes when reasoning is non-empty and text is "".
    :rtype: None
    """
    body = RECORDED_STREAM.read_bytes()
    provider = reply_with(httpx.Response(200, content=body))
    chunks = list(provider.stream_chat(REQUEST))
    assert "".join(c.reasoning for c in chunks).startswith("Okay, the user")
    assert "".join(c.delta for c in chunks) == ""


THINK_HINT = "if the server rejects the thinking switch"
THINKING_REQUEST = ChatRequest(
    model="m",
    messages=(Message(Role.USER, "hi"),),
    options=GenerationOptions(think=False),
)


def whole_reply(provider: OpenAICompatProvider, request: ChatRequest) -> None:
    """
    Ask for the whole reply and discard it.

    :param OpenAICompatProvider provider: The provider to call.
    :param ChatRequest request: The request to send.
    :returns: Nothing.
    :rtype: None
    """
    provider.chat(request)


def streamed_reply(
    provider: OpenAICompatProvider, request: ChatRequest
) -> None:
    """
    Read the whole stream and discard it.

    :param OpenAICompatProvider provider: The provider to call.
    :param ChatRequest request: The request to send.
    :returns: Nothing.
    :rtype: None
    """
    list(provider.stream_chat(request))


@pytest.mark.parametrize(
    "call", [whole_reply, streamed_reply], ids=["chat", "stream"]
)
def test_a_refusal_of_the_thinking_switch_carries_a_hint(
    call: Callable[[OpenAICompatProvider, ChatRequest], None],
) -> None:
    """
    When the request carried the thinking switch, the refusal says what to
    change, and still shows the server's own text.

    :param Callable call: Calls `chat` or `stream_chat`, from the table.
    :returns: Nothing. Passes when InvalidRequest has the server text and
        the hint.
    :rtype: None
    """
    response = httpx.Response(
        422, json={"error": {"message": "unknown field"}}
    )
    with pytest.raises(InvalidRequest, match="unknown field") as raised:
        call(reply_with(response), THINKING_REQUEST)
    assert THINK_HINT in str(raised.value)
    assert "set think: true or drop --no-think" in str(raised.value)


def test_a_refusal_without_the_thinking_switch_has_no_hint() -> None:
    """
    A refusal of a request that did not carry the switch is not blamed on it.

    :returns: Nothing. Passes when the message has no hint.
    :rtype: None
    """
    response = httpx.Response(400, json={"error": {"message": "too long"}})
    with pytest.raises(InvalidRequest) as raised:
        reply_with(response).chat(REQUEST)
    assert THINK_HINT not in str(raised.value)


def test_other_errors_do_not_get_the_thinking_hint() -> None:
    """
    Only a refusal (InvalidRequest) gets the hint, not a server error.

    :returns: Nothing. Passes when a 500 has no hint.
    :rtype: None
    """
    response = httpx.Response(500, json={"error": {"message": "boom"}})
    with pytest.raises(ProviderError) as raised:
        reply_with(response).chat(THINKING_REQUEST)
    assert THINK_HINT not in str(raised.value)


def test_the_recorded_stream_reports_the_server_build_fingerprint() -> None:
    """
    The real stream repeats `system_fingerprint` on every event, which
    llama-server fills with `b<build>-<commit>`.

    :returns: Nothing. Passes when the final chunk carries that value.
    :rtype: None
    """
    body = RECORDED_STREAM.read_bytes()
    provider = reply_with(httpx.Response(200, content=body))
    chunks = list(provider.stream_chat(REQUEST))
    assert chunks[-1].server_fingerprint == "b13119-d26407674"
