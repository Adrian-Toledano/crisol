"""Tests for the redirect walk and the body length check of part files.

A mock transport plays the server; nothing touches the network.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import SourceUnavailable
from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore.part_files import (
    open_https_stream,
    write_chunks,
)
from tests.contracts.http_model_store_support import (
    CDN_URL,
    HttpStoreRig,
)
from tests.contracts.modelscope_store_support import (
    ModelScopeRig,
    seed_good,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")
CONTENT = bytes(range(256)) * 4
LOOPBACK_FIRST = "http://127.0.0.1:8/f"
REMOTE_FIRST = "https://example.com/f"
REDIRECT_CODES = (301, 302, 303, 307, 308)
REFUSED_TARGETS = (
    "http://example.com/x",
    "ftp://example.com/x",
)
SHA = "0" * 64


def serving(
    first: str, status: int, location: str, seen: list[httpx.Request]
) -> httpx.Client:
    """
    Build a client whose `first` URL answers `status` with a location.

    :param str first: The first URL.
    :param int status: The status of the first answer.
    :param str location: The `Location` header of the first answer.
    :param list[httpx.Request] seen: Gets every request, in order.
    :returns: The client; every other URL answers 200.
    :rtype: httpx.Client
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == first:
            return httpx.Response(status, headers={"location": location})
        return httpx.Response(200, content=b"ok")

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("target", REFUSED_TARGETS)
def test_a_loopback_url_cannot_hop_to_a_bad_url(target: str) -> None:
    """
    A loopback first URL is trusted for http, but not for a remote http
    host, another scheme or a port that is not a number.

    :param str target: The hop target.
    :returns: None; a pass means SourceUnavailable is raised and only the
        first request was sent.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    client = serving(LOOPBACK_FIRST, 302, target, seen)
    opened = open_https_stream(client, LOOPBACK_FIRST, {})
    with pytest.raises(SourceUnavailable, match="https"), opened:
        pass
    assert len(seen) == 1


@pytest.mark.parametrize("status", REDIRECT_CODES)
def test_every_redirect_status_is_followed(status: int) -> None:
    """
    301, 302, 303, 307 and 308 with a `Location` are all followed.

    :param int status: The redirect status.
    :returns: None; a pass means the final reply is 200 after two requests.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    target = "https://example.com/next"
    client = serving(REMOTE_FIRST, status, target, seen)
    with open_https_stream(client, REMOTE_FIRST, {}) as response:
        assert response.status_code == 200
    assert len(seen) == 2


@pytest.mark.parametrize("status", REDIRECT_CODES)
def test_the_rules_apply_to_every_redirect_status(status: int) -> None:
    """
    A redirect to plain http is refused whatever its status.

    :param int status: The redirect status.
    :returns: None; a pass means SourceUnavailable and one request.
    :rtype: None
    """
    seen: list[httpx.Request] = []
    client = serving(REMOTE_FIRST, status, "http://example.com/x", seen)
    opened = open_https_stream(client, REMOTE_FIRST, {})
    with pytest.raises(SourceUnavailable, match="https"), opened:
        pass
    assert len(seen) == 1


def remote_of(size: int) -> RemoteFile:
    """
    Build a remote file of a declared size.

    :param int size: The declared size.
    :returns: The file.
    :rtype: RemoteFile
    """
    return RemoteFile(SOURCE, size, SHA)


def test_a_body_one_byte_short_is_unavailable_and_kept(
    tmp_path: Path,
) -> None:
    """
    A body that ends at total-1 raises, and the part stays for a resume.

    :param Path tmp_path: A directory for the part file.
    :returns: None; a pass means SourceUnavailable and the part holds the
        bytes received.
    :rtype: None
    """
    part = tmp_path / "x.part"
    body = [CONTENT[:500], CONTENT[500 : len(CONTENT) - 1]]
    updates = write_chunks(remote_of(len(CONTENT)), part, 0, body)
    with pytest.raises(SourceUnavailable):
        list(updates)
    assert part.read_bytes() == CONTENT[:-1]


def test_an_http_store_body_one_byte_short_keeps_the_part() -> None:
    """
    The HTTP store treats a body of total-1 bytes as a dropped connection.

    :returns: None; a pass means SourceUnavailable and a kept part file.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    cdn = f"{CDN_URL}/{SOURCE.file}"
    short = httpx.Response(200, content=CONTENT[:-1])
    rig.hub.router.get(cdn).mock(return_value=short)
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    part = rig.directory / f"{SOURCE.file}.part"
    assert part.read_bytes() == CONTENT[:-1]


def test_a_modelscope_body_one_byte_short_keeps_the_part() -> None:
    """
    The ModelScope store treats a body of total-1 bytes the same way.

    :returns: None; a pass means SourceUnavailable and a kept part file.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.truncate_to = len(CONTENT) - 1
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    part = rig.directory / f"{SOURCE.file}.part"
    assert part.read_bytes() == CONTENT[:-1]
