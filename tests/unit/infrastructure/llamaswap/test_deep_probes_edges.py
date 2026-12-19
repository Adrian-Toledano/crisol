"""Edge tests for the deep editor probes.

They pin the branches `test_deep_probes.py` leaves open: the /infill
status rule, the SSE framing, the reply shapes, the request bodies and the
client set-up. respx plays llama-swap. Only status codes, JSON shape and
framing are judged, never generated text. No network is used.

The file is ordered constants, classes, functions, then tests.
"""

import json
from typing import Any

import httpx
import pytest
import respx

from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.infrastructure.llamaswap.deep_probes import (
    CONNECT_TIMEOUT_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    run_deep_probes,
)
from tests.unit.infrastructure.llamaswap.test_deep_probes import (
    CHAT,
    COMPLETIONS,
    INFILL,
    SSE_HEADERS,
    mock_all_pass,
    run,
)

ERROR_BODY = {"error": {"message": "nope"}}
UNSUPPORTED_STATUSES = [400, 405, 501]
OTHER_ERROR_STATUSES = [404, 500, 503]
NOT_AN_ERROR_BODIES = [
    httpx.Response(400, text="<html>bad</html>"),
    httpx.Response(405, json={"x": 1}),
    httpx.Response(501, json=[]),
]
CHUNK = 'data: {"choices":[{"delta":{"content":"x"}}]}'
BAD_STREAMS = {
    "chunk after done": f"{CHUNK}\n\n{CHUNK}\n\ndata: [DONE]\n\n{CHUNK}\n\n",
    "only done": "data: [DONE]\n\n",
}
GOOD_STREAMS = {
    "crlf": f"{CHUNK}\r\n\r\n{CHUNK}\r\n\r\ndata: [DONE]\r\n\r\n",
    "trailing space": f"{CHUNK} \n\n{CHUNK} \n\ndata: [DONE] \n\n",
    "no space after colon": "data:{}\n\ndata:{}\n\ndata:[DONE]\n\n",
}
BAD_TOOL_REPLIES = {
    "tool_calls is a string": {"choices": [{"message": {"tool_calls": "x"}}]},
    "tool_calls is an object": {
        "choices": [{"message": {"tool_calls": {"id": "1"}}}]
    },
    "message is a string": {"choices": [{"message": "x"}]},
    "choices is an object": {"choices": {"message": {"tool_calls": [1]}}},
    "first choice is a string": {"choices": ["x"]},
}
BASE = "http://stub.test:8080/v1"
CHAT_PROBES = ["chat-stream", "tool-call", "preset"]


def mock_chat(status: int) -> None:
    """
    Answer every chat request with one status.

    :param int status: The status code.
    :returns: Nothing.
    :rtype: None
    """
    respx.mock.post(CHAT).mock(return_value=httpx.Response(status))


def sent_to(path: str) -> list[dict[str, Any]]:
    """
    Decode the JSON bodies sent to a path.

    :param str path: The URL path, such as "/infill".
    :returns: One body per request, in order.
    :rtype: list[dict[str, Any]]
    """
    return [
        json.loads(call.request.content)
        for call in respx.calls
        if call.request.url.path == path
    ]


def assert_failed(result: ProbeResult) -> None:
    """
    Check that a probe failed.

    :param ProbeResult result: The result.
    :returns: Nothing.
    :rtype: None
    """
    assert result.outcome is ProbeOutcome.FAIL


@respx.mock
@pytest.mark.parametrize("status", UNSUPPORTED_STATUSES)
def test_infill_not_supported_statuses_with_an_error_body(
    status: int,
) -> None:
    """
    Answer /infill with 400, 405 or 501 and an error body.

    :param int status: The status code.
    :returns: None. A pass means UNSUPPORTED and the code in the detail.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(INFILL).mock(
        return_value=httpx.Response(status, json=ERROR_BODY)
    )
    result = run()["infill"]
    assert result.outcome is ProbeOutcome.UNSUPPORTED
    assert result.detail == f"status {status}"


@respx.mock
@pytest.mark.parametrize("status", OTHER_ERROR_STATUSES)
def test_infill_other_statuses_with_an_error_body_fail(status: int) -> None:
    """
    Answer /infill with 404, 500 or 503 and an error body.

    :param int status: The status code.
    :returns: None. A pass means FAIL: only the three codes are tolerated.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(INFILL).mock(
        return_value=httpx.Response(status, json=ERROR_BODY)
    )
    assert_failed(run()["infill"])


@respx.mock
@pytest.mark.parametrize("reply", NOT_AN_ERROR_BODIES)
def test_infill_not_supported_status_without_error_body_fails(
    reply: httpx.Response,
) -> None:
    """
    Answer /infill with 400, 405 or 501 and a body that is no error object.

    :param httpx.Response reply: The reply.
    :returns: None. A pass means FAIL: HTML, a foreign object and a list
        do not count as a clear "not supported".
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(INFILL).mock(return_value=reply)
    assert_failed(run()["infill"])


@respx.mock
@pytest.mark.parametrize("name", BAD_STREAMS)
def test_stream_framing_that_is_wrong_fails(name: str) -> None:
    """
    Answer the stream with a broken framing.

    :param str name: Which broken stream.
    :returns: None. A pass means the stream probe fails: a chunk after
        [DONE], or [DONE] with no chunk before it.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(CHAT).mock(
        return_value=httpx.Response(
            200, text=BAD_STREAMS[name], headers=SSE_HEADERS
        )
    )
    assert_failed(run()["chat-stream"])


@respx.mock
@pytest.mark.parametrize("name", GOOD_STREAMS)
def test_stream_framing_variants_that_are_valid_pass(name: str) -> None:
    """
    Answer the stream with CRLF, trailing spaces or no space after "data:".

    :param str name: Which variant.
    :returns: None. A pass means the stream probe passes and counts the
        two chunks.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(CHAT).mock(
        return_value=httpx.Response(
            200, text=GOOD_STREAMS[name], headers=SSE_HEADERS
        )
    )
    result = run()["chat-stream"]
    assert result.outcome is ProbeOutcome.PASS
    assert result.detail == "2 chunks then [DONE]"


@respx.mock
def test_stream_detail_counts_the_chunks() -> None:
    """
    Answer the stream with two chunks and [DONE].

    :returns: None. A pass means the detail says "2 chunks then [DONE]".
    :rtype: None
    """
    mock_all_pass(respx.mock)
    text = f"{CHUNK}\n\n{CHUNK}\n\ndata: [DONE]\n\n"
    respx.mock.post(CHAT).mock(
        return_value=httpx.Response(200, text=text, headers=SSE_HEADERS)
    )
    assert run()["chat-stream"].detail == "2 chunks then [DONE]"


@respx.mock
def test_stream_with_a_non_200_status_names_the_code() -> None:
    """
    Answer the stream request with 500.

    :returns: None. A pass means FAIL with the detail "status 500".
    :rtype: None
    """
    mock_all_pass(respx.mock)
    mock_chat(500)
    result = run()["chat-stream"]
    assert_failed(result)
    assert result.detail == "status 500"


@respx.mock
@pytest.mark.parametrize("name", BAD_TOOL_REPLIES)
def test_tool_probe_rejects_a_wrong_reply_shape(name: str) -> None:
    """
    Answer the tool request with a 200 of the wrong shape.

    :param str name: Which wrong shape.
    :returns: None. A pass means the tool probe fails.
    :rtype: None
    """
    mock_all_pass(respx.mock)

    def chat(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content).get("stream"):
            return httpx.Response(
                200, text=f"{CHUNK}\n\ndata: [DONE]\n\n", headers=SSE_HEADERS
            )
        return httpx.Response(200, json=BAD_TOOL_REPLIES[name])

    respx.mock.post(CHAT).mock(side_effect=chat)
    assert_failed(run()["tool-call"])


@respx.mock
@pytest.mark.parametrize(
    "reply",
    [{"choices": {"text": "x"}}, {"choices": ["x"]}, {"choices": []}],
)
def test_completions_rejects_a_wrong_reply_shape(reply: object) -> None:
    """
    Answer /v1/completions with a 200 of the wrong shape.

    :param object reply: The JSON body.
    :returns: None. A pass means the completions probe fails.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(COMPLETIONS).mock(
        return_value=httpx.Response(200, json=reply)
    )
    assert_failed(run()["completions"])


@respx.mock
def test_preset_probe_with_a_non_json_body_fails() -> None:
    """
    Answer the preset request with a 200 that is not JSON.

    :returns: None. A pass means the preset probe fails and says so.
    :rtype: None
    """
    mock_all_pass(respx.mock)

    def chat(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body["model"] == "m:long":
            return httpx.Response(200, text="<html>not json</html>")
        if body.get("stream"):
            return httpx.Response(
                200, text=f"{CHUNK}\n\ndata: [DONE]\n\n", headers=SSE_HEADERS
            )
        return httpx.Response(
            200, json={"choices": [{"message": {"tool_calls": [1]}}]}
        )

    respx.mock.post(CHAT).mock(side_effect=chat)
    result = run()["preset"]
    assert_failed(result)
    assert "JSON" in result.detail


@respx.mock
@pytest.mark.parametrize("status", [401, 404])
def test_chat_probes_fail_on_auth_and_not_found(status: int) -> None:
    """
    Answer every chat request with 401 or 404.

    :param int status: The status code.
    :returns: None. A pass means the three chat-based probes fail.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    mock_chat(status)
    results = run()
    for name in CHAT_PROBES:
        assert_failed(results[name])


@respx.mock
@pytest.mark.parametrize("status", [401, 404])
def test_completions_fails_on_auth_and_not_found(status: int) -> None:
    """
    Answer /v1/completions with 401 or 404.

    :param int status: The status code.
    :returns: None. A pass means the completions probe fails.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(COMPLETIONS).mock(return_value=httpx.Response(status))
    assert_failed(run()["completions"])


@respx.mock
def test_completions_request_body() -> None:
    """
    Inspect what is sent to /v1/completions.

    :returns: None. A pass means a prompt and `max_tokens` 1 are sent.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run()
    (sent,) = sent_to("/v1/completions")
    assert sent["model"] == "m"
    assert isinstance(sent["prompt"], str)
    assert sent["prompt"]
    assert sent["max_tokens"] == 1


@respx.mock
def test_infill_request_body() -> None:
    """
    Inspect what is sent to /infill.

    :returns: None. A pass means a prefix, a suffix and `n_predict` 1.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run()
    (sent,) = sent_to("/infill")
    assert sent["model"] == "m"
    assert sent["input_prefix"]
    assert sent["input_suffix"]
    assert sent["n_predict"] == 1


@respx.mock
def test_requests_use_a_two_second_connect_and_the_given_read_timeout() -> (
    None
):
    """
    Inspect the timeout of every request.

    :returns: None. A pass means connect is 2 s and read is the argument.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run_deep_probes(BASE, "m", "m:long", timeout_seconds=7.5)
    timeouts = [call.request.extensions["timeout"] for call in respx.calls]
    assert len(timeouts) == 5
    assert {t["connect"] for t in timeouts} == {2.0}
    assert {t["read"] for t in timeouts} == {7.5}
    assert CONNECT_TIMEOUT_SECONDS == 2.0


@respx.mock
def test_the_default_read_timeout_is_300_seconds() -> None:
    """
    Run the probes without a timeout argument.

    :returns: None. A pass means every request reads for 300 s.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run_deep_probes(BASE, "m", "m:long")
    reads = {c.request.extensions["timeout"]["read"] for c in respx.calls}
    assert reads == {300.0}
    assert DEFAULT_TIMEOUT_SECONDS == 300.0


@respx.mock
def test_the_own_client_ignores_proxy_variables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Record how the probes build their own HTTP client.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `trust_env` is False.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    seen: list[dict[str, Any]] = []
    real = httpx.Client

    class Spy(real):  # type: ignore[valid-type, misc]
        def __init__(self, **kwargs: Any) -> None:
            seen.append(kwargs)
            super().__init__(**kwargs)

    monkeypatch.setattr(httpx, "Client", Spy)
    run()
    assert seen == [{"trust_env": False}]


@respx.mock
def test_a_non_transport_http_error_fails_with_http_error() -> None:
    """
    Make every request raise a decoding error.

    :returns: None. A pass means every probe fails and says "HTTP error".
    :rtype: None
    """
    respx.mock.post(url__regex=".*").mock(
        side_effect=httpx.DecodingError("bad gzip")
    )
    results = run().values()
    assert {r.outcome for r in results} == {ProbeOutcome.FAIL}
    assert all(r.detail.startswith("HTTP error") for r in results)


@respx.mock
def test_a_timeout_detail_names_the_read_timeout() -> None:
    """
    Make every request time out.

    :returns: None. A pass means the detail is "timed out after 1 s".
    :rtype: None
    """
    respx.mock.post(url__regex=".*").mock(side_effect=httpx.ReadTimeout("x"))
    assert {r.detail for r in run().values()} == {"timed out after 1 s"}
