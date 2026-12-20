"""Read what the running llama-server really uses, through llama-swap.

Spike S1 showed that a request sent right after a preset change can be
served by the OLD process, so the tuner must ask the server, not trust the
file it wrote. Two routes answer:

- `GET /upstream/{id}/props` is llama-server's own `/props`, proxied. It
  loads the model when it is not loaded, so it also warms the new process.
  The context is `default_generation_settings.n_ctx` (or `n_ctx`).
- `GET /running` lists the running processes with their `cmd`, the command
  line the process was started with.

Nothing here raises: any failure means "not known yet" and gives `None`,
because the caller polls until the server answers with the new setting.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx

from crisol.infrastructure.llamaswap.runtime import LIST_TIMEOUT, server_root

# `/props` loads the model when it is down, so it may wait for the load.
PROPS_TIMEOUT = httpx.Timeout(120.0, connect=2.0)
READY_STATE = "ready"


@dataclass(frozen=True, slots=True)
class ServerState:
    """
    What the running server reports about itself.

    :ivar int | None n_ctx: The context size in tokens, or None when the
        reply did not carry it.
    :ivar str | None cmd: The command line of the process, or None when
        `/running` did not list the model or did not give it.
    """

    n_ctx: int | None
    cmd: str | None


def read_server_state(
    base_url: str, model_id: str, client: httpx.Client | None = None
) -> ServerState | None:
    """
    Ask the server how the model is running now.

    :param str base_url: Where llama-swap listens; "/v1" is dropped.
    :param str model_id: The id of the model, `base:preset` included.
    :param httpx.Client | None client: The HTTP client. None builds one
        that ignores proxy environment variables and is closed after.
    :returns: The state, or None when the server cannot be reached, does
        not know the id yet, or answers something that is not JSON.
    :rtype: ServerState | None
    """
    if client is not None:
        return ask(client, server_root(base_url), model_id)
    with httpx.Client(trust_env=False) as own_client:
        return ask(own_client, server_root(base_url), model_id)


def ask(client: httpx.Client, root: str, model_id: str) -> ServerState | None:
    """
    Read `/props`, then the command from `/running`.

    :param httpx.Client client: The HTTP client.
    :param str root: The server root.
    :param str model_id: The model id.
    :returns: The state, or None on any failure.
    :rtype: ServerState | None
    """
    try:
        props = get_json(client, props_url(root, model_id), PROPS_TIMEOUT)
        running = get_json(client, f"{root}/running", LIST_TIMEOUT)
    except (httpx.HTTPError, ValueError):
        return None
    return ServerState(context_of(props), command_of(running, model_id))


def props_url(root: str, model_id: str) -> str:
    """
    Build the proxied `/props` URL of a model.

    :param str root: The server root.
    :param str model_id: The model id; every reserved character except
        the colon of a preset id is percent-encoded.
    :returns: The URL.
    :rtype: str
    """
    return f"{root}/upstream/{quote(model_id, safe=':')}/props"


def get_json(client: httpx.Client, url: str, timeout: httpx.Timeout) -> Any:
    """
    GET a URL and decode the JSON body.

    :param httpx.Client client: The HTTP client.
    :param str url: The full URL.
    :param httpx.Timeout timeout: The timeout of this call.
    :returns: The decoded body.
    :rtype: Any
    :raises httpx.HTTPError: If the call fails or the status is an error.
    :raises ValueError: If the body is not JSON.
    """
    response = client.get(url, timeout=timeout)
    response.raise_for_status()
    return response.json()


def context_of(props: Any) -> int | None:
    """
    Take the context size out of a `/props` body.

    :param Any props: The decoded body.
    :returns: The size, or None when it is missing or not a number.
    :rtype: int | None
    """
    if not isinstance(props, dict):
        return None
    settings = props.get("default_generation_settings")
    inner = settings.get("n_ctx") if isinstance(settings, dict) else None
    value = inner if inner is not None else props.get("n_ctx")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def command_of(running: Any, model_id: str) -> str | None:
    """
    Find the command line of a ready model in a `/running` body.

    :param Any running: The decoded body.
    :param str model_id: The model id.
    :returns: The `cmd` of the ready entry of that id, or None.
    :rtype: str | None
    """
    entries = running.get("running") if isinstance(running, dict) else None
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        ready = entry.get("state") == READY_STATE
        command = entry.get("cmd")
        if entry.get("model") == model_id and ready:
            return command if isinstance(command, str) else None
    return None
