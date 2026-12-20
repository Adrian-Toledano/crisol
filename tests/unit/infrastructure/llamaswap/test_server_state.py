"""Tests for `read_server_state`: what the running server really uses.

respx plays llama-swap. The `/running` body is the shape recorded in
tests/fixtures/llamaswap_running.json. No network is used.

The file is ordered constants, functions, then tests.
"""

import httpx
import respx

from crisol.infrastructure.llamaswap.server_state import (
    ServerState,
    read_server_state,
)

ROOT = "http://stub.test:8080"
MODEL = "qwen3-1.7b-q8_0:tune"
PROPS_URL = f"{ROOT}/upstream/{MODEL}/props"
RUNNING_URL = f"{ROOT}/running"
CMD = "/app/llama-server --port 5800\n--ctx-size 4096\n"


def running_body(
    model: str = MODEL, cmd: str | None = CMD
) -> dict[str, object]:
    """
    Build a `/running` body with one ready model.

    :param str model: The model id of the entry.
    :param str | None cmd: The command line, or None to leave it out.
    :returns: The JSON body.
    :rtype: dict[str, object]
    """
    entry: dict[str, object] = {"model": model, "state": "ready"}
    if cmd is not None:
        entry["cmd"] = cmd
    return {"running": [entry]}


def read() -> ServerState | None:
    """
    Read the state through a client that ignores the environment.

    :returns: What the reader returned.
    :rtype: ServerState | None
    """
    with httpx.Client(trust_env=False) as client:
        return read_server_state(f"{ROOT}/v1", MODEL, client)


@respx.mock
def test_props_context_and_running_command_are_read() -> None:
    """
    Read the context from `/props` and the command from `/running`.

    :returns: None. A pass means both values reach the state.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(
        json={"default_generation_settings": {"n_ctx": 4096}}
    )
    respx.get(RUNNING_URL).respond(json=running_body())
    assert read() == ServerState(4096, CMD)


@respx.mock
def test_top_level_n_ctx_is_accepted() -> None:
    """
    Accept `n_ctx` at the top level of `/props`.

    :returns: None. A pass means the older shape is read too.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    respx.get(RUNNING_URL).respond(json=running_body(cmd=None))
    assert read() == ServerState(2048, None)


@respx.mock
def test_an_unknown_model_gives_no_state() -> None:
    """
    Return None while llama-swap does not know the id yet.

    :returns: None. A pass means a 404 from `/props` is "not reloaded".
    :rtype: None
    """
    respx.get(PROPS_URL).respond(404)
    assert read() is None


@respx.mock
def test_an_unreachable_server_gives_no_state() -> None:
    """
    Return None, never raise, when the server cannot be reached.

    :returns: None. A pass means a transport error is "not reloaded".
    :rtype: None
    """
    respx.get(PROPS_URL).mock(side_effect=httpx.ConnectError("down"))
    assert read() is None


@respx.mock
def test_a_body_that_is_not_json_gives_no_state() -> None:
    """
    Return None for a reply that is not the expected JSON.

    :returns: None. A pass means garbage is "not reloaded".
    :rtype: None
    """
    respx.get(PROPS_URL).respond(text="not json")
    assert read() is None


@respx.mock
def test_another_running_model_leaves_the_command_empty() -> None:
    """
    Take the command only from the entry of the asked model.

    :returns: None. A pass means a different running id gives no command.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    respx.get(RUNNING_URL).respond(json=running_body(model="other"))
    assert read() == ServerState(2048, None)
