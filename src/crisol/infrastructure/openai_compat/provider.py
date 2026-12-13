"""LLMProvider for any server that speaks the OpenAI chat-completions API.

llama-swap, llama-server, vLLM and OpenAI itself all qualify. Nothing here is
specific to one engine except the optional `timings` object, which is read in
`_wire`. Raw httpx errors never leave this module.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Iterator

import httpx

from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult
from crisol.domain.errors import (
    InvalidRequest,
    ProviderError,
    ProviderUnavailable,
)
from crisol.infrastructure.openai_compat._errors import error_from_response
from crisol.infrastructure.openai_compat._sse import SseParser
from crisol.infrastructure.openai_compat._stream import chunks_from_data
from crisol.infrastructure.openai_compat._wire import (
    build_request_body,
    parse_chat_response,
)

READ_TIMEOUT_SECONDS = 300.0
THINKING_HINT = (
    "if the server rejects the thinking switch, set think: true or drop "
    "--no-think"
)


class OpenAICompatProvider:
    """
    An `LLMProvider` that calls `POST <base_url>/chat/completions`.

    The read timeout is long on purpose: when a model is not loaded yet,
    llama-swap starts it before it answers, which can take minutes.
    """

    def __init__(
        self,
        base_url: str,
        client: httpx.Client | None = None,
        read_timeout_seconds: float = READ_TIMEOUT_SECONDS,
    ) -> None:
        """
        Build the provider.

        :param str base_url: The API root, for example
            "http://127.0.0.1:8080/v1". A trailing slash is fine.
        :param httpx.Client | None client: The HTTP client to use. None
            builds one with a short connect timeout and a long read timeout.
            Tests pass a client with a mock transport.
        :param float read_timeout_seconds: Seconds to wait for the server
            between reads, used only when `client` is None. The default client
            ignores proxy environment variables, because the server is local.
        :returns: Nothing.
        :rtype: None
        """
        connect_timeout_seconds = 5.0
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(
                read_timeout_seconds, connect=connect_timeout_seconds
            ),
            trust_env=False,
        )

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Generate the whole reply and return it.

        :param ChatRequest request: The conversation and options.
        :returns: The complete reply.
        :rtype: ChatResult
        :raises ModelNotFound: If the server does not know the model.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises InvalidRequest: If the server rejects the request.
        :raises ProviderError: For any other failure, including a reply that
            is not valid.
        """
        body = build_request_body(request, stream=False)
        try:
            response = self._client.post(self._url, json=body)
        except httpx.HTTPError as error:
            raise translate_http_error(error) from error
        if response.is_error:
            raise error_for_request(response, request)
        return parse_chat_response(decode_json(response), request.model)

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Generate the reply piece by piece.

        Errors are raised when the stream is read, not when this method is
        called.

        :param ChatRequest request: The conversation and options.
        :returns: Chunks in order; the last has `done=True` and may carry
            usage and timings.
        :rtype: Iterator[ChatChunk]
        :raises ModelNotFound: If the server does not know the model.
        :raises ProviderUnavailable: If the server cannot be reached, or the
            connection drops mid-stream.
        :raises InvalidRequest: If the server rejects the request.
        :raises ProviderError: For any other failure, including an error
            event inside the stream or a stream that ends without `[DONE]`.
        """
        body = build_request_body(request, stream=True)
        try:
            with self._client.stream("POST", self._url, json=body) as response:
                if response.is_error:
                    response.read()
                    raise error_for_request(response, request)
                yield from chunks_from_data(read_sse_payloads(response))
        except httpx.HTTPError as error:
            raise translate_http_error(error) from error

    def close(self) -> None:
        """
        Close the HTTP client and its connections.

        :returns: Nothing.
        :rtype: None
        """
        self._client.close()


def error_for_request(
    response: httpx.Response, request: ChatRequest
) -> ProviderError:
    """
    Choose the domain error for an error reply, hinting at the thinking
    switch when the request carried it and the server refused.

    :param httpx.Response response: A reply whose status is an error and
        whose body has been read.
    :param ChatRequest request: The request that was sent.
    :returns: The error of `error_from_response`; an `InvalidRequest` gets
        the hint added when `request.options.think` is set.
    :rtype: ProviderError
    """
    error = error_from_response(response, request.model)
    if isinstance(error, InvalidRequest) and request.options.think is not None:
        return InvalidRequest(f"{error} ({THINKING_HINT})")
    return error


def read_sse_payloads(response: httpx.Response) -> Iterator[str]:
    """
    Read a streamed reply and yield the payload of each SSE event.

    :param httpx.Response response: An open streamed reply.
    :returns: The `data` of each event, as it completes.
    :rtype: Iterator[str]
    :raises ProviderError: If the bytes are not valid UTF-8.
    """
    parser = SseParser()
    try:
        for raw in response.iter_bytes():
            yield from parser.feed(raw)
    except UnicodeDecodeError as error:
        raise ProviderError("stream is not valid UTF-8") from error


def decode_json(response: httpx.Response) -> dict[str, object]:
    """
    Decode a successful reply as a JSON object.

    :param httpx.Response response: A reply with a success status.
    :returns: The decoded object.
    :rtype: dict[str, object]
    :raises ProviderError: If the body is not a JSON object.
    """
    try:
        decoded = response.json()
    except ValueError as error:
        raise ProviderError("server reply is not valid JSON") from error
    if not isinstance(decoded, dict):
        raise ProviderError("server reply is not a JSON object")
    return decoded


def translate_http_error(error: httpx.HTTPError) -> ProviderError:
    """
    Turn an httpx failure into a domain error.

    :param httpx.HTTPError error: What httpx raised.
    :returns: `ProviderUnavailable` for connection, timeout and network
        failures, a plain `ProviderError` for anything else.
    :rtype: ProviderError
    """
    if isinstance(error, httpx.TransportError):
        return ProviderUnavailable(f"cannot reach the server: {error}")
    return ProviderError(f"HTTP error: {error}")
