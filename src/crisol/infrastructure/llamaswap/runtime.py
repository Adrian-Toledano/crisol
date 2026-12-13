"""ModelRuntime for llama-swap. All its endpoint knowledge lives here.

Endpoints, as read from the llama-swap v280 source (not from a live server):

- `GET /health` answers "OK". Used by `is_reachable()`.
- `GET /v1/models` is the OpenAI model list.
- `GET /running` answers `{"running": [{"model", "state", "ttl", ...}]}`,
  with only the processes that are not stopped.
- `POST /api/models/unload` unloads every model and is idempotent.
- `POST /api/models/unload/{id}` answers 200, or 404 for an id the proxy
  does not handle. The old `GET /unload` route is not used.

Raw httpx errors never leave this module.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Mapping
from datetime import timedelta
from typing import Any
from urllib.parse import quote

import httpx

from crisol.domain.errors import (
    ModelNotFound,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.models import RunningModel

CONNECT_TIMEOUT_SECONDS = 2.0
READ_TIMEOUT_SECONDS = 60.0
REACHABLE_TIMEOUT_SECONDS = 2.0
API_SUFFIX = "/v1"
UNAVAILABLE_STATUSES = (502, 503, 504)
MAX_MESSAGE_LENGTH = 200


class LlamaSwapRuntime:
    """
    A `ModelRuntime` that talks to a llama-swap proxy over HTTP.

    The read timeout is generous because unloading waits for the model
    process to stop.
    """

    def __init__(
        self, base_url: str, client: httpx.Client | None = None
    ) -> None:
        """
        Build the runtime.

        :param str base_url: Where llama-swap listens. A trailing "/v1" or
            "/" is dropped, so the same value as the provider's works, for
            example "http://127.0.0.1:8080/v1".
        :param httpx.Client | None client: The HTTP client to use. None
            builds one that ignores proxy environment variables, because the
            server is local. Tests pass a client with a mock transport.
        :returns: Nothing.
        :rtype: None
        """
        self._root = server_root(base_url)
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(
                READ_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS
            ),
            trust_env=False,
        )

    def is_reachable(self) -> bool:
        """
        Ask `GET /health`, waiting at most 2 seconds.

        :returns: True for a 2xx reply, False for anything else.
        :rtype: bool
        """
        try:
            response = self._client.get(
                f"{self._root}/health", timeout=REACHABLE_TIMEOUT_SECONDS
            )
        except httpx.HTTPError:
            return False
        return response.is_success

    def available(self) -> list[str]:
        """
        List the model ids from `GET /v1/models`.

        :returns: The ids, in the order the server lists them.
        :rtype: list[str]
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For an error reply or a malformed one.
        """
        body = self._send("GET", f"{API_SUFFIX}/models")
        return [read_text(entry, "id") for entry in read_list(body, "data")]

    def running(self) -> list[RunningModel]:
        """
        List the loaded models from `GET /running`.

        :returns: The models, sorted by id by the server.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For an error reply or a malformed one.
        """
        body = self._send("GET", "/running")
        return [to_running_model(e) for e in read_list(body, "running")]

    def unload(self, model_id: str) -> None:
        """
        Unload one model with `POST /api/models/unload/{id}`.

        Whether the server accepts a known model that is not running is not
        verified; the source suggests it answers 200.

        :param str model_id: The id of a model the server knows.
        :returns: Nothing.
        :rtype: None
        :raises ModelNotFound: If the server answers 404 for the id.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For any other failure.
        """
        # Ids with "/" are kept as path segments; the route is unverified.
        path = f"/api/models/unload/{quote(model_id, safe='/')}"
        self._send("POST", path, model_id=model_id)

    def unload_all(self) -> None:
        """
        Unload every model with `POST /api/models/unload`.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For any other failure.
        """
        self._send("POST", "/api/models/unload")

    def close(self) -> None:
        """
        Close the HTTP client and its connections.

        :returns: Nothing.
        :rtype: None
        """
        self._client.close()

    def _send(
        self, method: str, path: str, model_id: str | None = None
    ) -> httpx.Response:
        """
        Send one request and turn failures into domain errors.

        :param str method: The HTTP method.
        :param str path: The path, starting with "/".
        :param str | None model_id: The model the call is about, so a 404
            becomes `ModelNotFound`. None means a 404 is a plain error.
        :returns: The successful reply.
        :rtype: httpx.Response
        :raises ModelNotFound: For a 404 when `model_id` is given.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For any other failure.
        """
        try:
            response = self._client.request(method, f"{self._root}{path}")
        except httpx.TransportError as error:
            raise ProviderUnavailable(
                f"cannot reach llama-swap: {error}"
            ) from error
        except httpx.HTTPError as error:
            raise ProviderError(f"HTTP error: {error}") from error
        if response.is_error:
            raise error_from_response(response, model_id)
        return response


def server_root(base_url: str) -> str:
    """
    Turn a base URL into the server root, without "/v1" or a trailing "/".

    :param str base_url: The configured URL.
    :returns: The root, for example "http://127.0.0.1:8080".
    :rtype: str
    """
    return base_url.rstrip("/").removesuffix(API_SUFFIX).rstrip("/")


def error_from_response(
    response: httpx.Response, model_id: str | None
) -> ProviderError:
    """
    Choose the domain error for an error reply.

    :param httpx.Response response: A reply with an error status.
    :param str | None model_id: The model the call was about, if any.
    :returns: `ModelNotFound` for a 404 about a model,
        `ProviderUnavailable` for 502, 503 and 504, else `ProviderError`.
    :rtype: ProviderError
    """
    status = response.status_code
    message = response.text.strip()[:MAX_MESSAGE_LENGTH]
    if status == 404 and model_id is not None:
        return ModelNotFound(model_id)
    if status in UNAVAILABLE_STATUSES:
        return ProviderUnavailable(f"llama-swap unavailable ({status})")
    return ProviderError(f"llama-swap error ({status}): {message}")


def read_list(response: httpx.Response, key: str) -> list[Any]:
    """
    Read a list stored under `key` in a JSON object reply.

    :param httpx.Response response: A successful reply.
    :param str key: The key of the list.
    :returns: The list.
    :rtype: list[Any]
    :raises ProviderError: If the body is not an object holding a list.
    """
    try:
        decoded = response.json()
    except ValueError as error:
        raise ProviderError("llama-swap reply is not valid JSON") from error
    items = decoded.get(key) if isinstance(decoded, dict) else None
    if not isinstance(items, list):
        raise ProviderError(f"llama-swap reply has no '{key}' list")
    return items


def read_text(entry: object, key: str) -> str:
    """
    Read a text field of a reply entry.

    :param object entry: One element of a reply list.
    :param str key: The field to read.
    :returns: The field.
    :rtype: str
    :raises ProviderError: If the entry is not an object with that text.
    """
    value = entry.get(key) if isinstance(entry, Mapping) else None
    if not isinstance(value, str):
        raise ProviderError(f"llama-swap entry has no text '{key}'")
    return value


def to_running_model(entry: object) -> RunningModel:
    """
    Build a `RunningModel` from one `/running` entry.

    The state is passed through unchecked. `ttl` is the configured idle
    time in seconds; 0 or absent is read as "never unloads" (None), which
    is not verified against the llama-swap source.

    :param object entry: One element of the `running` list.
    :returns: The model.
    :rtype: RunningModel
    :raises ProviderError: If a field has the wrong type.
    """
    ttl = entry.get("ttl", 0) if isinstance(entry, Mapping) else None
    if isinstance(ttl, bool) or not isinstance(ttl, int) or ttl < 0:
        raise ProviderError("llama-swap entry has an invalid 'ttl'")
    return RunningModel(
        id=read_text(entry, "model"),
        state=read_text(entry, "state"),
        ttl=timedelta(seconds=ttl) if ttl else None,
    )
