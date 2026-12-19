"""Tests for the context-size error of llama-server.

The body is a recorded fixture: a request of 36441 tokens against a
window of 16384. No server is touched.

The file is ordered constants, functions, then tests.
"""

import json
from pathlib import Path

import httpx
import pytest

from crisol.domain.chat import ChatRequest, GenerationOptions, Message, Role
from crisol.domain.errors import InvalidRequest
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider

FIXTURE = (
    Path(__file__).resolve().parents[3]
    / "fixtures"
    / "llamaserver_context_error.json"
)
REQUEST = ChatRequest(
    model="m",
    messages=(Message(Role.USER, "hi"),),
    options=GenerationOptions(temperature=0.0),
)
CLEAR_MESSAGE = (
    "the request is larger than the model's context (36441 > 16384 "
    "tokens); use a model or preset with a larger context"
)


def provider_replying_with(body: str) -> OpenAICompatProvider:
    """
    Build a provider whose server answers HTTP 400 with `body`.

    :param str body: The reply body.
    :returns: The provider.
    :rtype: OpenAICompatProvider
    """
    response = httpx.Response(400, text=body)
    client = httpx.Client(transport=httpx.MockTransport(lambda _r: response))
    return OpenAICompatProvider(
        base_url="http://server.test/v1", client=client
    )


def test_the_fixture_is_the_recorded_llama_server_body() -> None:
    """
    The fixture parses and carries the fields the mapping reads.

    :returns: None. A pass means the type and both token counts are there.
    :rtype: None
    """
    error = json.loads(FIXTURE.read_text())["error"]
    assert error["type"] == "exceed_context_size_error"
    assert (error["n_prompt_tokens"], error["n_ctx"]) == (36441, 16384)


def test_chat_reports_the_request_larger_than_the_context() -> None:
    """
    A context overflow becomes an InvalidRequest that says what to do.

    :returns: None. A pass means the message gives both sizes and the way
        out, instead of the server's raw wording.
    :rtype: None
    """
    provider = provider_replying_with(FIXTURE.read_text())
    with pytest.raises(InvalidRequest) as raised:
        provider.chat(REQUEST)
    assert str(raised.value) == CLEAR_MESSAGE


def test_stream_chat_reports_the_request_larger_than_the_context() -> None:
    """
    The streaming path maps the same body the same way.

    :returns: None. A pass means the same message.
    :rtype: None
    """
    provider = provider_replying_with(FIXTURE.read_text())
    with pytest.raises(InvalidRequest) as raised:
        list(provider.stream_chat(REQUEST))
    assert str(raised.value) == CLEAR_MESSAGE


def test_another_400_keeps_the_server_wording() -> None:
    """
    Only the context overflow is reworded.

    :returns: None. A pass means a plain refusal still shows its text.
    :rtype: None
    """
    body = json.dumps({"error": {"message": "too long"}})
    with pytest.raises(InvalidRequest, match=r"request refused .*too long"):
        provider_replying_with(body).chat(REQUEST)


def test_a_context_error_without_counts_keeps_the_server_wording() -> None:
    """
    A body that names the type but lacks the numbers is not reworded.

    :returns: None. A pass means the server's message is kept.
    :rtype: None
    """
    error = {"type": "exceed_context_size_error", "message": "too big"}
    body = json.dumps({"error": error})
    with pytest.raises(InvalidRequest, match="too big"):
        provider_replying_with(body).chat(REQUEST)
