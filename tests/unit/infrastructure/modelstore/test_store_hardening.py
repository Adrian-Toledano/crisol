"""Tests for the v1.1.1 hardening of the three model stores.

They pin the https check on every redirect hop, the single restart after a
416, the done update coming only after the digest check, and the
ModelScope base URL rule. Nothing touches the network: every client runs
on a mock transport.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import httpx
import pytest

from crisol.domain.errors import ChecksumMismatch, SourceUnavailable
from crisol.domain.model_files import ModelSource, Progress
from crisol.domain.ports import ModelStore
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)
from crisol.infrastructure.modelstore.part_files import (
    next_hop,
    open_https_stream,
)
from tests.contracts.http_model_store_support import (
    BASE_URL,
    CDN_URL,
    HttpStoreRig,
    resolve_url,
)
from tests.contracts.hub_model_store_support import HubStoreRig
from tests.contracts.modelscope_store_support import (
    ModelScopeRig,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
MS_SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")
CONTENT = bytes(range(256)) * 4
TOKEN = "hf_secret_token_value"
STORE_KINDS = ("http", "hub", "modelscope")
Seed = Callable[[ModelSource, bytes], object]


@dataclass(frozen=True, slots=True)
class Case:
    """
    One store with the way to seed it.

    :ivar ModelStore store: The store under test.
    :ivar Path directory: Its models directory.
    :ivar ModelSource source: The source to download.
    :ivar Seed good: Serves bytes with their real digest.
    :ivar Seed corrupt: Serves bytes that declare another digest.
    """

    store: ModelStore
    directory: Path
    source: ModelSource
    good: Seed
    corrupt: Seed


def build_case(kind: str) -> tuple[Case, object]:
    """
    Build the case of one store kind.

    :param str kind: One of `STORE_KINDS`.
    :returns: The case and the rig, which must stay alive.
    :rtype: tuple[Case, object]
    """
    if kind == "http":
        http = HttpStoreRig()
        case = Case(
            http.store,
            http.directory,
            SOURCE,
            http.seed_good,
            http.seed_corrupt,
        )
        return case, http
    if kind == "hub":
        hub = HubStoreRig()
        case = Case(
            hub.store, hub.directory, SOURCE, hub.seed_good, hub.seed_corrupt
        )
        return case, hub
    scope = ModelScopeRig()
    case = Case(
        scope.store,
        scope.directory,
        MS_SOURCE,
        lambda source, content: scope.server.seed_remote(
            source, content, content
        ),
        lambda source, content: scope.server.seed_remote(
            source, content, content + b"x"
        ),
    )
    return case, scope


def drain(
    updates: Iterator[Progress],
) -> tuple[list[Progress], Exception | None]:
    """
    Read a download to its end, keeping what came before a failure.

    :param Iterator[Progress] updates: The iterator from `download`.
    :returns: The updates seen and the failure, or None.
    :rtype: tuple[list[Progress], Exception | None]
    """
    seen: list[Progress] = []
    try:
        for update in updates:
            seen.append(update)
    except (ChecksumMismatch, SourceUnavailable) as error:
        return seen, error
    return seen, None


def redirect_to_http(url: str) -> httpx.Response:
    """
    Build a redirect to a plain http URL.

    :param str url: The http URL.
    :returns: A 302 response.
    :rtype: httpx.Response
    """
    return httpx.Response(302, headers={"location": url})


@pytest.mark.parametrize("kind", STORE_KINDS)
def test_a_finished_file_that_fails_the_check_reports_no_done(
    kind: str,
) -> None:
    """
    A finished file is hashed before it is reported done, and kept.

    :param str kind: The store kind.
    :returns: Nothing. Passes when ChecksumMismatch comes with no update
        before it and the file is still on disk.
    :rtype: None
    """
    case, rig = build_case(kind)
    case.corrupt(case.source, CONTENT)
    final = case.directory / case.source.file
    final.write_bytes(CONTENT)
    seen, error = drain(case.store.download(case.source))
    assert isinstance(error, ChecksumMismatch)
    assert seen == []
    assert final.exists()
    assert rig is not None


@pytest.mark.parametrize("kind", STORE_KINDS)
def test_a_fresh_download_that_fails_the_check_reports_no_done(
    kind: str,
) -> None:
    """
    The last chunk is not reported done before the digest is checked.

    :param str kind: The store kind.
    :returns: Nothing. Passes when ChecksumMismatch is raised and no
        update was done.
    :rtype: None
    """
    case, rig = build_case(kind)
    case.corrupt(case.source, CONTENT)
    seen, error = drain(case.store.download(case.source))
    assert isinstance(error, ChecksumMismatch)
    assert not any(update.done for update in seen)
    assert rig is not None


@pytest.mark.parametrize("kind", STORE_KINDS)
def test_done_is_reported_once_the_file_has_its_final_name(
    kind: str,
) -> None:
    """
    The done update is the last one and the file is in place when it comes.

    :param str kind: The store kind.
    :returns: Nothing. Passes when exactly one update is done, it is last
        and the final file holds the bytes at that moment.
    :rtype: None
    """
    case, rig = build_case(kind)
    case.good(case.source, CONTENT)
    final = case.directory / case.source.file
    done_when_seen: list[bool] = []
    updates: list[Progress] = []
    for update in case.store.download(case.source):
        updates.append(update)
        if update.done:
            done_when_seen.append(final.read_bytes() == CONTENT)
    assert [update.done for update in updates].count(True) == 1
    assert updates[-1].done
    assert done_when_seen == [True]
    assert rig is not None


def test_http_refuses_a_redirect_to_http_on_download() -> None:
    """
    A hop to plain http is never followed, so the file stays on https.

    :returns: Nothing. Passes when SourceUnavailable names https and no
        request used the http scheme.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.router.get(resolve_url(SOURCE)).mock(
        return_value=redirect_to_http(f"http://cdn.test/{SOURCE.file}")
    )
    with pytest.raises(SourceUnavailable, match="https"):
        list(rig.store.download(SOURCE))
    assert {r.url.scheme for r in rig.hub.requests} == {"https"}


def test_http_refuses_a_redirect_to_http_on_read_head() -> None:
    """
    The ranged read follows the same https-only rule.

    :returns: Nothing. Passes when SourceUnavailable is raised and no
        http request was sent.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.router.get(resolve_url(SOURCE)).mock(
        return_value=redirect_to_http(f"http://cdn.test/{SOURCE.file}")
    )
    with pytest.raises(SourceUnavailable, match="https"):
        rig.store.read_head(SOURCE, 16)
    assert {r.url.scheme for r in rig.hub.requests} == {"https"}


def test_http_does_not_send_the_token_to_another_host() -> None:
    """
    The bearer token stays with the hub and is not sent to the CDN.

    :returns: Nothing. Passes when the hub request carries the token and
        the CDN request does not.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    store = HttpModelStore(
        rig.directory,
        base_url=BASE_URL,
        token=TOKEN,
        client=rig.hub.client(),
    )
    list(store.download(SOURCE))
    by_host = {
        r.url.host: r.headers.get("authorization") for r in rig.hub.requests
    }
    assert by_host["hub.test"] == f"Bearer {TOKEN}"
    assert by_host["cdn.test"] is None


def test_hub_read_head_refuses_a_redirect_to_http() -> None:
    """
    The hub store's ranged read refuses a hop to plain http.

    :returns: Nothing. Passes when SourceUnavailable is raised and no
        http request was sent.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return redirect_to_http("http://cdn.test/file")

    store = HubModelStore(
        rig.directory,
        hub_loader=lambda: rig.library,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(SourceUnavailable, match="https"):
        store.read_head(SOURCE, 16)
    assert {r.url.scheme for r in seen} == {"https"}


def ranged_416(rig: HttpStoreRig, always: bool) -> None:
    """
    Make the CDN answer 416 to a ranged request, or to every request.

    :param HttpStoreRig rig: The rig.
    :param bool always: True answers 416 even without a `Range`.
    :returns: Nothing.
    :rtype: None
    """
    serve = rig.hub.serve(CONTENT)

    def handler(request: httpx.Request) -> httpx.Response:
        if always or request.headers.get("range"):
            return httpx.Response(416)
        return serve(request)

    rig.hub.router.get(f"{CDN_URL}/{SOURCE.file}").mock(side_effect=handler)


def test_http_a_416_restarts_from_zero_once() -> None:
    """
    A 416 for the part file's offset drops the part and asks again.

    :returns: Nothing. Passes when the CDN saw `bytes=100-` then no range
        and the file equals the bytes.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    (rig.directory / f"{SOURCE.file}.part").write_bytes(CONTENT[:100])
    ranged_416(rig, always=False)
    list(rig.store.download(SOURCE))
    cdn = [r for r in rig.hub.requests if r.url.host == "cdn.test"]
    assert [r.headers.get("range") for r in cdn] == ["bytes=100-", None]
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_http_a_second_416_is_unavailable_and_does_not_loop() -> None:
    """
    A server that answers 416 even from zero is not asked a third time.

    :returns: Nothing. Passes when SourceUnavailable names 416 after
        exactly two CDN requests.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    (rig.directory / f"{SOURCE.file}.part").write_bytes(CONTENT[:100])
    ranged_416(rig, always=True)
    with pytest.raises(SourceUnavailable, match="416"):
        list(rig.store.download(SOURCE))
    cdn = [r for r in rig.hub.requests if r.url.host == "cdn.test"]
    assert len(cdn) == 2


@pytest.mark.parametrize(
    "url", ["http://modelscope.cn", "ftp://modelscope.cn", "modelscope.cn"]
)
def test_modelscope_refuses_a_base_url_that_is_not_https(url: str) -> None:
    """
    The store never talks plain http to a remote host.

    :param str url: A base URL that is not https.
    :returns: Nothing. Passes when the constructor raises ValueError
        naming https.
    :rtype: None
    """
    with pytest.raises(ValueError, match="https"):
        ModelScopeModelStore(Path("unused"), base_url=url)


@pytest.mark.parametrize(
    "url",
    ["https://modelscope.cn", "http://localhost:8000", "http://127.0.0.1"],
)
def test_modelscope_accepts_https_and_loopback_base_urls(url: str) -> None:
    """
    An https URL, or http to this machine, builds the store.

    :param str url: A valid base URL.
    :returns: Nothing. Passes when no error is raised.
    :rtype: None
    """
    ModelScopeModelStore(Path("unused"), base_url=url)


def recording_client(
    seen: list[httpx.Request],
) -> httpx.Client:
    """
    Build a client that records requests and answers 200.

    :param list[httpx.Request] seen: Gets every request, in order.
    :returns: The client.
    :rtype: httpx.Client
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=CONTENT)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_http_store_refuses_a_remote_http_first_url() -> None:
    """
    A remote http base URL sends nothing, so the token never leaves.

    :returns: Nothing. Passes when SourceUnavailable names https and no
        request was sent.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    store = HttpModelStore(
        Path("unused"),
        base_url="http://example.com",
        token=TOKEN,
        client=recording_client(seen),
    )
    with pytest.raises(SourceUnavailable, match="https"):
        store.read_head(SOURCE, 16)
    assert seen == []


def test_hub_store_refuses_a_remote_http_first_url() -> None:
    """
    A hub library URL on remote http is refused before any request.

    :returns: Nothing. Passes when SourceUnavailable names https and no
        request was sent.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    library = SimpleNamespace(hf_hub_url=lambda **_: "http://example.com/f")
    store = HubModelStore(
        Path("unused"),
        token=TOKEN,
        hub_loader=lambda: cast(ModuleType, library),
        client=recording_client(seen),
    )
    with pytest.raises(SourceUnavailable, match="https"):
        store.read_head(SOURCE, 16)
    assert seen == []


def test_open_https_stream_refuses_a_remote_http_first_url() -> None:
    """
    The shared opener, used by the ModelScope store, checks the first URL.

    :returns: Nothing. Passes when SourceUnavailable names https and no
        request was sent.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    client = recording_client(seen)
    opened = open_https_stream(client, "http://example.com/f", {})
    with pytest.raises(SourceUnavailable, match="https"), opened:
        pass
    assert seen == []


def test_open_https_stream_allows_a_loopback_http_first_url() -> None:
    """
    A first URL on http to this machine is still served.

    :returns: Nothing. Passes when the reply is 200 and one request went.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    client = recording_client(seen)
    with open_https_stream(client, "http://127.0.0.1:9/f", {}) as response:
        assert response.status_code == 200
    assert len(seen) == 1


def hub_rig_with_endpoint(endpoint: str | None) -> HubStoreRig:
    """
    Build a hub rig whose library cached `endpoint` at import time.

    :param str | None endpoint: The library's `constants.ENDPOINT`, or
        None for a library that has no such constant.
    :returns: A rig with a token and one good file seeded.
    :rtype: HubStoreRig
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_good(SOURCE, CONTENT)
    if endpoint is not None:
        library: Any = rig.library
        library.constants = SimpleNamespace(ENDPOINT=endpoint)
    return rig


CACHED_ENDPOINTS = (
    (None, TOKEN),
    ("https://huggingface.co", TOKEN),
    ("https://hub.huggingface.co", TOKEN),
    ("https://hf-mirror.test", False),
    ("http://huggingface.co", False),
)


@pytest.mark.parametrize(("endpoint", "expected"), CACHED_ENDPOINTS)
def test_hub_store_sends_the_token_only_to_the_cached_hf_endpoint(
    endpoint: str | None, expected: str | bool
) -> None:
    """
    The library keeps the endpoint it read at import; the token follows it.

    Another endpoint gets `False`, not None: for the library None means
    the ambient `HF_TOKEN` or a cached login.

    :param str | None endpoint: What the library cached.
    :param str | bool expected: The token the library calls must get.
    :returns: Nothing. Passes when inspect, licence and download hand the
        library the expected token.
    :rtype: None
    """
    rig = hub_rig_with_endpoint(endpoint)
    rig.library.licences[SOURCE.repo] = "mit"
    rig.store.inspect(SOURCE)
    rig.store.licence(SOURCE)
    list(rig.store.download(SOURCE))
    assert set(rig.library.tokens) == {expected}


BAD_LOCATION = "https://[::1/"


def malformed_redirect_client() -> httpx.Client:
    """
    Build a client whose every answer redirects to a malformed URL.

    :returns: The client; `Location` is an unclosed IPv6 literal, which
        makes `httpx.URL.join` raise `httpx.InvalidURL`.
    :rtype: httpx.Client
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": BAD_LOCATION})

    return httpx.Client(transport=httpx.MockTransport(handler))


def malformed_redirect_stores() -> dict[str, ModelStore]:
    """
    Build one store per kind over a client with a malformed redirect.

    :returns: The stores by kind.
    :rtype: dict[str, ModelStore]
    """
    hub_rig = HubStoreRig()
    return {
        "http": HttpModelStore(
            Path("unused"),
            base_url=BASE_URL,
            client=malformed_redirect_client(),
        ),
        "hub": HubModelStore(
            hub_rig.directory,
            hub_loader=lambda: hub_rig.library,
            client=malformed_redirect_client(),
        ),
        "modelscope": ModelScopeModelStore(
            Path("unused"),
            BASE_URL,
            client=malformed_redirect_client(),
        ),
    }


@pytest.mark.parametrize("kind", STORE_KINDS)
def test_a_malformed_redirect_location_is_a_source_error(kind: str) -> None:
    """
    A `Location` httpx cannot parse is refused, not raised raw.

    :param str kind: The store kind.
    :returns: Nothing. Passes when the ranged read raises
        SourceUnavailable and not a raw httpx error.
    :rtype: None
    """
    store = malformed_redirect_stores()[kind]
    with pytest.raises(SourceUnavailable):
        store.read_head(SOURCE, 16)


def test_next_hop_refuses_a_location_that_cannot_be_joined() -> None:
    """
    The hop check alone turns `httpx.InvalidURL` into a refusal.

    The client already rejects such a `Location` before `next_hop` runs;
    this pins the second line of defence.

    :returns: Nothing. Passes when SourceUnavailable names https.
    :rtype: None
    """
    response = httpx.Response(
        302,
        headers={"location": BAD_LOCATION},
        request=httpx.Request("GET", "https://hub.test/f"),
    )
    with pytest.raises(SourceUnavailable, match="https"):
        next_hop(response, False)
