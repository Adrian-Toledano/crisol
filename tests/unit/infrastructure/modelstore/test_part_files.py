"""Unit tests for the helpers the model stores share (`part_files`).

The file is ordered constants, then tests.
"""

import os
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import ModelFileNotFound, SourceUnavailable
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.part_files import (
    open_https_stream,
    remove_model_file,
    require_range_start,
)
from tests.contracts.modelscope_store_support import (
    ModelScopeRig,
    seed_good,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")


def test_a_name_that_is_not_a_plain_file_name_is_not_removed(
    tmp_path: Path,
) -> None:
    """
    A listed file whose name starts with `-` is refused, not deleted.

    :param Path tmp_path: An empty directory used as the models directory.
    :returns: None; a pass means ModelFileNotFound is raised and the file
        is still on disk.
    :rtype: None
    """
    odd = tmp_path / "-x.gguf"
    odd.write_bytes(b"x")
    with pytest.raises(ModelFileNotFound):
        remove_model_file(tmp_path, "-x.gguf")
    assert odd.exists()


def test_a_part_file_is_synced_once_when_it_is_finished(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The part file is flushed to disk once, after the last chunk.

    :param pytest.MonkeyPatch monkeypatch: Spies on `os.fsync`.
    :returns: None; a pass means one fsync call for a download of many
        chunks.
    :rtype: None
    """
    calls: list[int] = []
    real = os.fsync

    def spy(descriptor: int) -> None:
        calls.append(descriptor)
        real(descriptor)

    monkeypatch.setattr(os, "fsync", spy)
    rig = ModelScopeRig(chunk_bytes=64)
    seed_good(rig, SOURCE, bytes(range(256)) * 4)
    list(rig.store.download(SOURCE))
    assert len(calls) == 1


def reply_with_range(declared: str) -> httpx.Response:
    """
    Build a 206 reply that declares a `Content-Range`.

    :param str declared: The header value.
    :returns: The reply.
    :rtype: httpx.Response
    """
    return httpx.Response(206, headers={"content-range": declared})


@pytest.mark.parametrize(
    ("offset", "declared"),
    [(1, "bytes 10-99/100"), (10, "bytes 1-99/100"), (10, "bytes 100-99/1")],
)
def test_a_range_that_starts_elsewhere_is_refused(
    offset: int, declared: str
) -> None:
    """
    The first byte of the reply must be exactly the one asked for.

    :param int offset: The first byte asked for.
    :param str declared: The `Content-Range` the server sent.
    :returns: None; a pass means SourceUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable):
        require_range_start(reply_with_range(declared), offset)


@pytest.mark.parametrize(
    "declared",
    ["bytes 10-99/100", "Bytes 10-99/100", "BYTES 10-99/100"],
)
def test_the_range_unit_is_not_case_sensitive(declared: str) -> None:
    """
    HTTP range units are case-insensitive, so `Bytes` is accepted.

    :param str declared: The `Content-Range` the server sent.
    :returns: None; a pass means no error is raised.
    :rtype: None
    """
    require_range_start(reply_with_range(declared), 10)


LOOPBACK_HTTP_URLS = (
    "http://127.0.0.1:9/f",
    "http://localhost:9/f",
    "http://[::1]:9/f",
)


def redirecting_client(
    first: str, location: str, seen: list[httpx.Request]
) -> httpx.Client:
    """
    Build a client whose `first` URL redirects to `location`.

    :param str first: The first URL, which answers 302.
    :param str location: Where the 302 points; it answers 200.
    :param list[httpx.Request] seen: Gets every request, in order.
    :returns: The client.
    :rtype: httpx.Client
    """

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == first:
            return httpx.Response(302, headers={"location": location})
        return httpx.Response(200, content=b"ok")

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize("target", LOOPBACK_HTTP_URLS)
def test_a_remote_url_cannot_redirect_to_loopback_http(target: str) -> None:
    """
    A remote https first URL may not bounce the download to this machine.

    :param str target: A loopback http URL.
    :returns: None; a pass means SourceUnavailable is raised and only the
        first request was sent.
    :rtype: None
    """
    first = "https://example.com/f"
    seen: list[httpx.Request] = []
    client = redirecting_client(first, target, seen)
    opened = open_https_stream(client, first, {})
    with pytest.raises(SourceUnavailable, match="https"), opened:
        pass
    assert len(seen) == 1


@pytest.mark.parametrize("target", LOOPBACK_HTTP_URLS)
def test_a_loopback_url_may_redirect_to_loopback_http(target: str) -> None:
    """
    A loopback first URL may hop to loopback http, as a local test server.

    :param str target: A loopback http URL.
    :returns: None; a pass means the final reply is 200.
    :rtype: None
    """
    first = "http://127.0.0.1:8/f"
    seen: list[httpx.Request] = []
    client = redirecting_client(first, target, seen)
    with open_https_stream(client, first, {}) as response:
        assert response.status_code == 200
    assert len(seen) == 2
