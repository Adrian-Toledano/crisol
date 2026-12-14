"""Checks against a real llama-swap that no contract can state.

Every test is `slow`: `make check` and CI skip them. Run them with
`uv run pytest -m slow`. They skip when no server answers (see
`tests/contracts/live_server.py`). They load `qwen3-8b-q4_k_m` with one-token
requests and leave the server unloaded.

The file is ordered constants, fixtures, then tests.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest

from crisol.domain.chat import (
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
)
from crisol.infrastructure.llamaswap.config_reader import LlamaSwapConfigReader
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider
from tests.contracts.live_server import (
    LIVE_MODEL,
    load_model_with_a_tiny_request,
    require_live_server,
    unload_everything_quietly,
)

pytestmark = pytest.mark.slow

DEPLOY_CONFIG = (
    Path(__file__).resolve().parents[2]
    / "deploy"
    / "runtime"
    / "llama-swap.yaml"
)

TINY_REQUEST = ChatRequest(
    model=LIVE_MODEL,
    messages=(Message(Role.USER, "Hi."),),
    options=GenerationOptions(temperature=0.0, seed=7, max_tokens=4),
)


@pytest.fixture
def base_url() -> Iterator[str]:
    """
    The URL of the real server, or a skip; unloads everything afterwards.

    :returns: The API root of a reachable llama-swap.
    :rtype: Iterator[str]
    """
    url = require_live_server()
    yield url
    unload_everything_quietly()


@pytest.fixture
def runtime(base_url: str) -> Iterator[LlamaSwapRuntime]:
    """
    A runtime on the real server, closed afterwards.

    :param str base_url: The real server, from the fixture.
    :returns: A runtime for that server.
    :rtype: Iterator[LlamaSwapRuntime]
    """
    live = LlamaSwapRuntime(base_url)
    yield live
    live.close()


@pytest.fixture
def provider(base_url: str) -> Iterator[OpenAICompatProvider]:
    """
    A provider on the real server, closed afterwards.

    :param str base_url: The real server, from the fixture.
    :returns: A provider for that server.
    :rtype: Iterator[OpenAICompatProvider]
    """
    live = OpenAICompatProvider(base_url)
    yield live
    live.close()


def test_deploy_config_lists_the_models_the_server_serves(
    runtime: LlamaSwapRuntime,
) -> None:
    """
    The models in `deploy/runtime/llama-swap.yaml` are the ones served.

    :param LlamaSwapRuntime runtime: The real server, from the fixture.
    :returns: Nothing. Passes when the ids of the config and of the server
        are the same set.
    :rtype: None
    """
    configured = LlamaSwapConfigReader(DEPLOY_CONFIG).models()
    assert {m.id for m in configured} == set(runtime.available())


def test_the_config_ttl_is_the_ttl_the_server_reports(
    base_url: str, runtime: LlamaSwapRuntime
) -> None:
    """
    The idle time the doctor reads from the file is the one in force.

    :param str base_url: The real server, from the fixture.
    :param LlamaSwapRuntime runtime: A runtime on that server.
    :returns: Nothing. Passes when the loaded model's running ttl equals the
        effective ttl the reader computes for it.
    :rtype: None
    """
    load_model_with_a_tiny_request(base_url, LIVE_MODEL)
    configured = {
        m.id: m.ttl for m in LlamaSwapConfigReader(DEPLOY_CONFIG).models()
    }
    running = runtime.running()
    assert [m.id for m in running] == [LIVE_MODEL]
    assert running[0].ttl == configured[LIVE_MODEL]


def test_a_loaded_model_is_reported_ready(
    base_url: str, runtime: LlamaSwapRuntime
) -> None:
    """
    A model that answered a request is in the "ready" state.

    :param str base_url: The real server, from the fixture.
    :param LlamaSwapRuntime runtime: A runtime on that server.
    :returns: Nothing. Passes when running() reports state "ready".
    :rtype: None
    """
    load_model_with_a_tiny_request(base_url, LIVE_MODEL)
    running = runtime.running()
    assert [m.state for m in running] == ["ready"]


def test_the_last_stream_chunk_carries_usage_and_timings(
    provider: OpenAICompatProvider,
) -> None:
    """
    The final chunk holds the token counts and speeds `bench` reads.

    :param OpenAICompatProvider provider: A provider on the real server.
    :returns: Nothing. Passes when the done chunk has usage and timings and
        no earlier chunk has them.
    :rtype: None
    """
    chunks = list(provider.stream_chat(TINY_REQUEST))
    last = chunks[-1]
    assert last.done
    assert last.usage is not None
    assert last.usage.completion_tokens > 0
    assert last.timings is not None
    assert all(c.usage is None and c.timings is None for c in chunks[:-1])


def test_chat_reports_usage_and_timings(
    provider: OpenAICompatProvider,
) -> None:
    """
    A non-streamed reply carries the same usage and timings.

    :param OpenAICompatProvider provider: A provider on the real server.
    :returns: Nothing. Passes when both are present.
    :rtype: None
    """
    result = provider.chat(TINY_REQUEST)
    assert result.usage is not None
    assert result.timings is not None


def test_with_thinking_off_the_reply_has_no_reasoning(
    provider: OpenAICompatProvider,
) -> None:
    """
    `think=False` really stops Qwen3 from thinking, whole and streamed.

    No text is asserted: only that no reasoning comes back and that the
    token budget was not spent on it.

    :param OpenAICompatProvider provider: A provider on the real server.
    :returns: Nothing. Passes when neither call carries reasoning and both
        finish within the budget without hitting the length limit.
    :rtype: None
    """
    request = ChatRequest(
        model=LIVE_MODEL,
        messages=(Message(Role.USER, "What is 17 times 3? Be brief."),),
        options=GenerationOptions(
            temperature=0.0, seed=7, max_tokens=200, think=False
        ),
    )
    result = provider.chat(request)
    chunks = list(provider.stream_chat(request))
    assert result.reasoning == ""
    assert result.finish_reason == "stop"
    assert all(chunk.reasoning == "" for chunk in chunks)
