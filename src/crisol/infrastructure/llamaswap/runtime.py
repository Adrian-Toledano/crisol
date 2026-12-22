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

from collections.abc import Callable, Mapping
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
from crisol.infrastructure.whole_number import is_count

API_SUFFIX = "/v1"
# Listing is quick, so a hung server must not block callers like `doctor`.
LIST_TIMEOUT = httpx.Timeout(5.0, connect=2.0)
# Unloading may wait for the model process to stop.
UNLOAD_TIMEOUT = httpx.Timeout(60.0, connect=2.0)


class LlamaSwapRuntime:
    """
    A `ModelRuntime` that talks to a llama-swap proxy over HTTP.

    Every call sends its own timeout, so an injected client works the same:
    5 s to read for the list calls, 60 s for unloading (the model process
    must stop), 2 s for the health check. Connect is always 2 s.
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
            server is local, with a 60 s read timeout as a fallback.
            Tests pass a client with a mock transport.
        :returns: Nothing.
        :rtype: None
        """
        self._root = server_root(base_url)
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(60.0, connect=2.0),
            trust_env=False,
        )

    def is_reachable(self) -> bool:
        """
        Ask `GET /health`, waiting at most 2 seconds.

        :returns: True for a 2xx reply, False for anything else.
        :rtype: bool
        """
        try:
            response = self._client.get(f"{self._root}/health", timeout=2.0)
        except (httpx.HTTPError, httpx.InvalidURL):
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
        body = self._send("GET", f"{API_SUFFIX}/models", LIST_TIMEOUT)
        return [read_text(entry, "id") for entry in read_list(body, "data")]

    def running(self) -> list[RunningModel]:
        """
        List the loaded models from `GET /running`.

        :returns: The models, sorted by id by the server.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For an error reply or a malformed one.
        """
        body = self._send("GET", "/running", LIST_TIMEOUT)
        return [to_running_model(e) for e in read_list(body, "running")]

    def unload(self, model_id: str) -> None:
        """
        Unload one model with `POST /api/models/unload/{id}`.

        A known model that is not running answers 200: confirmed against
        v280 on 2026-12-13 (live contract case
        test_unload_of_an_idle_model_is_a_no_op).

        :param str model_id: The id of a model the server knows.
        :returns: Nothing.
        :rtype: None
        :raises ModelNotFound: If the id is blank or "."/"..", or the server
            answers 404 for it.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For any other failure.
        """
        path = unload_path(model_id)
        self._send("POST", path, UNLOAD_TIMEOUT, model_id)

    def unload_all(self) -> None:
        """
        Unload every model with `POST /api/models/unload`.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For any other failure.
        """
        self._send("POST", "/api/models/unload", UNLOAD_TIMEOUT)

    def close(self) -> None:
        """
        Close the HTTP client and its connections.

        :returns: Nothing.
        :rtype: None
        """
        self._client.close()

    def _send(
        self,
        method: str,
        path: str,
        timeout: httpx.Timeout,
        model_id: str | None = None,
    ) -> httpx.Response:
        """
        Send one request and turn failures into domain errors.

        :param str method: The HTTP method.
        :param str path: The path, starting with "/".
        :param httpx.Timeout timeout: The timeouts for this request.
        :param str | None model_id: The model the call is about, so a 404
            becomes `ModelNotFound`. None means a 404 is a plain error.
        :returns: The successful reply.
        :rtype: httpx.Response
        :raises ModelNotFound: For a 404 when `model_id` is given.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises ProviderError: For any other failure.
        """
        try:
            response = self._client.request(
                method, f"{self._root}{path}", timeout=timeout
            )
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise domain_error(error) from error
        if response.is_error:
            raise error_from_response(response, model_id)
        return response


def domain_error(error: httpx.HTTPError | httpx.InvalidURL) -> ProviderError:
    """
    Turn an httpx failure into the domain error that names it.

    :param httpx.HTTPError | httpx.InvalidURL error: What httpx raised.
    :returns: `ProviderUnavailable` for a transport failure, else
        `ProviderError`.
    :rtype: ProviderError
    """
    if isinstance(error, httpx.TransportError):
        return ProviderUnavailable(f"cannot reach llama-swap: {error}")
    return ProviderError(f"HTTP error: {error}")


def with_client[T](
    client: httpx.Client | None, work: Callable[[httpx.Client], T]
) -> T:
    """
    Run `work` with the given client, or with an own one closed after.

    The own client ignores proxy environment variables, because the server
    is local.

    :param httpx.Client | None client: The client to use, or None.
    :param Callable[[httpx.Client], T] work: What to run with the client.
    :returns: What `work` returns.
    :rtype: T
    """
    if client is not None:
        return work(client)
    with httpx.Client(trust_env=False) as own_client:
        return work(own_client)


def server_root(base_url: str) -> str:
    """
    Turn a base URL into the server root, without "/v1" or a trailing "/".

    :param str base_url: The configured URL.
    :returns: The root, for example "http://127.0.0.1:8080".
    :rtype: str
    """
    return base_url.rstrip("/").removesuffix(API_SUFFIX).rstrip("/")


def unload_path(model_id: str) -> str:
    """
    Build the unload path for one model, as a single encoded segment.

    Every reserved character is percent-encoded, "/" included, so an id can
    never reach another route. Whether llama-swap routes ids that contain
    "/" this way is not verified live.

    :param str model_id: The model id.
    :returns: The path, for example "/api/models/unload/chat%20dense".
    :rtype: str
    :raises ModelNotFound: If the id is blank, ".", or "..".
    """
    unusable_ids = ("", ".", "..")
    if model_id.strip() in unusable_ids:
        raise ModelNotFound(model_id)
    return f"/api/models/unload/{quote(model_id, safe='')}"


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
    if status == 404 and model_id is not None:
        return ModelNotFound(model_id)
    unavailable_statuses = (502, 503, 504)
    if status in unavailable_statuses:
        return ProviderUnavailable(f"llama-swap unavailable ({status})")
    max_message_length = 200
    message = response.text.strip()[:max_message_length]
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


def to_running_model(entry: object) -> RunningModel:
    """
    Build a `RunningModel` from one `/running` entry.

    The state is passed through unchecked. `ttl` is the configured idle
    time in seconds; 0 or absent is read as "never unloads" (None), which
    is not verified live.

    :param object entry: One element of the `running` list.
    :returns: The model.
    :rtype: RunningModel
    :raises ProviderError: If a field has the wrong type or a value that
        a `RunningModel` cannot hold.
    """
    ttl = entry.get("ttl", 0) if isinstance(entry, Mapping) else None
    if not is_count(ttl) or ttl < 0:
        raise ProviderError("llama-swap entry has an invalid 'ttl'")
    model_id = read_text(entry, "model")
    state = read_text(entry, "state")
    try:
        idle = timedelta(seconds=ttl) if ttl else None
        return RunningModel(id=model_id, state=state, ttl=idle)
    except (ValueError, OverflowError) as error:
        raise ProviderError(f"llama-swap entry is invalid: {error}") from error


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
