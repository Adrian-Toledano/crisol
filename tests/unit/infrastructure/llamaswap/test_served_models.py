"""Tests for `read_served_models`: the `/v1/models` entries.

respx plays llama-swap with the response recorded from a real v280 server
(tests/fixtures/llamaswap_models.json). No network is used.

The file is ordered constants, functions, then tests.
"""

import json
from pathlib import Path

import httpx
import pytest
import respx

from crisol.domain.errors import (
    ProviderError,
    ProviderUnauthorized,
    ProviderUnavailable,
)
from crisol.domain.models import ServedModel
from crisol.infrastructure.llamaswap.served_models import (
    read_served_models,
)

FIXTURE = Path(__file__).parents[3] / "fixtures" / "llamaswap_models.json"
ROOT = "http://stub.test:8080"
URL = f"{ROOT}/v1/models"


def recorded() -> dict[str, object]:
    """
    Load the recorded `/v1/models` body.

    :returns: The decoded JSON.
    :rtype: dict[str, object]
    """
    body: dict[str, object] = json.loads(FIXTURE.read_text())
    return body


def read(base_url: str = f"{ROOT}/v1") -> list[ServedModel]:
    """
    Read the entries through a client that ignores the environment.

    :param str base_url: The base URL to pass.
    :returns: The entries.
    :rtype: list[ServedModel]
    """
    with httpx.Client(trust_env=False) as client:
        return read_served_models(base_url, client)


@respx.mock
def test_recorded_entry_with_capabilities_is_read() -> None:
    """
    Read the recorded entry that advertises function calling.

    :returns: None. A pass means id, capabilities and context length are
        taken from it.
    :rtype: None
    """
    respx.get(URL).respond(json=recorded())
    entry = read()[0]
    assert entry == ServedModel(
        id="qwen3-8b-q4_k_m",
        capabilities=frozenset({"function_calling"}),
        context_length=16384,
    )


@respx.mock
def test_recorded_entry_without_capability_fields_is_tolerated() -> None:
    """
    Read the recorded entry that shows no capability or context fields.

    :returns: None. A pass means it has no capabilities and no length.
    :rtype: None
    """
    respx.get(URL).respond(json=recorded())
    entry = read()[1]
    assert entry == ServedModel(
        id="code-moe", capabilities=frozenset(), context_length=None
    )


@respx.mock
def test_entries_keep_the_server_order() -> None:
    """
    List the entries in the order the server sent them.

    :returns: None. A pass means the ids match the fixture order.
    :rtype: None
    """
    respx.get(URL).respond(json=recorded())
    assert [m.id for m in read()] == ["qwen3-8b-q4_k_m", "code-moe"]


@respx.mock
def test_false_capabilities_and_odd_values_are_ignored() -> None:
    """
    Skip capabilities set to false and a context length of the wrong type.

    :returns: None. A pass means only true capabilities are kept and a
        bad length becomes None.
    :rtype: None
    """
    entry = {
        "id": "m",
        "capabilities": {"function_calling": False, "vision": True},
        "context_length": "big",
    }
    respx.get(URL).respond(json={"data": [entry]})
    assert read() == [ServedModel("m", frozenset({"vision"}), None)]


@respx.mock
@pytest.mark.parametrize(
    "base_url",
    [f"{ROOT}", f"{ROOT}/", f"{ROOT}/v1", f"{ROOT}/v1/"],
)
def test_base_url_gets_exactly_one_v1(base_url: str) -> None:
    """
    Ask `<root>/v1/models` whatever the shape of the base URL.

    :param str base_url: The URL given.
    :returns: None. A pass means the one route was called once.
    :rtype: None
    """
    route = respx.get(URL).respond(json={"data": []})
    assert read(base_url) == []
    assert route.call_count == 1


@respx.mock
def test_server_error_is_a_provider_error() -> None:
    """
    Turn a 500 into a clear error.

    :returns: None. A pass means ProviderError names the status.
    :rtype: None
    """
    respx.get(URL).respond(500, text="boom")
    with pytest.raises(ProviderError, match="500"):
        read()


@respx.mock
def test_401_is_provider_unauthorized() -> None:
    """
    Turn a 401 into the error that names a key problem.

    :returns: None. A pass means ProviderUnauthorized is raised, and it is
        still a ProviderError.
    :rtype: None
    """
    respx.get(URL).respond(401, text="no key")
    with pytest.raises(ProviderUnauthorized) as caught:
        read()
    assert isinstance(caught.value, ProviderError)


@respx.mock
def test_unavailable_status_is_provider_unavailable() -> None:
    """
    Turn a 503 into ProviderUnavailable.

    :returns: None. A pass means the narrower error is raised.
    :rtype: None
    """
    respx.get(URL).respond(503)
    with pytest.raises(ProviderUnavailable):
        read()


@respx.mock
@pytest.mark.parametrize(
    "body", [b"not json", b'{"data": 3}', b"[]", b'{"data": [{"x": 1}]}']
)
def test_malformed_body_is_a_provider_error(body: bytes) -> None:
    """
    Reject a body that is not a model list.

    :param bytes body: A bad reply body.
    :returns: None. A pass means ProviderError is raised.
    :rtype: None
    """
    respx.get(URL).respond(200, content=body)
    with pytest.raises(ProviderError):
        read()


@respx.mock
def test_timeout_is_provider_unavailable() -> None:
    """
    Turn a timeout into ProviderUnavailable.

    :returns: None. A pass means the server counts as unreachable.
    :rtype: None
    """
    respx.get(URL).mock(side_effect=httpx.ReadTimeout("slow"))
    with pytest.raises(ProviderUnavailable):
        read()


@respx.mock
def test_connection_refused_is_provider_unavailable() -> None:
    """
    Turn a refused connection into ProviderUnavailable.

    :returns: None. A pass means the server counts as unreachable.
    :rtype: None
    """
    respx.get(URL).mock(side_effect=httpx.ConnectError("refused"))
    with pytest.raises(ProviderUnavailable):
        read()


@respx.mock
@pytest.mark.parametrize("enabled", [1, "true", "yes", None, 0])
def test_only_a_json_true_counts_as_a_capability(enabled: object) -> None:
    """
    Offer a capability whose value is not the boolean true.

    :param object enabled: A truthy or falsy value that is not `true`.
    :returns: None. A pass means the capability is not kept.
    :rtype: None
    """
    entry = {"id": "m", "capabilities": {"function_calling": enabled}}
    respx.get(URL).respond(json={"data": [entry]})
    assert read()[0].capabilities == frozenset()


@respx.mock
@pytest.mark.parametrize("length", [0, -5, True, False, 1.5, None, "8192"])
def test_a_context_length_that_is_not_a_positive_int_is_none(
    length: object,
) -> None:
    """
    Offer a context length that is zero, negative, a bool or not an int.

    :param object length: The advertised value.
    :returns: None. A pass means the length is None.
    :rtype: None
    """
    entry = {"id": "m", "context_length": length}
    respx.get(URL).respond(json={"data": [entry]})
    assert read()[0].context_length is None


@respx.mock
def test_a_positive_context_length_is_kept() -> None:
    """
    Offer a context length of 1.

    :returns: None. A pass means the smallest positive value is kept.
    :rtype: None
    """
    respx.get(URL).respond(json={"data": [{"id": "m", "context_length": 1}]})
    assert read()[0].context_length == 1


@respx.mock
@pytest.mark.parametrize("blank", ["", " ", "  ", "\t\n"])
def test_a_blank_id_is_a_provider_error(blank: str) -> None:
    """
    Offer an entry whose id is empty or only whitespace.

    :param str blank: The id.
    :returns: None. A pass means ProviderError names the blank id.
    :rtype: None
    """
    respx.get(URL).respond(json={"data": [{"id": blank}]})
    with pytest.raises(ProviderError, match="blank"):
        read()


@respx.mock
@pytest.mark.parametrize("entry", ["m", 3, ["id"], None])
def test_an_entry_that_is_not_an_object_is_a_provider_error(
    entry: object,
) -> None:
    """
    Offer a model list whose element is not an object.

    :param object entry: The element.
    :returns: None. A pass means ProviderError says "not an object",
        never an AssertionError or a TypeError.
    :rtype: None
    """
    respx.get(URL).respond(json={"data": [entry]})
    with pytest.raises(ProviderError, match="not an object"):
        read()
