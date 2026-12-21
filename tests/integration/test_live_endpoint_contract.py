"""The promises of `docs/endpoint-contract.md` against a real llama-swap.

Every test is `slow`: `make check` and CI skip them. Run them with
`CRISOL_BASE_URL=http://127.0.0.1:8080/v1 uv run pytest -m slow
tests/integration/test_live_endpoint_contract.py` (the variable is optional:
that URL is the default). They skip when no server answers. They talk to
the server with plain HTTP, as any other client would, load only
`qwen3-1.7b-q8_0` and its `agent` preset with a few-token request, and leave
the server unloaded. They assert on status, JSON shape and framing only,
never on generated text.

The file is ordered constants, fixtures, functions, then tests.
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from tests.contracts.live_server import (
    require_live_server,
    unload_everything_quietly,
)

pytestmark = pytest.mark.slow

REGISTRY = Path(__file__).resolve().parents[2] / "config" / "models.yaml"
SMALLEST_MODEL = "qwen3-1.7b-q8_0"
AGENT_PRESET_ID = f"{SMALLEST_MODEL}:agent"
CONNECT_SECONDS = 5.0
READ_SECONDS = 300.0
DONE_LINE = "data: [DONE]"
DATA_PREFIX = "data: "
NO_THINKING = {"enable_thinking": False}
MAX_TOKENS = 8
WEATHER_TOOL = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "Get the weather of a city.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}


@pytest.fixture
def client() -> Iterator[httpx.Client]:
    """
    An HTTP client rooted at the real server, or a skip.

    The server is left with no model loaded afterwards.

    :returns: A client whose base URL is the API root.
    :rtype: Iterator[httpx.Client]
    """
    base_url = require_live_server()
    timeout = httpx.Timeout(READ_SECONDS, connect=CONNECT_SECONDS)
    http = httpx.Client(base_url=base_url, timeout=timeout)
    yield http
    http.close()
    unload_everything_quietly()


def registry_ids() -> set[str]:
    """
    List the ids that `config/models.yaml` generates for llama-swap.

    :returns: Each base id and each `<base>:<preset>` id.
    :rtype: set[str]
    """
    document = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))
    ids: set[str] = set()
    for entry in document["models"]:
        ids.add(entry["id"])
        for preset in entry.get("presets") or {}:
            ids.add(f"{entry['id']}:{preset}")
    return ids


def chat_body(model: str, **extra: Any) -> dict[str, Any]:
    """
    Build a short chat request with thinking off.

    :param str model: The id for the `model` field.
    :param Any extra: More top-level fields, such as `stream` or `tools`.
    :returns: The JSON body.
    :rtype: dict[str, Any]
    """
    body: dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": "Hi."}],
        "max_tokens": MAX_TOKENS,
        "chat_template_kwargs": NO_THINKING,
    }
    body.update(extra)
    return body


def stream_events(client: httpx.Client, body: dict[str, Any]) -> list[str]:
    """
    Post a streamed request and collect the `data:` payloads.

    :param httpx.Client client: The client on the real server.
    :param dict[str, Any] body: The request body.
    :returns: Each payload after `data: `, in order, `[DONE]` included.
    :rtype: list[str]
    """
    payloads: list[str] = []
    with client.stream("POST", "/chat/completions", json=body) as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith(DATA_PREFIX):
                payloads.append(line.removeprefix(DATA_PREFIX))
    return payloads


def test_models_lists_every_registry_id_and_preset(
    client: httpx.Client,
) -> None:
    """
    Ask `GET /v1/models` without a key.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means status 200 and every id generated from
        `config/models.yaml`, presets as `<base>:<preset>`, is listed.
    :rtype: None
    """
    response = client.get("/models")
    assert response.status_code == 200
    listed = {entry["id"] for entry in response.json()["data"]}
    assert registry_ids() <= listed


def test_chat_completion_has_a_well_formed_message(
    client: httpx.Client,
) -> None:
    """
    Post a non-streamed request to the smallest model.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means status 200 and a `choices[0].message`
        object with role `assistant` and a `content` that is text or null.
    :rtype: None
    """
    response = client.post("/chat/completions", json=chat_body(SMALLEST_MODEL))
    assert response.status_code == 200
    choice = response.json()["choices"][0]
    assert choice["message"]["role"] == "assistant"
    assert isinstance(choice["message"].get("content"), str | None)


def test_chat_completion_reports_usage_counts(
    client: httpx.Client,
) -> None:
    """
    Post a non-streamed request and read its `usage`.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means prompt and completion token counts are
        integers.
    :rtype: None
    """
    response = client.post("/chat/completions", json=chat_body(SMALLEST_MODEL))
    usage = response.json()["usage"]
    assert isinstance(usage["prompt_tokens"], int)
    assert isinstance(usage["completion_tokens"], int)


def test_streaming_ends_with_done_after_json_events(
    client: httpx.Client,
) -> None:
    """
    Post a streamed request to the smallest model.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means the last event is `[DONE]` and every
        earlier event is a JSON object with a `choices` or `usage` key.
    :rtype: None
    """
    body = chat_body(SMALLEST_MODEL, stream=True)
    payloads = stream_events(client, body)
    assert payloads[-1] == DONE_LINE.removeprefix(DATA_PREFIX)
    events = [json.loads(payload) for payload in payloads[:-1]]
    assert events
    assert all("choices" in event or "usage" in event for event in events)


def test_streaming_with_include_usage_sends_a_usage_event(
    client: httpx.Client,
) -> None:
    """
    Post a streamed request with `stream_options.include_usage`.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means some event carries a `usage` object.
    :rtype: None
    """
    body = chat_body(
        SMALLEST_MODEL,
        stream=True,
        stream_options={"include_usage": True},
    )
    payloads = stream_events(client, body)
    events = [json.loads(payload) for payload in payloads[:-1]]
    assert any(isinstance(event.get("usage"), dict) for event in events)


def test_tools_request_gets_a_tool_call_or_a_message(
    client: httpx.Client,
) -> None:
    """
    Post a request with one tool schema.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means status 200 and a message whose
        `tool_calls`, when present, is a list of calls whose
        `function.name` and `function.arguments` are text.
    :rtype: None
    """
    body = chat_body(SMALLEST_MODEL, tools=[WEATHER_TOOL])
    response = client.post("/chat/completions", json=body)
    assert response.status_code == 200
    message = response.json()["choices"][0]["message"]
    calls = message.get("tool_calls") or []
    assert isinstance(calls, list)
    for call in calls:
        assert isinstance(call["function"]["name"], str)
        assert isinstance(call["function"]["arguments"], str)


def test_agent_preset_id_is_accepted(client: httpx.Client) -> None:
    """
    Post a request that names the `:agent` preset id.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means status 200 and a `choices[0].message`.
    :rtype: None
    """
    response = client.post(
        "/chat/completions", json=chat_body(AGENT_PRESET_ID)
    )
    assert response.status_code == 200
    assert "message" in response.json()["choices"][0]


def test_thinking_off_leaves_reasoning_content_empty(
    client: httpx.Client,
) -> None:
    """
    Post a request with `enable_thinking` false.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means `reasoning_content` is absent, null or
        empty.
    :rtype: None
    """
    response = client.post("/chat/completions", json=chat_body(SMALLEST_MODEL))
    message = response.json()["choices"][0]["message"]
    assert not message.get("reasoning_content")


def test_unknown_model_id_is_refused(client: httpx.Client) -> None:
    """
    Post a request for an id the server does not serve.

    :param httpx.Client client: The client on the real server.
    :returns: None. A pass means status 404 or 400, never 200.
    :rtype: None
    """
    response = client.post("/chat/completions", json=chat_body("not-a-model"))
    assert response.status_code in (400, 404)
