"""Tests for `read_server_state`: what the running server really uses.

respx plays llama-swap. The `/running` body is the shape recorded in
tests/fixtures/llamaswap_running.json. No network is used.

The file is ordered constants, functions, then tests.
"""

from typing import Any

import httpx
import pytest
import respx

from crisol.infrastructure.llamaswap.runtime import LIST_TIMEOUT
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


def running_entry(state: str, cmd: object = CMD) -> dict[str, object]:
    """
    Build one `/running` entry of the test model.

    :param str state: The state of the process.
    :param object cmd: The `cmd` value.
    :returns: The entry.
    :rtype: dict[str, object]
    """
    return {"model": MODEL, "state": state, "cmd": cmd}


@respx.mock
def test_a_model_that_is_not_ready_has_no_command() -> None:
    """
    Ignore an entry that is still starting or already stopping.

    :returns: None. A pass means only the `ready` state gives a command.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    for state in ("starting", "stopping"):
        body = {"running": [running_entry(state)]}
        respx.get(RUNNING_URL).respond(json=body)
        assert read() == ServerState(2048, None)


@respx.mock
def test_entries_before_the_match_are_skipped() -> None:
    """
    Skip non-object entries and other models, then find the right one.

    :returns: None. A pass means the later ready entry gives the command.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    entries = [
        "junk",
        None,
        {"model": "other", "state": "ready", "cmd": "x"},
        running_entry("ready"),
    ]
    respx.get(RUNNING_URL).respond(json={"running": entries})
    assert read() == ServerState(2048, CMD)


@respx.mock
def test_a_command_that_is_not_text_is_dropped() -> None:
    """
    Report no command when `cmd` is not a string.

    :returns: None. A pass means a list `cmd` gives None.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    body = {"running": [running_entry("ready", ["a", "b"])]}
    respx.get(RUNNING_URL).respond(json=body)
    assert read() == ServerState(2048, None)


@respx.mock
def test_a_running_body_without_a_list_gives_no_command() -> None:
    """
    Cope with a `/running` body of the wrong shape.

    :returns: None. A pass means each odd body gives an empty command.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    bodies: list[object] = [{"running": "no"}, {"other": []}, ["x"]]
    for body in bodies:
        respx.get(RUNNING_URL).respond(json=body)
        assert read() == ServerState(2048, None)


@respx.mock
def test_a_server_error_gives_no_state() -> None:
    """
    Treat a 5xx from either route as "not known yet".

    :returns: None. A pass means each failing route gives None.
    :rtype: None
    """
    respx.get(PROPS_URL).respond(503, json={"n_ctx": 2048})
    assert read() is None
    respx.get(PROPS_URL).respond(json={"n_ctx": 2048})
    respx.get(RUNNING_URL).respond(500, json=running_body())
    assert read() is None


@respx.mock
def test_a_context_that_is_not_a_number_is_dropped() -> None:
    """
    Reject a boolean or text where the context size should be.

    :returns: None. A pass means each gives no context, and a zero
        context is kept as a number.
    :rtype: None
    """
    respx.get(RUNNING_URL).respond(json=running_body(cmd=None))
    for value in (True, "4096", 40.5, None):
        respx.get(PROPS_URL).respond(json={"n_ctx": value})
        assert read() == ServerState(None, None)
    respx.get(PROPS_URL).respond(json=["not", "an", "object"])
    assert read() == ServerState(None, None)
    respx.get(PROPS_URL).respond(json={"n_ctx": 0})
    assert read() == ServerState(0, None)


@respx.mock
def test_the_nested_context_wins_over_the_top_level_one() -> None:
    """
    Prefer `default_generation_settings.n_ctx` to a top-level `n_ctx`.

    :returns: None. A pass means 4096 is read, not 1024.
    :rtype: None
    """
    body = {"default_generation_settings": {"n_ctx": 4096}, "n_ctx": 1024}
    respx.get(PROPS_URL).respond(json=body)
    respx.get(RUNNING_URL).respond(json=running_body())
    assert read() == ServerState(4096, CMD)


@respx.mock
def test_a_model_id_is_encoded_but_keeps_its_colon() -> None:
    """
    Percent-encode a slash or a space of the id in the URL path.

    :returns: None. A pass means the request path carries `%2F` and `%20`
        and the colon of the preset stays.
    :rtype: None
    """
    model = "org/my model:tune"
    expected = f"{ROOT}/upstream/org%2Fmy%20model:tune/props"
    props = respx.get(url__regex=r".*/props").respond(json={"n_ctx": 1})
    respx.get(RUNNING_URL).respond(json={"running": []})
    with httpx.Client(trust_env=False) as client:
        read_server_state(ROOT, model, client)
    assert str(props.calls.last.request.url) == expected


@respx.mock
def test_each_call_gets_its_own_timeout() -> None:
    """
    Wait long for `/props` (it loads the model) and briefly for `/running`.

    :returns: None. A pass means `/props` has a 120 s read and a 2 s
        connect timeout, and `/running` the short list timeout.
    :rtype: None
    """
    props = respx.get(PROPS_URL).respond(json={"n_ctx": 1})
    running = respx.get(RUNNING_URL).respond(json=running_body())
    read()
    props_timeout = props.calls.last.request.extensions["timeout"]
    running_timeout = running.calls.last.request.extensions["timeout"]
    assert props_timeout == {
        "connect": 2.0,
        "read": 120.0,
        "write": 120.0,
        "pool": 120.0,
    }
    assert running_timeout["read"] == LIST_TIMEOUT.read
    assert running_timeout["connect"] == LIST_TIMEOUT.connect


@respx.mock
def test_an_own_client_ignores_the_environment_and_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Build the client with `trust_env=False` and close it after.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means one client was built without the proxy
        environment and it is closed when the call returns.
    :rtype: None
    """
    built: list[httpx.Client] = []
    options: list[dict[str, object]] = []

    class Recording(httpx.Client):
        def __init__(self, **kwargs: Any) -> None:
            options.append(kwargs)
            super().__init__(**kwargs)
            built.append(self)

    monkeypatch.setattr(httpx, "Client", Recording)
    respx.get(PROPS_URL).respond(json={"n_ctx": 1})
    respx.get(RUNNING_URL).respond(json=running_body())
    assert read_server_state(ROOT, MODEL) == ServerState(1, CMD)
    assert options == [{"trust_env": False}]
    assert built[0].is_closed
