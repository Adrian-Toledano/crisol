"""Tests for how ModelScopeModelStore walks redirects and restarts a part.

A mock transport plays the server; nothing touches the network.

The file is ordered constants, functions, then tests.
"""

import re
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import SourceUnavailable
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)
from tests.contracts.modelscope_store_support import (
    ModelScopeRig,
    seed_good,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")
CONTENT = bytes(range(256)) * 4
BASE_URL = "https://ms.test"
HOP_PATH = re.compile(r"/hop/(\d+)")
MAX_REDIRECTS = 10


def chain_store(
    redirects: int | None, seen: list[httpx.Request]
) -> ModelScopeModelStore:
    """
    Build a store whose server redirects a fixed number of times.

    :param int | None redirects: How many redirects come before the 200,
        or None for a chain that never ends.
    :param list[httpx.Request] seen: Gets every request, in order.
    :returns: The store.
    :rtype: ModelScopeModelStore
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        match = HOP_PATH.fullmatch(request.url.path)
        number = int(match.group(1)) if match else 0
        if redirects is not None and number >= redirects:
            return httpx.Response(200, content=CONTENT)
        location = f"{BASE_URL}/hop/{number + 1}"
        return httpx.Response(302, headers={"location": location})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    return ModelScopeModelStore(Path("unused"), BASE_URL, client=client)


def test_an_endless_chain_stops_after_the_redirect_limit() -> None:
    """
    A server that redirects forever is cut off, not followed for ever.

    :returns: None; a pass means SourceUnavailable says "too many times"
        after the first request plus exactly the limit of followed hops.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    store = chain_store(None, seen)
    with pytest.raises(SourceUnavailable, match="too many times"):
        store.read_head(SOURCE, 16)
    assert len(seen) == MAX_REDIRECTS + 1


def test_a_chain_of_exactly_the_limit_is_followed() -> None:
    """
    Ten redirects ending in a 200 still deliver the bytes.

    :returns: None; a pass means the first bytes arrive.
    :rtype: None
    """
    store = chain_store(MAX_REDIRECTS, [])
    assert store.read_head(SOURCE, 16) == CONTENT[:16]


def test_a_chain_one_over_the_limit_is_refused() -> None:
    """
    Eleven redirects are one too many.

    :returns: None; a pass means SourceUnavailable is raised.
    :rtype: None
    """
    store = chain_store(MAX_REDIRECTS + 1, [])
    with pytest.raises(SourceUnavailable, match="too many times"):
        store.read_head(SOURCE, 16)


def test_a_relative_location_stays_on_the_current_host() -> None:
    """
    `Location: /cdn/path?sig=1` is resolved against the host that sent it.

    :returns: None; a pass means the second request has the same host,
        the path and the query, and the bytes arrive.
    :rtype: None
    """
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path == "/cdn/path":
            return httpx.Response(200, content=CONTENT)
        return httpx.Response(302, headers={"location": "/cdn/path?sig=1"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    store = ModelScopeModelStore(Path("unused"), BASE_URL, client=client)
    assert store.read_head(SOURCE, 16) == CONTENT[:16]
    assert (seen[1].url.host, seen[1].url.path) == ("ms.test", "/cdn/path")
    assert seen[1].url.params["sig"] == "1"


def test_a_restart_after_a_416_leaves_no_stale_tail() -> None:
    """
    The part file is rewritten from zero, so old bytes do not remain.

    :returns: None; a pass means a body cut at 300 bytes leaves a part
        file of 300 bytes, not the 900 bytes it held before.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.range_status = 416
    rig.server.truncate_to = 300
    part = rig.directory / f"{SOURCE.file}.part"
    part.write_bytes(b"\xff" * 900)
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    assert part.read_bytes() == CONTENT[:300]
