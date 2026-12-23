"""Tests for the read side of HttpModelStore that mutation testing asked for.

They pin construction, redirects, error text and `read_prefix` reading.
Nothing touches the network: every client runs on a mock transport.

The file is ordered constants, then tests.
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import ModelStoreError, SourceUnavailable
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.http_store import (
    HttpModelStore,
    read_prefix,
)
from crisol.infrastructure.modelstore.part_files import (
    DEFAULT_CHUNK_BYTES,
)

UNUSED_DIRECTORY = Path("models-never-touched")
SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
TOKEN = "hf_secret_token_value"
SHA = "a" * 64
HUB = "https://hub.test"
PIECE = 512 * 1024
Handler = Callable[[httpx.Request], httpx.Response]


def store_for(
    handler: Handler,
    follow_redirects: bool,
    token: str | None = None,
    base_url: str = HUB,
) -> HttpModelStore:
    """
    Build a store whose client runs `handler` as its server.

    :param Handler handler: Answers every request.
    :param bool follow_redirects: The client's own redirect default.
    :param str | None token: The bearer token, or None.
    :param str base_url: The hub URL.
    :returns: The store.
    :rtype: HttpModelStore
    """
    client = httpx.Client(
        transport=httpx.MockTransport(handler),
        follow_redirects=follow_redirects,
    )
    return HttpModelStore(
        directory=UNUSED_DIRECTORY,
        base_url=base_url,
        token=token,
        client=client,
    )


def refuse(request: httpx.Request) -> httpx.Response:
    """
    Fail like a dead connection, with the token inside the message.

    :param httpx.Request request: The request.
    :returns: Nothing.
    :rtype: httpx.Response
    :raises httpx.ConnectError: Always.
    """
    raise httpx.ConnectError(f"no route {TOKEN}", request=request)


def pieces(count: int, pulled: list[int]) -> Iterator[bytes]:
    """
    Yield `count` pieces of a body, noting each one as it is pulled.

    :param int count: How many pieces.
    :param list[int] pulled: Gets one entry per piece pulled.
    :returns: The pieces, each `PIECE` bytes.
    :rtype: Iterator[bytes]
    """
    for index in range(count):
        pulled.append(index)
        yield bytes([index % 256]) * PIECE


def test_chunk_bytes_of_one_is_accepted_and_kept() -> None:
    """
    The smallest allowed chunk size builds a store and is stored.

    :returns: Nothing. Passes when 1 is accepted and 0 is refused with
        the documented message.
    :rtype: None
    """
    one = HttpModelStore(UNUSED_DIRECTORY, chunk_bytes=1)
    assert one._link.chunk_bytes == 1
    with pytest.raises(ValueError, match=r"^chunk_bytes must be at least 1$"):
        HttpModelStore(UNUSED_DIRECTORY, chunk_bytes=0)


def test_chunk_bytes_is_passed_to_the_link() -> None:
    """
    The chunk size given to the store is the one the link uses.

    :returns: Nothing. Passes when the link holds the given value.
    :rtype: None
    """
    store = HttpModelStore(UNUSED_DIRECTORY, chunk_bytes=7)
    assert store._link.chunk_bytes == 7


def test_trailing_slash_of_the_base_url_is_dropped() -> None:
    """
    A base URL with a slash does not produce a double slash in requests.

    :returns: Nothing. Passes when the stored URL and the request path
        have no `//`.
    :rtype: None
    """
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"x")

    store = store_for(handler, True, base_url=f"{HUB}/")
    store.read_head(SOURCE, 1)
    assert store._link.base_url == HUB
    assert seen[0].url.path == "/acme/models-GGUF/resolve/main/a-model.gguf"


def test_only_slashes_are_stripped_from_the_base_url() -> None:
    """
    A base URL that ends in a letter keeps it.

    :returns: Nothing. Passes when the stored URL is the given one minus
        the trailing slash.
    :rtype: None
    """
    store = store_for(refuse, True, base_url=f"{HUB}/mirrorX/")
    assert store._link.base_url == f"{HUB}/mirrorX"


def test_inspect_does_not_follow_the_redirect() -> None:
    """
    The HEAD reply of the hub itself is read even if the client follows.

    :returns: Nothing. Passes when the size and digest come from the 302
        and only one request is made.
    :rtype: None
    """
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "hub.test":
            headers = {
                "location": "https://cdn.test/f",
                "x-linked-size": "5",
                "x-linked-etag": f'"{SHA}"',
            }
            return httpx.Response(302, headers=headers)
        return httpx.Response(200)

    remote = store_for(handler, True).inspect(SOURCE)
    assert (remote.size_bytes, remote.sha256) == (5, SHA)
    assert [request.method for request in seen] == ["HEAD"]


def test_read_head_follows_the_redirect_even_if_the_client_does_not() -> None:
    """
    The ranged GET goes to the CDN whatever the client's own default is.

    :returns: Nothing. Passes when the bytes of the redirect target are
        returned by a client that does not follow redirects.
    :rtype: None
    """

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "hub.test":
            location = {"location": "https://cdn.test/f"}
            return httpx.Response(302, headers=location)
        return httpx.Response(200, content=b"abc")

    assert store_for(handler, False).read_head(SOURCE, 3) == b"abc"


def test_read_head_error_hides_the_token_and_names_the_error() -> None:
    """
    A failed ranged GET gives a masked message that names the error.

    :returns: Nothing. Passes when the message holds the error type and
        no token.
    :rtype: None
    """
    store = store_for(refuse, True, token=TOKEN)
    with pytest.raises(SourceUnavailable) as caught:
        store.read_head(SOURCE, 1)
    text = str(caught.value)
    assert text == "cannot reach the hub (ConnectError: no route ***)"


def test_inspect_error_hides_the_token_and_names_the_error() -> None:
    """
    A failed HEAD gives a masked message that names the error.

    :returns: Nothing. Passes when the message is the exact masked text.
    :rtype: None
    """
    store = store_for(refuse, True, token=TOKEN)
    with pytest.raises(SourceUnavailable) as caught:
        store.inspect(SOURCE)
    text = str(caught.value)
    assert text == "cannot reach the hub (ConnectError: no route ***)"


def test_missing_etag_is_refused_with_the_lfs_hint() -> None:
    """
    A reply without the `x-linked-*` headers explains why it is refused.

    :returns: Nothing. Passes when the message holds the header names and
        the LFS hint in their exact spelling.
    :rtype: None
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200)

    with pytest.raises(ModelStoreError) as caught:
        store_for(handler, True).inspect(SOURCE)
    assert str(caught.value) == (
        "cannot obtain the SHA-256 of a-model.gguf: the hub sent no "
        "valid x-linked-size and x-linked-etag (not an LFS file?)"
    )


def test_missing_size_header_is_refused() -> None:
    """
    A reply with an etag but no size is refused.

    :returns: Nothing. Passes when `ModelStoreError` is raised.
    :rtype: None
    """

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"x-linked-etag": f'"{SHA}"'})

    with pytest.raises(ModelStoreError):
        store_for(handler, True).inspect(SOURCE)


def test_read_prefix_joins_chunks_without_a_separator() -> None:
    """
    A prefix longer than one chunk is the plain bytes of the body.

    :returns: Nothing. Passes when the prefix equals the body start.
    :rtype: None
    """
    pulled: list[int] = []
    body = b"".join(pieces(4, []))
    response = httpx.Response(200, content=pieces(4, pulled))
    length = DEFAULT_CHUNK_BYTES + 1
    assert read_prefix(response, length) == body[:length]


def test_read_prefix_counts_bytes_from_zero() -> None:
    """
    Reading continues while fewer than `length` bytes have arrived.

    :returns: Nothing. Passes when a length of one chunk plus one byte
        reads a second chunk.
    :rtype: None
    """
    pulled: list[int] = []
    response = httpx.Response(200, content=pieces(6, pulled))
    length = DEFAULT_CHUNK_BYTES + 1
    assert len(read_prefix(response, length)) == length
    assert len(pulled) == 4


def test_read_prefix_adds_up_the_chunks() -> None:
    """
    The running total grows by each chunk, so reading stops in time.

    :returns: Nothing. Passes when 1.5 chunks of length read two chunks
        and no more.
    :rtype: None
    """
    pulled: list[int] = []
    response = httpx.Response(200, content=pieces(8, pulled))
    read_prefix(response, DEFAULT_CHUNK_BYTES * 3 // 2)
    assert len(pulled) == 4


def test_read_prefix_stops_as_soon_as_length_is_reached() -> None:
    """
    A body that holds exactly `length` bytes is not read further.

    :returns: Nothing. Passes when exactly one chunk is pulled.
    :rtype: None
    """
    pulled: list[int] = []
    response = httpx.Response(200, content=pieces(8, pulled))
    read_prefix(response, DEFAULT_CHUNK_BYTES)
    assert len(pulled) == 2


def test_read_prefix_reads_in_chunks_of_the_default_size() -> None:
    """
    Small pieces are gathered into default-size chunks, not read raw.

    :returns: Nothing. Passes when one byte of prefix pulls two pieces.
    :rtype: None
    """
    pulled: list[int] = []
    response = httpx.Response(200, content=pieces(8, pulled))
    assert len(read_prefix(response, 1)) == 1
    assert len(pulled) == 2
