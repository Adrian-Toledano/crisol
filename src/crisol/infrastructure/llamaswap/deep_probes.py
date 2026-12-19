"""Deep probes of what an editor sends to the engine.

Each probe sends one small request to `<base_url>` (or the server root
for `/infill`) and judges only the status code, the JSON shape and the SSE
framing, never the generated text. They load a model, so the doctor runs
them only on request. Raw httpx errors never leave this module: a probe
that cannot finish returns a failing `ProbeResult`.

The file is ordered constants, functions.
"""

from collections.abc import Callable
from typing import Any

import httpx

from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.infrastructure.llamaswap.runtime import (
    API_SUFFIX,
    server_root,
)

CHAT_STREAM = "chat-stream"
TOOL_CALL = "tool-call"
COMPLETIONS = "completions"
INFILL = "infill"
PRESET = "preset"
PROBE_NAMES = (CHAT_STREAM, TOOL_CALL, COMPLETIONS, INFILL, PRESET)
DEFAULT_TIMEOUT_SECONDS = 300.0
CONNECT_TIMEOUT_SECONDS = 2.0
DONE_LINE = "data: [DONE]"
DATA_PREFIX = "data:"
DUMMY_TOOL_NAME = "crisol_probe"
OK = 200
NOT_SUPPORTED_STATUSES = (400, 405, 501)

type Probe = Callable[[httpx.Client, str], ProbeResult]


def run_deep_probes(
    base_url: str,
    model_id: str,
    preset_id: str,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    client: httpx.Client | None = None,
) -> tuple[ProbeResult, ...]:
    """
    Run the five probes in order.

    :param str base_url: Where llama-swap listens, with or without "/v1".
    :param str model_id: The model the first four probes load.
    :param str preset_id: The preset id (`<id>:<preset>`) of the last one.
    :param float timeout_seconds: The read timeout of each request. It
        covers a model load, so keep it generous.
    :param httpx.Client | None client: The HTTP client. None builds one
        that ignores proxy environment variables and is closed after.
    :returns: One result per name in `PROBE_NAMES`, in that order.
    :rtype: tuple[ProbeResult, ...]
    """
    if client is not None:
        return probe_all(
            client, base_url, model_id, preset_id, timeout_seconds
        )
    with httpx.Client(trust_env=False) as own_client:
        return probe_all(
            own_client, base_url, model_id, preset_id, timeout_seconds
        )


def probe_all(
    client: httpx.Client,
    base_url: str,
    model_id: str,
    preset_id: str,
    timeout_seconds: float,
) -> tuple[ProbeResult, ...]:
    """
    Run each probe, turning transport failures into failing results.

    :param httpx.Client client: The HTTP client.
    :param str base_url: The configured base URL.
    :param str model_id: The model for the first four probes.
    :param str preset_id: The preset id for the last probe.
    :param float timeout_seconds: The read timeout.
    :returns: The results.
    :rtype: tuple[ProbeResult, ...]
    """
    root = server_root(base_url)
    timeout = httpx.Timeout(timeout_seconds, connect=CONNECT_TIMEOUT_SECONDS)
    steps = (
        (CHAT_STREAM, probe_chat_stream, model_id),
        (TOOL_CALL, probe_tool_call, model_id),
        (COMPLETIONS, probe_completions, model_id),
        (INFILL, probe_infill, model_id),
        (PRESET, probe_preset, preset_id),
    )
    results = []
    for name, probe, model in steps:
        results.append(guarded(name, probe, client, root, model, timeout))
    return tuple(results)


def guarded(
    name: str,
    probe: Callable[[httpx.Client, str, str, httpx.Timeout], ProbeResult],
    client: httpx.Client,
    root: str,
    model: str,
    timeout: httpx.Timeout,
) -> ProbeResult:
    """
    Run one probe and catch transport errors.

    :param str name: The probe name.
    :param Callable probe: The probe function.
    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model: The model id to send.
    :param httpx.Timeout timeout: The request timeout.
    :returns: The probe's result, or a failing one.
    :rtype: ProbeResult
    """
    try:
        return probe(client, root, model, timeout)
    except httpx.TimeoutException:
        return fail(name, f"timed out after {timeout.read:g} s")
    except httpx.TransportError as error:
        return fail(name, f"cannot reach llama-swap: {error}")
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        return fail(name, f"HTTP error: {error}")


def chat_request_body(model: str, stream: bool) -> dict[str, Any]:
    """
    Build the smallest chat request.

    :param str model: The model id.
    :param bool stream: Whether to ask for a stream.
    :returns: The JSON body, with `max_tokens` 1.
    :rtype: dict[str, Any]
    """
    return {
        "model": model,
        "messages": [{"role": "user", "content": "Hi"}],
        "max_tokens": 1,
        "stream": stream,
    }


def probe_chat_stream(
    client: httpx.Client, root: str, model: str, timeout: httpx.Timeout
) -> ProbeResult:
    """
    Check that a streamed chat answers with SSE data and `[DONE]`.

    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model: The model id.
    :param httpx.Timeout timeout: The request timeout.
    :returns: The result.
    :rtype: ProbeResult
    """
    url = f"{root}{API_SUFFIX}/chat/completions"
    body = chat_request_body(model, stream=True)
    with client.stream("POST", url, json=body, timeout=timeout) as response:
        if response.status_code != OK:
            return fail(CHAT_STREAM, f"status {response.status_code}")
        lines = [line.strip() for line in response.iter_lines()]
    data_lines = [line for line in lines if line.startswith(DATA_PREFIX)]
    if not data_lines:
        return fail(CHAT_STREAM, "no 'data:' lines in the stream")
    if data_lines[-1] != DONE_LINE or len(data_lines) < 2:
        return fail(CHAT_STREAM, "stream does not end with data: [DONE]")
    return ok(CHAT_STREAM, f"{len(data_lines) - 1} chunks then [DONE]")


def probe_tool_call(
    client: httpx.Client, root: str, model: str, timeout: httpx.Timeout
) -> ProbeResult:
    """
    Check that a forced tool call returns `tool_calls`.

    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model: The model id.
    :param httpx.Timeout timeout: The request timeout.
    :returns: The result.
    :rtype: ProbeResult
    """
    body = chat_request_body(model, stream=False)
    body["max_tokens"] = 64
    body["tools"] = [dummy_tool()]
    body["tool_choice"] = {
        "type": "function",
        "function": {"name": DUMMY_TOOL_NAME},
    }
    url = f"{root}{API_SUFFIX}/chat/completions"
    decoded, problem = post_json(client, url, body, timeout)
    if problem:
        return fail(TOOL_CALL, problem)
    message = first_choice(decoded).get("message")
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    if not calls or not isinstance(calls, list):
        return fail(TOOL_CALL, "choices[0].message.tool_calls is missing")
    return ok(TOOL_CALL, "tool_calls present")


def dummy_tool() -> dict[str, Any]:
    """
    Build the one tool the probe offers.

    :returns: A tool definition with no parameters.
    :rtype: dict[str, Any]
    """
    return {
        "type": "function",
        "function": {
            "name": DUMMY_TOOL_NAME,
            "description": "A probe tool with no effect.",
            "parameters": {"type": "object", "properties": {}},
        },
    }


def probe_completions(
    client: httpx.Client, root: str, model: str, timeout: httpx.Timeout
) -> ProbeResult:
    """
    Check `/v1/completions`, which Continue's `openai` provider calls.

    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model: The model id.
    :param httpx.Timeout timeout: The request timeout.
    :returns: The result.
    :rtype: ProbeResult
    """
    body = {"model": model, "prompt": "def f(", "max_tokens": 1}
    url = f"{root}{API_SUFFIX}/completions"
    decoded, problem = post_json(client, url, body, timeout)
    if problem:
        return fail(COMPLETIONS, problem)
    if "text" not in first_choice(decoded):
        return fail(COMPLETIONS, "choices[0].text is missing")
    return ok(COMPLETIONS, "choices[0].text present")


def probe_infill(
    client: httpx.Client, root: str, model: str, timeout: httpx.Timeout
) -> ProbeResult:
    """
    Check `/infill`, at the server root. "Not supported" is not a failure.

    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model: The model id.
    :param httpx.Timeout timeout: The request timeout.
    :returns: PASS with a `content` key, UNSUPPORTED for a clear error
        body with status 400, 405 or 501, otherwise FAIL.
    :rtype: ProbeResult
    """
    body = {
        "model": model,
        "input_prefix": "def f(",
        "input_suffix": "):\n    pass\n",
        "n_predict": 1,
    }
    response = client.post(f"{root}/infill", json=body, timeout=timeout)
    if response.status_code in NOT_SUPPORTED_STATUSES and has_error_body(
        response
    ):
        return ProbeResult(
            INFILL, ProbeOutcome.UNSUPPORTED, f"status {response.status_code}"
        )
    decoded, problem = read_json(response)
    if problem:
        return fail(INFILL, problem)
    if not isinstance(decoded, dict) or "content" not in decoded:
        return fail(INFILL, "'content' is missing")
    return ok(INFILL, "content present")


def probe_preset(
    client: httpx.Client, root: str, model: str, timeout: httpx.Timeout
) -> ProbeResult:
    """
    Check that a request to a preset id is answered.

    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model: The preset id.
    :param httpx.Timeout timeout: The request timeout.
    :returns: The result.
    :rtype: ProbeResult
    """
    body = chat_request_body(model, stream=False)
    url = f"{root}{API_SUFFIX}/chat/completions"
    _, problem = post_json(client, url, body, timeout)
    if problem:
        return fail(PRESET, problem)
    return ok(PRESET, "status 200")


def post_json(
    client: httpx.Client,
    url: str,
    body: dict[str, Any],
    timeout: httpx.Timeout,
) -> tuple[Any, str]:
    """
    POST a JSON body and read a JSON reply.

    :param httpx.Client client: The HTTP client.
    :param str url: The full URL.
    :param dict[str, Any] body: The JSON body.
    :param httpx.Timeout timeout: The request timeout.
    :returns: The decoded reply and "", or None and the problem.
    :rtype: tuple[Any, str]
    """
    return read_json(client.post(url, json=body, timeout=timeout))


def read_json(response: httpx.Response) -> tuple[Any, str]:
    """
    Require status 200 and a JSON body.

    :param httpx.Response response: The reply.
    :returns: The decoded body and "", or None and the problem.
    :rtype: tuple[Any, str]
    """
    if response.status_code != OK:
        return None, f"status {response.status_code}"
    try:
        return response.json(), ""
    except ValueError:
        return None, "reply is not valid JSON"


def first_choice(decoded: object) -> dict[str, Any]:
    """
    Read `choices[0]`, or an empty object if the shape is wrong.

    :param object decoded: The decoded reply.
    :returns: The first choice.
    :rtype: dict[str, Any]
    """
    choices = decoded.get("choices") if isinstance(decoded, dict) else None
    if isinstance(choices, list) and choices:
        first = choices[0]
        if isinstance(first, dict):
            return first
    return {}


def has_error_body(response: httpx.Response) -> bool:
    """
    Tell whether the reply is a JSON object with an `error` entry.

    :param httpx.Response response: The reply.
    :returns: True if the body is `{"error": ...}`.
    :rtype: bool
    """
    try:
        decoded = response.json()
    except ValueError:
        return False
    return isinstance(decoded, dict) and "error" in decoded


def ok(name: str, detail: str) -> ProbeResult:
    """
    Build a passing result.

    :param str name: The probe name.
    :param str detail: The short detail.
    :returns: The result.
    :rtype: ProbeResult
    """
    return ProbeResult(name, ProbeOutcome.PASS, detail)


def fail(name: str, detail: str) -> ProbeResult:
    """
    Build a failing result.

    :param str name: The probe name.
    :param str detail: The short detail.
    :returns: The result.
    :rtype: ProbeResult
    """
    return ProbeResult(name, ProbeOutcome.FAIL, detail)
