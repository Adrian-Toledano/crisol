"""Tests for a 3xx reply that has no `Location` header.

A mock transport plays the server; nothing touches the network.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import SourceUnavailable
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from crisol.infrastructure.modelstore.hub_store import get_head
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")
BASE_URL = "https://hub.test"
THREE_XX_CODES = (300, 302, 304)
Read = Callable[[httpx.Client], bytes]


def http_read(client: httpx.Client) -> bytes:
    """
    Read a head through the `http` store.

    :param httpx.Client client: The client.
    :returns: The bytes read.
    :rtype: bytes
    """
    store = HttpModelStore(
        directory=Path("unused"), base_url=BASE_URL, client=client
    )
    return store.read_head(SOURCE, 16)


def modelscope_read(client: httpx.Client) -> bytes:
    """
    Read a head through the ModelScope store.

    :param httpx.Client client: The client.
    :returns: The bytes read.
    :rtype: bytes
    """
    store = ModelScopeModelStore(Path("unused"), BASE_URL, client=client)
    return store.read_head(SOURCE, 16)


def hub_read(client: httpx.Client) -> bytes:
    """
    Read a head through the hub's ranged read.

    :param httpx.Client client: The client.
    :returns: The bytes read.
    :rtype: bytes
    """
    return get_head(client, None, f"{BASE_URL}/f", 16)


READERS = (http_read, modelscope_read, hub_read)


@pytest.mark.parametrize("read", READERS)
@pytest.mark.parametrize("status", THREE_XX_CODES)
def test_a_3xx_without_a_location_is_a_source_error(
    read: Read, status: int
) -> None:
    """
    A 3xx reply with no `Location` cannot be followed.

    :param Read read: The entry point under test.
    :param int status: The 3xx status.
    :returns: None; a pass means SourceUnavailable with the exact
        message, not a KeyError.
    :rtype: None
    """

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    message = (
        f"the server answered HTTP {status} without a Location to follow"
    )
    with pytest.raises(SourceUnavailable) as raised:
        read(client)
    assert str(raised.value) == message


@pytest.mark.parametrize("read", READERS)
def test_a_3xx_with_a_location_is_still_followed(read: Read) -> None:
    """
    A redirect that has a `Location` is followed to the final reply.

    :param Read read: The entry point under test.
    :returns: None; a pass means the bytes of the final reply.
    :rtype: None
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cdn":
            return httpx.Response(200, content=b"abcdefgh" * 4)
        return httpx.Response(302, headers={"location": f"{BASE_URL}/cdn"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert read(client) == b"abcdefgh" * 2
