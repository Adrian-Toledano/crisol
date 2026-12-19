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
from crisol.domain.errors import InvalidRequest, ProviderError
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider

GENERIC_REFUSAL = r"request refused \(400\)"
OVERFLOW_TYPE = "exceed_context_size_error"
BAD_COUNT_ERRORS = (
    {"n_prompt_tokens": 50000},
    {"n_ctx": 16384},
    {"n_prompt_tokens": 50000.5, "n_ctx": 16384},
    {"n_prompt_tokens": 50000, "n_ctx": 16384.5},
    {"n_prompt_tokens": "50000", "n_ctx": 16384},
    {"n_prompt_tokens": 50000, "n_ctx": "16384"},
    {"n_prompt_tokens": True, "n_ctx": 16384},
    {"n_prompt_tokens": 50000, "n_ctx": True},
)
NOT_OBJECT_BODIES = ("[1, 2]", '"text"', "null", "7")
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


def provider_replying_with(
    body: str, status: int = 400
) -> OpenAICompatProvider:
    """
    Build a provider whose server answers with `status` and `body`.

    :param str body: The reply body.
    :param int status: The HTTP status; 400 by default.
    :returns: The provider.
    :rtype: OpenAICompatProvider
    """
    response = httpx.Response(status, text=body)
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


def test_a_400_of_another_type_with_counts_is_not_reworded() -> None:
    """
    The error type decides, not the presence of the counts.

    :returns: None. A pass means the generic 400 wording is kept.
    :rtype: None
    """
    error = {
        "type": "invalid_request_error",
        "message": "bad",
        "n_prompt_tokens": 50000,
        "n_ctx": 16384,
    }
    body = json.dumps({"error": error})
    with pytest.raises(InvalidRequest, match=GENERIC_REFUSAL):
        provider_replying_with(body).chat(REQUEST)


@pytest.mark.parametrize("counts", BAD_COUNT_ERRORS)
def test_counts_that_are_not_whole_numbers_fall_back(
    counts: dict[str, object],
) -> None:
    """
    A missing, fractional, text or boolean count is not trusted.

    :param dict[str, object] counts: The count fields of the error.
    :returns: None. A pass means the generic 400 wording is used.
    :rtype: None
    """
    error = {"type": OVERFLOW_TYPE, "message": "too big", **counts}
    body = json.dumps({"error": error})
    with pytest.raises(InvalidRequest, match=GENERIC_REFUSAL):
        provider_replying_with(body).chat(REQUEST)


@pytest.mark.parametrize("body", NOT_OBJECT_BODIES)
def test_a_body_that_is_not_an_object_gives_the_generic_error(
    body: str,
) -> None:
    """
    JSON that is a list, a string, null or a number does not crash.

    :param str body: The reply body.
    :returns: None. A pass means InvalidRequest with the generic wording.
    :rtype: None
    """
    with pytest.raises(InvalidRequest, match=GENERIC_REFUSAL):
        provider_replying_with(body).chat(REQUEST)


def test_only_a_400_is_read_as_a_context_overflow() -> None:
    """
    The same body on another status is not reworded.

    :returns: None. A pass means a 500 stays a server error.
    :rtype: None
    """
    provider = provider_replying_with(FIXTURE.read_text(), status=500)
    with pytest.raises(ProviderError, match=r"server error \(500\)") as raised:
        provider.chat(REQUEST)
    assert not isinstance(raised.value, InvalidRequest)
