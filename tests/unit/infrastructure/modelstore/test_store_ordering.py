"""Tests for the order of steps inside the model stores.

They pin that the digest is checked before the rename, that a Location the
URL parser rejects is refused like a plain http hop, that an endless
redirect chain is cut at the limit, and that a failed restart after a 416
leaves no part file. Nothing touches the network: every client runs on a
mock transport.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import ChecksumMismatch, SourceUnavailable
from crisol.domain.model_files import ModelSource
from crisol.domain.ports import ModelStore
from crisol.infrastructure.modelstore import http_store, modelscope_store
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)
from tests.contracts.http_model_store_support import (
    CDN_URL,
    HttpStoreRig,
)
from tests.contracts.hub_model_store_support import HubStoreRig
from tests.contracts.modelscope_store_support import (
    ModelScopeRig,
    seed_corrupt,
    seed_good,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
MS_SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")
CONTENT = bytes(range(256)) * 4
BASE_URL = "https://ms.test"
BAD_HOST = "http://[bad"
BAD_PORT = "https://host:notaport/x"
REQUEST_BUDGET = 12
NOT_HTTPS_TEXT = (
    "the server redirected to a URL that is not https; only https hops "
    "are followed"
)
Build = Callable[[httpx.MockTransport], ModelStore]


def build_http(transport: httpx.MockTransport) -> ModelStore:
    """
    Build an HttpModelStore over a transport.

    :param httpx.MockTransport transport: The fake server.
    :returns: The store.
    :rtype: ModelStore
    """
    client = httpx.Client(transport=transport)
    return HttpModelStore(Path("unused"), BASE_URL, client=client)


def build_modelscope(transport: httpx.MockTransport) -> ModelStore:
    """
    Build a ModelScopeModelStore over a transport.

    :param httpx.MockTransport transport: The fake server.
    :returns: The store.
    :rtype: ModelStore
    """
    client = httpx.Client(transport=transport)
    return ModelScopeModelStore(Path("unused"), BASE_URL, client=client)


def build_hub(transport: httpx.MockTransport) -> ModelStore:
    """
    Build a HubModelStore whose file URLs come from a fake library.

    :param httpx.MockTransport transport: The fake server.
    :returns: The store.
    :rtype: ModelStore
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    return HubModelStore(
        rig.directory,
        hub_loader=lambda: rig.library,
        client=httpx.Client(transport=transport),
    )


def location_transport(location: str) -> httpx.MockTransport:
    """
    Build a server that redirects every request to one Location.

    :param str location: The raw Location header.
    :returns: The transport.
    :rtype: httpx.MockTransport
    """

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": location})

    return httpx.MockTransport(handler)


def bounded_endless_transport(
    seen: list[httpx.Request],
) -> httpx.MockTransport:
    """
    Build a server that redirects forever but fails the test after a budget.

    :param list[httpx.Request] seen: Gets every request, in order.
    :returns: The transport.
    :rtype: httpx.MockTransport
    :raises AssertionError: From the handler, after `REQUEST_BUDGET`
        requests, so a store without a limit fails instead of hanging.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) > REQUEST_BUDGET:
            raise AssertionError("the store followed redirects past the limit")
        location = f"{BASE_URL}/hop/{len(seen)}"
        return httpx.Response(302, headers={"location": location})

    return httpx.MockTransport(handler)


def forbid_replace(
    monkeypatch: pytest.MonkeyPatch, calls: list[tuple[Path, Path]]
) -> None:
    """
    Replace `replace_file` in both HTTP stores with a recorder.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :param list[tuple[Path, Path]] calls: Gets every (part, final) call.
    :returns: Nothing.
    :rtype: None
    """

    def recorder(part: Path, final: Path) -> None:
        calls.append((part, final))
        part.replace(final)

    monkeypatch.setattr(http_store, "replace_file", recorder)
    monkeypatch.setattr(modelscope_store, "replace_file", recorder)


def test_http_checks_the_digest_before_the_rename(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A mismatch is found while the bytes still have the part name.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means ChecksumMismatch, no rename call and no
        file under the final name.
    :rtype: None
    """
    calls: list[tuple[Path, Path]] = []
    forbid_replace(monkeypatch, calls)
    rig = HttpStoreRig()
    rig.seed_corrupt(SOURCE, CONTENT)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert calls == []
    assert not (rig.directory / SOURCE.file).exists()


def test_modelscope_checks_the_digest_before_the_rename(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The same order holds for ModelScope.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means ChecksumMismatch, no rename call and no
        file under the final name.
    :rtype: None
    """
    calls: list[tuple[Path, Path]] = []
    forbid_replace(monkeypatch, calls)
    rig = ModelScopeRig()
    seed_corrupt(rig, MS_SOURCE, CONTENT)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(MS_SOURCE))
    assert calls == []
    assert not (rig.directory / MS_SOURCE.file).exists()


def test_hub_leaves_no_file_after_a_mismatch() -> None:
    """
    The hub store has no rename step; a failed check leaves nothing listed.

    :returns: None; a pass means ChecksumMismatch and no final file.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_corrupt(SOURCE, CONTENT)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert not (rig.directory / SOURCE.file).exists()


@pytest.mark.parametrize("build", [build_http, build_modelscope, build_hub])
def test_a_location_with_a_bad_host_is_not_https(build: Build) -> None:
    """
    A Location whose host does not parse is refused with the not-https text.

    :param Build build: Builds the store under test.
    :returns: None; a pass means SourceUnavailable with the exact text.
    :rtype: None
    """
    store = build(location_transport(BAD_HOST))
    with pytest.raises(SourceUnavailable) as raised:
        store.read_head(SOURCE, 16)
    assert str(raised.value) == NOT_HTTPS_TEXT


@pytest.mark.parametrize("build", [build_http, build_modelscope, build_hub])
def test_a_location_with_a_bad_port_is_unavailable(build: Build) -> None:
    """
    httpx rejects the port before the store sees it; the store still ends
    in SourceUnavailable and not in a raw httpx error.

    :param Build build: Builds the store under test.
    :returns: None; a pass means SourceUnavailable is raised.
    :rtype: None
    """
    store = build(location_transport(BAD_PORT))
    with pytest.raises(SourceUnavailable):
        store.read_head(SOURCE, 16)


@pytest.mark.parametrize("build", [build_http, build_modelscope, build_hub])
def test_an_endless_redirect_chain_is_cut_before_the_budget(
    build: Build,
) -> None:
    """
    The limit ends the chain; the server fails the test if it is dropped.

    :param Build build: Builds the store under test.
    :returns: None; a pass means SourceUnavailable "too many times" within
        the request budget.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    store = build(bounded_endless_transport(seen))
    with pytest.raises(SourceUnavailable, match="too many times"):
        store.read_head(SOURCE, 16)
    assert len(seen) <= REQUEST_BUDGET


def test_http_a_failed_restart_after_a_416_leaves_no_part_file() -> None:
    """
    When the restart from zero also fails, nothing is kept on disk.

    :returns: None; a pass means SourceUnavailable and no part file.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part = rig.directory / f"{SOURCE.file}.part"
    part.write_bytes(CONTENT[:100])
    rig.hub.router.get(f"{CDN_URL}/{SOURCE.file}").mock(
        return_value=httpx.Response(416)
    )
    with pytest.raises(SourceUnavailable, match="416"):
        list(rig.store.download(SOURCE))
    assert not part.exists()


def test_modelscope_a_failed_restart_after_a_416_leaves_no_part_file() -> None:
    """
    The same holds for ModelScope.

    :returns: None; a pass means SourceUnavailable and no part file.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, MS_SOURCE, CONTENT)
    rig.server.cdn_status = 416
    part = rig.directory / f"{MS_SOURCE.file}.part"
    part.write_bytes(CONTENT[:100])
    with pytest.raises(SourceUnavailable, match="416"):
        list(rig.store.download(MS_SOURCE))
    assert not part.exists()
