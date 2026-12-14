"""Helpers for contract cases that run against a real llama-swap.

These cases are marked `slow`, so `make check` and CI skip them. Run them
with `uv run pytest -m slow` on a machine where llama-swap is up (see
`docs/runtime.md`). When no server answers at `live_base_url()`, they skip
with a message instead of failing.

The file is ordered constants, then functions.
"""

import os
from typing import Protocol

import pytest

from crisol.domain.chat import (
    ChatRequest,
    GenerationOptions,
    Message,
    Role,
)
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider

DEFAULT_BASE_URL = "http://127.0.0.1:8080/v1"
DEAD_BASE_URL = "http://127.0.0.1:9/v1"
BASE_URL_VARIABLE = "CRISOL_BASE_URL"
LIVE_MODEL = "qwen3-8b-q4_k_m"
LIVE_IDLE_MODEL = "code-moe"
UNKNOWN_MODEL = "not-a-model"


class Closable(Protocol):
    """
    Anything with a `close()` method.

    :ivar close: Releases the resources the object holds.
    """

    def close(self) -> None:
        """
        Release the resources.

        :returns: Nothing.
        :rtype: None
        """


OPEN_CLIENTS: list[Closable] = []
"""Live clients built by the harnesses and not yet closed."""


def track_for_closing[T: Closable](client: T) -> T:
    """
    Remember a live client so the conftest closes it after the test.

    :param T client: A runtime or provider talking to the real server.
    :returns: The same client.
    :rtype: T
    """
    OPEN_CLIENTS.append(client)
    return client


def close_tracked_clients() -> None:
    """
    Close every client registered with `track_for_closing`.

    :returns: Nothing.
    :rtype: None
    """
    while OPEN_CLIENTS:
        OPEN_CLIENTS.pop().close()


def live_base_url() -> str:
    """
    Say where the real llama-swap is expected to listen.

    :returns: `CRISOL_BASE_URL` when set, else the default local URL.
    :rtype: str
    """
    return os.environ.get(BASE_URL_VARIABLE, DEFAULT_BASE_URL)


def require_live_server() -> str:
    """
    Skip the current test when no llama-swap answers.

    :returns: The base URL of the server that answered.
    :rtype: str
    :raises pytest.skip.Exception: If `/health` does not answer.
    """
    base_url = live_base_url()
    runtime = LlamaSwapRuntime(base_url)
    try:
        reachable = runtime.is_reachable()
    finally:
        runtime.close()
    if not reachable:
        pytest.skip(
            f"no llama-swap at {base_url}; start it "
            f"(docs/runtime.md) or set {BASE_URL_VARIABLE}"
        )
    return base_url


def unload_everything_quietly() -> None:
    """
    Leave the real server with no model loaded, ignoring a dead server.

    :returns: Nothing.
    :rtype: None
    """
    runtime = LlamaSwapRuntime(live_base_url())
    try:
        if runtime.is_reachable():
            runtime.unload_all()
    finally:
        runtime.close()


def load_model_with_a_tiny_request(base_url: str, model: str) -> None:
    """
    Load a model by asking it for a single token.

    :param str base_url: The API root of the real server.
    :param str model: The model to load.
    :returns: Nothing.
    :rtype: None
    """
    provider = OpenAICompatProvider(base_url)
    try:
        provider.chat(
            ChatRequest(
                model=model,
                messages=(Message(Role.USER, "Hi."),),
                options=GenerationOptions(max_tokens=1),
            )
        )
    finally:
        provider.close()
