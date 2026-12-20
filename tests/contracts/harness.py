"""What a contract test needs to know about one LLMProvider implementation.

Contract tests are written once and run against every implementation. Each
implementation describes itself with a `ProviderHarness`, and is listed in
`PROVIDER_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from crisol.domain.chat import ToolCall
from crisol.domain.ports import LLMProvider
from crisol.infrastructure.fakes import FakeLLMProvider
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider
from tests.contracts.live_server import (
    DEAD_BASE_URL,
    LIVE_MODEL,
    UNKNOWN_MODEL,
    require_live_server,
    track_for_closing,
)

STUB_BASE_URL = "http://stub.test/v1"
STUB_MODEL = "stub-model"
STUB_PIECES = ("Hello ", "from the ", "stub server.")
STUB_THOUGHT = ("Let me ", "think.")
STUB_FINGERPRINT = "b9999-stub"
STUB_TOOL_CALLS = (ToolCall("get_weather", '{"city": "Paris"}'),)


@dataclass(frozen=True, slots=True)
class ProviderHarness:
    """
    One implementation of `LLMProvider`, ready for the contract tests.

    :ivar LLMProvider provider: A working provider that can answer requests
        for `model`.
    :ivar str model: A model id that `provider` knows.
    :ivar str unknown_model: A model id that `provider` does not know.
    :ivar Callable[[], LLMProvider] make_unreachable: Builds a provider of
        the same kind whose server cannot be reached.
    :ivar str | None fingerprint: The server fingerprint `provider` is set
        to report, or None when the server decides it (a live server).
    :ivar tuple[ToolCall, ...] | None tool_calls: The calls `provider` is
        set to make when a request offers tools, or None when the server
        decides it (a live server).
    """

    provider: LLMProvider
    model: str
    unknown_model: str
    make_unreachable: Callable[[], LLMProvider]
    fingerprint: str | None = None
    tool_calls: tuple[ToolCall, ...] | None = None


@dataclass(frozen=True, slots=True)
class ProviderFactory:
    """
    A named way to build a `ProviderHarness`.

    :ivar str name: Label shown in the test ids, for example "fake".
    :ivar Callable[[], ProviderHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs a real server, a GPU
        or Docker. Its tests get the `slow` marker.
    """

    name: str
    build: Callable[[], ProviderHarness]
    slow: bool = False


def build_fake_harness() -> ProviderHarness:
    """
    Describe FakeLLMProvider for the contract tests.

    :returns: A harness whose provider knows one model, and whose unreachable
        variant raises ProviderUnavailable on every call.
    :rtype: ProviderHarness
    """
    return ProviderHarness(
        provider=FakeLLMProvider(
            known_models=("fake-model",),
            reasoning="Let me think.",
            fingerprint=STUB_FINGERPRINT,
            tool_calls=STUB_TOOL_CALLS,
        ),
        model="fake-model",
        unknown_model="not-a-model",
        make_unreachable=lambda: FakeLLMProvider(unavailable=True),
        fingerprint=STUB_FINGERPRINT,
        tool_calls=STUB_TOOL_CALLS,
    )


def stub_server(request: httpx.Request) -> httpx.Response:
    """
    Play a tiny OpenAI-style server: one known model, plain and streamed.

    :param httpx.Request request: A chat-completions request.
    :returns: The reply a real server would send: JSON, or an event stream
        when the request sets `stream`, or a 404 for an unknown model.
    :rtype: httpx.Response
    """
    body = json.loads(request.content)
    if body["model"] != STUB_MODEL:
        error = {"message": "model does not exist", "code": "model_not_found"}
        return httpx.Response(404, json={"error": error})
    wire_calls = [
        {"function": {"name": c.name, "arguments": c.arguments_json}}
        for c in STUB_TOOL_CALLS
    ]
    if not body["stream"]:
        message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(STUB_PIECES),
            "reasoning_content": "".join(STUB_THOUGHT),
        }
        if "tools" in body:
            message["tool_calls"] = wire_calls
        choice = {"message": message, "finish_reason": "stop"}
        return httpx.Response(
            200, json={"model": STUB_MODEL, "choices": [choice]}
        )
    events: list[dict[str, Any]] = [
        {"choices": [{"delta": {"reasoning_content": t}}]}
        for t in STUB_THOUGHT
    ]
    events += [{"choices": [{"delta": {"content": p}}]} for p in STUB_PIECES]
    if "tools" in body:
        for number, call in enumerate(wire_calls):
            fragment = {"index": number, **call}
            delta = {"tool_calls": [fragment]}
            events.append({"choices": [{"delta": delta}]})
    finish = {"delta": {}, "finish_reason": "stop"}
    events.append(
        {"choices": [finish], "system_fingerprint": STUB_FINGERPRINT}
    )
    text = "".join(f"data: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, text=text + "data: [DONE]\n\n")


def refuse_connection(_request: httpx.Request) -> httpx.Response:
    """
    Play a server that nobody is listening on.

    :param httpx.Request _request: Any request; it is ignored.
    :returns: Nothing; it always raises.
    :rtype: httpx.Response
    :raises httpx.ConnectError: Always.
    """
    raise httpx.ConnectError("connection refused")


def build_openai_compat_harness() -> ProviderHarness:
    """
    Describe OpenAICompatProvider, talking to a stub server, for the tests.

    No network is used: the HTTP client's transport is the stub above.

    :returns: A harness whose provider knows `STUB_MODEL`, and whose
        unreachable variant gets "connection refused" on every call.
    :rtype: ProviderHarness
    """

    def build(
        handler: Callable[[httpx.Request], httpx.Response],
    ) -> LLMProvider:
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return OpenAICompatProvider(STUB_BASE_URL, client=client)

    return ProviderHarness(
        provider=build(stub_server),
        model=STUB_MODEL,
        unknown_model="not-a-model",
        make_unreachable=lambda: build(refuse_connection),
        fingerprint=STUB_FINGERPRINT,
        tool_calls=STUB_TOOL_CALLS,
    )


def build_live_harness() -> ProviderHarness:
    """
    Describe OpenAICompatProvider talking to a real llama-swap.

    :returns: A harness for the real server's `qwen3-8b-q4_k_m` model. Its
        unreachable variant points at a port nobody listens on.
    :rtype: ProviderHarness
    :raises pytest.skip.Exception: If no llama-swap answers.
    """
    base_url = require_live_server()
    return ProviderHarness(
        provider=track_for_closing(OpenAICompatProvider(base_url)),
        model=LIVE_MODEL,
        unknown_model=UNKNOWN_MODEL,
        make_unreachable=lambda: track_for_closing(
            OpenAICompatProvider(DEAD_BASE_URL)
        ),
    )


PROVIDER_FACTORIES: list[ProviderFactory] = [
    ProviderFactory(name="fake", build=build_fake_harness),
    ProviderFactory(
        name="openai-compat-stub", build=build_openai_compat_harness
    ),
    ProviderFactory(
        name="openai-compat-live", build=build_live_harness, slow=True
    ),
]
"""Every implementation the contract suite runs against.

Add one entry when you add an `LLMProvider` implementation.
"""
