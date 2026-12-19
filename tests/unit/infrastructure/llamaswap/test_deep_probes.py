"""Tests for the deep editor probes.

respx plays llama-swap. Only status codes, JSON shape and SSE framing are
judged, never generated text. No network is used.

The file is ordered constants, functions, then tests.
"""

import json

import httpx
import pytest
import respx

from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.infrastructure.llamaswap.deep_probes import (
    PROBE_NAMES,
    chat_request_body,
    run_deep_probes,
)

ROOT = "http://stub.test:8080"
CHAT = f"{ROOT}/v1/chat/completions"
COMPLETIONS = f"{ROOT}/v1/completions"
INFILL = f"{ROOT}/infill"
SSE_OK = 'data: {"choices":[{"delta":{"content":"x"}}]}\n\ndata: [DONE]\n\n'
TOOL_REPLY = {
    "choices": [
        {
            "message": {
                "tool_calls": [
                    {"id": "1", "function": {"name": "t", "arguments": "{}"}}
                ]
            }
        }
    ]
}
PLAIN_REPLY = {"choices": [{"message": {"content": "hi"}}]}
SSE_HEADERS = {"content-type": "text/event-stream"}


def mock_all_pass(router: respx.MockRouter) -> None:
    """
    Answer every probe correctly.

    :param respx.MockRouter router: The router.
    :returns: Nothing.
    :rtype: None
    """

    def chat(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if body.get("stream"):
            return httpx.Response(200, text=SSE_OK, headers=SSE_HEADERS)
        return httpx.Response(200, json=TOOL_REPLY)

    router.post(CHAT).mock(side_effect=chat)
    router.post(COMPLETIONS).mock(
        return_value=httpx.Response(200, json={"choices": [{"text": "x"}]})
    )
    router.post(INFILL).mock(
        return_value=httpx.Response(200, json={"content": "x"})
    )


def run(base_url: str = f"{ROOT}/v1") -> dict[str, ProbeResult]:
    """
    Run all probes and index the results by name.

    :param str base_url: The configured base URL.
    :returns: The results by probe name.
    :rtype: dict[str, ProbeResult]
    """
    results = run_deep_probes(base_url, "m", "m:long", timeout_seconds=1.0)
    return {result.name: result for result in results}


@respx.mock
def test_every_probe_passes_against_a_correct_server() -> None:
    """
    Answer all five probes correctly.

    :returns: None. A pass means five passing results in the fixed order.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    results = run()
    assert list(results) == list(PROBE_NAMES)
    assert {r.outcome for r in results.values()} == {ProbeOutcome.PASS}


@respx.mock
def test_the_infill_url_is_at_the_server_root_for_any_base_url() -> None:
    """
    Pass a base URL with a trailing slash after /v1.

    :returns: None. A pass means /infill and /v1/chat/completions are hit.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run(f"{ROOT}/v1/")
    assert respx.mock.routes[2].call_count == 1


@respx.mock
def test_stream_probe_sends_stream_true_and_max_tokens_one() -> None:
    """
    Inspect the first request.

    :returns: None. A pass means stream is true and max_tokens is 1.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run()
    sent = json.loads(respx.mock.routes[0].calls[0].request.content)
    assert (sent["stream"], sent["max_tokens"]) == (True, 1)


@respx.mock
def test_tool_probe_forces_one_dummy_tool() -> None:
    """
    Inspect the second chat request.

    :returns: None. A pass means one tool is sent and tool_choice names it.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run()
    sent = json.loads(respx.mock.routes[0].calls[1].request.content)
    name = sent["tools"][0]["function"]["name"]
    assert len(sent["tools"]) == 1
    assert sent["tool_choice"]["function"]["name"] == name


@respx.mock
def test_preset_probe_sends_the_preset_id_as_model() -> None:
    """
    Inspect the last chat request.

    :returns: None. A pass means the model field is the preset id.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    run()
    sent = json.loads(respx.mock.routes[0].calls[2].request.content)
    assert sent["model"] == "m:long"


@respx.mock
def test_wrong_status_fails_with_the_code() -> None:
    """
    Answer /v1/completions with 500.

    :returns: None. A pass means that probe fails and names the code.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(COMPLETIONS).mock(return_value=httpx.Response(500))
    result = run()["completions"]
    assert result.outcome is ProbeOutcome.FAIL
    assert "500" in result.detail


@respx.mock
def test_malformed_json_fails() -> None:
    """
    Answer /v1/completions with a body that is not JSON.

    :returns: None. A pass means that probe fails.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(COMPLETIONS).mock(
        return_value=httpx.Response(200, text="not json")
    )
    assert run()["completions"].outcome is ProbeOutcome.FAIL


@respx.mock
def test_completions_without_text_key_fails() -> None:
    """
    Answer /v1/completions with a choice that has no text.

    :returns: None. A pass means that probe fails and names the key.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(COMPLETIONS).mock(
        return_value=httpx.Response(200, json={"choices": [{}]})
    )
    result = run()["completions"]
    assert result.outcome is ProbeOutcome.FAIL
    assert "text" in result.detail


@respx.mock
def test_stream_without_done_fails() -> None:
    """
    Answer the stream with data lines but no [DONE].

    :returns: None. A pass means the stream probe fails and names [DONE].
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(CHAT).mock(
        return_value=httpx.Response(
            200, text='data: {"choices":[]}\n\n', headers=SSE_HEADERS
        )
    )
    result = run()["chat-stream"]
    assert result.outcome is ProbeOutcome.FAIL
    assert "[DONE]" in result.detail


@respx.mock
def test_stream_without_data_lines_fails() -> None:
    """
    Answer the stream with a plain JSON body.

    :returns: None. A pass means the stream probe fails.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(CHAT).mock(
        return_value=httpx.Response(200, json=PLAIN_REPLY)
    )
    assert run()["chat-stream"].outcome is ProbeOutcome.FAIL


@respx.mock
def test_tool_call_absent_fails() -> None:
    """
    Answer the forced tool request with a plain message.

    :returns: None. A pass means the tool probe fails and names tool_calls.
    :rtype: None
    """
    mock_all_pass(respx.mock)

    def chat(request: httpx.Request) -> httpx.Response:
        if json.loads(request.content).get("stream"):
            return httpx.Response(200, text=SSE_OK, headers=SSE_HEADERS)
        return httpx.Response(200, json=PLAIN_REPLY)

    respx.mock.post(CHAT).mock(side_effect=chat)
    result = run()["tool-call"]
    assert result.outcome is ProbeOutcome.FAIL
    assert "tool_calls" in result.detail


@respx.mock
def test_infill_not_supported_is_unsupported_not_fail() -> None:
    """
    Answer /infill the way llama-server does for a model without FIM.

    :returns: None. A pass means the infill outcome is UNSUPPORTED.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    error = {"error": {"code": 501, "message": "not supported"}}
    respx.mock.post(INFILL).mock(return_value=httpx.Response(501, json=error))
    assert run()["infill"].outcome is ProbeOutcome.UNSUPPORTED


@respx.mock
def test_infill_server_error_without_error_body_fails() -> None:
    """
    Answer /infill with a bare 500.

    :returns: None. A pass means the infill outcome is FAIL.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(INFILL).mock(return_value=httpx.Response(500))
    assert run()["infill"].outcome is ProbeOutcome.FAIL


@respx.mock
def test_infill_unauthorized_fails() -> None:
    """
    Answer /infill with 401 and an error body.

    :returns: None. A pass means a key problem is not called unsupported.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(INFILL).mock(
        return_value=httpx.Response(401, json={"error": {"message": "k"}})
    )
    assert run()["infill"].outcome is ProbeOutcome.FAIL


@respx.mock
def test_infill_without_content_key_fails() -> None:
    """
    Answer /infill 200 with a body lacking content.

    :returns: None. A pass means the infill outcome is FAIL.
    :rtype: None
    """
    mock_all_pass(respx.mock)
    respx.mock.post(INFILL).mock(
        return_value=httpx.Response(200, json={"other": 1})
    )
    assert run()["infill"].outcome is ProbeOutcome.FAIL


@respx.mock
def test_timeout_fails_with_a_clear_detail() -> None:
    """
    Make every request time out.

    :returns: None. A pass means all probes fail and say "timed out".
    :rtype: None
    """
    respx.mock.post(url__regex=".*").mock(
        side_effect=httpx.ReadTimeout("slow")
    )
    results = run().values()
    assert {r.outcome for r in results} == {ProbeOutcome.FAIL}
    assert all("timed out" in r.detail for r in results)


@respx.mock
def test_connection_refused_fails_with_a_clear_detail() -> None:
    """
    Make every connection fail.

    :returns: None. A pass means all probes fail and say "cannot reach".
    :rtype: None
    """
    respx.mock.post(url__regex=".*").mock(
        side_effect=httpx.ConnectError("refused")
    )
    results = run().values()
    assert {r.outcome for r in results} == {ProbeOutcome.FAIL}
    assert all("cannot reach" in r.detail for r in results)


@pytest.mark.parametrize("stream", [True, False])
def test_chat_request_body_shape(stream: bool) -> None:
    """
    Build a body with the helper.

    :param bool stream: The stream flag.
    :returns: None. A pass means model, one message and the flag are set.
    :rtype: None
    """
    body = chat_request_body("m", stream=stream)
    assert (body["model"], body["stream"]) == ("m", stream)
    assert len(body["messages"]) == 1
