"""Read the model entries of llama-swap's `GET /v1/models`.

Recorded shape (llama-swap v280): `{"data": [entry, ...]}`. An entry has
`id`, and may have `capabilities` (an object such as
`{"function_calling": true}`) and `context_length`. Other fields (`meta`,
`status`, `architecture`...) are ignored, and an entry without the
capability fields is valid.

Raw httpx errors never leave this module.

The file is ordered constants, functions.
"""

from collections.abc import Mapping

import httpx

from crisol.domain.errors import (
    ProviderError,
    ProviderUnauthorized,
    ProviderUnavailable,
)
from crisol.domain.models import ServedModel
from crisol.infrastructure.llamaswap.runtime import (
    API_SUFFIX,
    LIST_TIMEOUT,
    error_from_response,
    read_list,
    read_text,
    server_root,
)

UNAUTHORIZED = 401


def read_served_models(
    base_url: str, client: httpx.Client | None = None
) -> list[ServedModel]:
    """
    Read the model entries from `<base_url>/models`.

    :param str base_url: Where llama-swap listens. A trailing "/v1" or "/"
        is dropped, then one "/v1" is added.
    :param httpx.Client | None client: The HTTP client. None builds one
        that ignores proxy environment variables and is closed after.
    :returns: The entries, in the server's order.
    :rtype: list[ServedModel]
    :raises ProviderUnavailable: If the server cannot be reached, times
        out, or answers 502, 503 or 504.
    :raises ProviderUnauthorized: If the server answers 401.
    :raises ProviderError: For any other error reply or a malformed body.
    """
    url = f"{server_root(base_url)}{API_SUFFIX}/models"
    if client is not None:
        return parse_entries(fetch(client, url))
    with httpx.Client(trust_env=False) as own_client:
        return parse_entries(fetch(own_client, url))


def fetch(client: httpx.Client, url: str) -> httpx.Response:
    """
    GET the list and turn failures into domain errors.

    :param httpx.Client client: The HTTP client.
    :param str url: The full URL.
    :returns: The successful reply.
    :rtype: httpx.Response
    :raises ProviderUnavailable: If the server cannot be reached.
    :raises ProviderUnauthorized: If the server answers 401.
    :raises ProviderError: For an error reply or an HTTP failure.
    """
    try:
        response = client.get(url, timeout=LIST_TIMEOUT)
    except httpx.TransportError as error:
        raise ProviderUnavailable(
            f"cannot reach llama-swap: {error}"
        ) from error
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        raise ProviderError(f"HTTP error: {error}") from error
    if response.status_code == UNAUTHORIZED:
        raise ProviderUnauthorized("llama-swap refused the key (401)")
    if response.is_error:
        raise error_from_response(response, None)
    return response


def parse_entries(response: httpx.Response) -> list[ServedModel]:
    """
    Build the entries from a successful reply.

    :param httpx.Response response: The `/v1/models` reply.
    :returns: The entries.
    :rtype: list[ServedModel]
    :raises ProviderError: If the body is not a model list.
    """
    return [to_served_model(item) for item in read_list(response, "data")]


def to_served_model(entry: object) -> ServedModel:
    """
    Build one `ServedModel`, tolerating missing and extra fields.

    :param object entry: One element of `data`.
    :returns: The model.
    :rtype: ServedModel
    :raises ProviderError: If the entry is not an object, or has no text
        `id`, or a blank one.
    """
    if not isinstance(entry, Mapping):
        raise ProviderError("llama-swap entry is not an object")
    model_id = read_text(entry, "id")
    if not model_id.strip():
        raise ProviderError("llama-swap entry has a blank 'id'")
    return ServedModel(
        id=model_id,
        capabilities=read_capabilities(entry.get("capabilities")),
        context_length=read_context_length(entry.get("context_length")),
    )


def read_capabilities(value: object) -> frozenset[str]:
    """
    Keep the capability names set to true.

    :param object value: The `capabilities` field, if any.
    :returns: The names; empty if the field is missing or not an object.
    :rtype: frozenset[str]
    """
    if not isinstance(value, Mapping):
        return frozenset()
    return frozenset(
        name
        for name, enabled in value.items()
        if enabled is True and isinstance(name, str)
    )


def read_context_length(value: object) -> int | None:
    """
    Read the advertised context window.

    :param object value: The `context_length` field, if any.
    :returns: A positive length, or None if missing or not one.
    :rtype: int | None
    """
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value
