"""Unit tests for HttpModelStore beyond the shared contract.

A respx-backed fake hub plays the server; nothing touches the network.

The file is ordered constants, then tests.
"""

from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from tests.contracts.http_model_store_support import (
    BASE_URL,
    CDN_URL,
    HttpStoreRig,
    resolve_url,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
CONTENT = bytes(range(256)) * 4
TOKEN = "hf_secret_token_value"


def part_of(rig: HttpStoreRig) -> Path:
    """
    Give the part file path of the test source.

    :param HttpStoreRig rig: The rig.
    :returns: The `.part` path.
    :rtype: Path
    """
    return rig.directory / f"{SOURCE.file}.part"


def broken_stream(first: bytes) -> Iterator[bytes]:
    """
    Yield some bytes, then fail like a dropped connection.

    :param bytes first: The bytes sent before the failure.
    :returns: Nothing; the iterator raises.
    :rtype: Iterator[bytes]
    :raises httpx.ReadError: Always, after `first`.
    """
    yield first
    raise httpx.ReadError("connection dropped")


def test_resume_sends_a_range_from_the_part_size() -> None:
    """
    A leftover part file is continued, not downloaded again.

    :returns: Nothing. Passes when the GET has `Range: bytes=100-` and the
        final file equals the content.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])
    list(rig.store.download(SOURCE))
    gets = [r for r in rig.hub.requests if r.url.host == "cdn.test"]
    assert [r.headers.get("range") for r in gets] == ["bytes=100-"]
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT
    assert not part_of(rig).exists()


def test_a_206_that_starts_elsewhere_is_not_appended() -> None:
    """
    A 206 whose `Content-Range` does not start at the part size is refused.

    :returns: Nothing. Passes when SourceUnavailable is raised and the
        part file still holds only the bytes it had.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.range_shift = 7
    part_of(rig).write_bytes(CONTENT[:100])
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    assert part_of(rig).read_bytes() == CONTENT[:100]


def test_a_206_without_a_content_range_is_not_appended() -> None:
    """
    A 206 that does not say which bytes it carries is refused.

    :returns: Nothing. Passes when SourceUnavailable is raised and the
        part file is unchanged.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])

    def strip(request: httpx.Request) -> httpx.Response:
        response = rig.hub.handle(request)
        if response.status_code == 206:
            del response.headers["content-range"]
        return response

    client = httpx.Client(
        transport=httpx.MockTransport(strip), follow_redirects=True
    )
    store = HttpModelStore(rig.directory, base_url=BASE_URL, client=client)
    with pytest.raises(SourceUnavailable):
        list(store.download(SOURCE))
    assert part_of(rig).read_bytes() == CONTENT[:100]


def test_a_server_that_ignores_range_restarts_from_zero() -> None:
    """
    A 200 answer to a ranged request replaces the part file.

    :returns: Nothing. Passes when the final file equals the content, with
        no duplicated prefix.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.honour_range = False
    part_of(rig).write_bytes(CONTENT[:100])
    updates = list(rig.store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT
    assert updates[-1].downloaded_bytes == len(CONTENT)


def test_a_corrupt_resumed_download_deletes_the_part() -> None:
    """
    The whole part file is hashed, and a bad one is removed.

    :returns: Nothing. Passes when ChecksumMismatch is raised and neither
        the part nor the final file remain.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_corrupt(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert not part_of(rig).exists()
    assert not (rig.directory / SOURCE.file).exists()


def test_a_complete_file_is_verified_without_a_new_get() -> None:
    """
    A finished file with the right size is not downloaded again.

    :returns: Nothing. Passes when the update is done and no GET was sent.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    (rig.directory / SOURCE.file).write_bytes(CONTENT)
    updates = list(rig.store.download(SOURCE))
    assert [u.done for u in updates] == [True]
    assert {r.method for r in rig.hub.requests} == {"HEAD"}


def test_a_complete_file_with_wrong_bytes_is_not_removed() -> None:
    """
    A finished file that fails verification raises and is left alone.

    :returns: Nothing. Passes when ChecksumMismatch is raised and the file
        is still there.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    wrong = b"z" * len(CONTENT)
    (rig.directory / SOURCE.file).write_bytes(wrong)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == wrong


def test_inspect_does_not_follow_the_redirect() -> None:
    """
    The HEAD stops at the hub: the CDN is never asked.

    :returns: Nothing. Passes when only one HEAD to the hub was sent.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.store.inspect(SOURCE)
    assert [(r.method, str(r.url)) for r in rig.hub.requests] == [
        ("HEAD", resolve_url(SOURCE))
    ]


def test_the_token_is_sent_only_as_an_authorization_header() -> None:
    """
    A token goes in `Authorization: Bearer` and nowhere in the URL.

    :returns: Nothing. Passes when the hub request has the header and no
        request URL contains the token.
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
    store.inspect(SOURCE)
    request = rig.hub.requests[0]
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert TOKEN not in str(request.url)


def test_no_token_means_no_authorization_header() -> None:
    """
    Without a token the store sends no credentials.

    :returns: Nothing. Passes when the request has no Authorization.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.store.inspect(SOURCE)
    assert "authorization" not in rig.hub.requests[0].headers


def test_the_token_never_appears_in_an_error_message() -> None:
    """
    A refused request names the status but not the token.

    :returns: Nothing. Passes when SourceUnavailable mentions 401 and not
        the token.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.head(resolve_url(SOURCE)).respond(401)
    store = HttpModelStore(
        rig.directory,
        base_url=BASE_URL,
        token=TOKEN,
        client=rig.hub.client(),
    )
    with pytest.raises(SourceUnavailable) as raised:
        store.inspect(SOURCE)
    assert "401" in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_a_token_inside_a_transport_error_is_redacted() -> None:
    """
    An httpx error that echoes the token is scrubbed before it escapes.

    :returns: Nothing. Passes when the message lacks the token.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.head(resolve_url(SOURCE)).mock(
        side_effect=httpx.ConnectError(f"failed with {TOKEN}")
    )
    store = HttpModelStore(
        rig.directory,
        base_url=BASE_URL,
        token=TOKEN,
        client=rig.hub.client(),
    )
    with pytest.raises(SourceUnavailable) as raised:
        store.inspect(SOURCE)
    assert TOKEN not in str(raised.value)


@pytest.mark.parametrize("status", [401, 403, 404])
def test_refusals_are_source_unavailable_with_the_status(status: int) -> None:
    """
    Gated, forbidden and missing files raise SourceUnavailable.

    :param int status: The HTTP status, from the table.
    :returns: Nothing. Passes when the message holds the status.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.head(resolve_url(SOURCE)).respond(status)
    with pytest.raises(SourceUnavailable, match=str(status)):
        rig.store.inspect(SOURCE)


def test_a_reply_without_a_digest_is_a_clear_store_error() -> None:
    """
    A non-LFS file has no SHA-256 header, so inspect says so.

    :returns: Nothing. Passes when ModelStoreError (not SourceUnavailable)
        is raised and names the digest.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.head(resolve_url(SOURCE)).respond(
        200, headers={"etag": '"abc123"', "content-length": "10"}
    )
    with pytest.raises(ModelStoreError, match="SHA-256") as raised:
        rig.store.inspect(SOURCE)
    assert not isinstance(raised.value, SourceUnavailable)


def test_a_mid_download_error_keeps_the_part_and_is_unavailable() -> None:
    """
    A dropped connection leaves the bytes received, ready to resume.

    :returns: Nothing. Passes when SourceUnavailable is raised, the part has
        a non-empty prefix of the body and no final file exists.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.router.get(f"{CDN_URL}/{SOURCE.file}").mock(
        return_value=httpx.Response(200, content=broken_stream(CONTENT[:150]))
    )
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    kept = part_of(rig).read_bytes()
    assert kept
    assert CONTENT.startswith(kept)
    assert not (rig.directory / SOURCE.file).exists()


def test_a_short_body_leaves_the_part_and_is_unavailable() -> None:
    """
    A reply that ends before the declared size is not accepted.

    :returns: Nothing. Passes when SourceUnavailable is raised and no final
        file exists.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.router.get(f"{CDN_URL}/{SOURCE.file}").mock(
        return_value=httpx.Response(200, content=CONTENT[:50])
    )
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    assert not (rig.directory / SOURCE.file).exists()


def test_files_ignores_part_and_hidden_files(tmp_path: Path) -> None:
    """
    Only finished `.gguf` files are listed, sorted by name.

    :param Path tmp_path: The models directory.
    :returns: Nothing. Passes when the listing is just the finished files.
    :rtype: None
    """
    for name in ("b.gguf", "a.gguf", "c.gguf.part", ".d.gguf", "e.txt"):
        (tmp_path / name).write_bytes(b"12")
    store = HttpModelStore(tmp_path, base_url=BASE_URL)
    assert [f.name for f in store.files()] == ["a.gguf", "b.gguf"]


def test_files_of_a_missing_directory_is_empty(tmp_path: Path) -> None:
    """
    A models directory that does not exist yet lists nothing.

    :param Path tmp_path: Parent of the missing directory.
    :returns: Nothing. Passes when files() is empty.
    :rtype: None
    """
    store = HttpModelStore(tmp_path / "nope", base_url=BASE_URL)
    assert store.files() == ()


def test_download_creates_the_models_directory(tmp_path: Path) -> None:
    """
    The first download makes the directory when it is missing.

    :param Path tmp_path: Parent of the new directory.
    :returns: Nothing. Passes when the file lands in the new directory.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    target = tmp_path / "models"
    store = HttpModelStore(target, base_url=BASE_URL, client=rig.hub.client())
    list(store.download(SOURCE))
    assert (target / SOURCE.file).read_bytes() == CONTENT


def test_read_head_asks_for_a_closed_byte_range() -> None:
    """
    Only the first bytes are requested, never the whole file.

    :returns: Nothing. Passes when the CDN request has `Range: bytes=0-99`.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.store.read_head(SOURCE, 100)
    gets = [r for r in rig.hub.requests if r.url.host == "cdn.test"]
    assert [r.headers.get("range") for r in gets] == ["bytes=0-99"]


def test_read_head_cuts_the_body_of_a_server_that_ignores_range() -> None:
    """
    A server that answers 200 with the whole file still gives a prefix.

    :returns: Nothing. Passes when exactly the first 100 bytes come back.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.honour_range = False
    assert rig.store.read_head(SOURCE, 100) == CONTENT[:100]


def test_read_head_sends_the_token_only_as_a_header() -> None:
    """
    The ranged GET carries the bearer token and no URL contains it.

    :returns: Nothing. Passes when every request has the header and no URL
        has the token.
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
    store.read_head(SOURCE, 100)
    first = rig.hub.requests[0]
    assert first.headers["authorization"] == f"Bearer {TOKEN}"
    assert all(TOKEN not in str(r.url) for r in rig.hub.requests)


@pytest.mark.parametrize("status", [401, 404])
def test_read_head_refusals_are_source_unavailable_with_the_status(
    status: int,
) -> None:
    """
    A refused ranged GET names the HTTP status.

    :param int status: The HTTP status, from the table.
    :returns: Nothing. Passes when SourceUnavailable holds the status.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.get(resolve_url(SOURCE)).respond(status)
    with pytest.raises(SourceUnavailable, match=str(status)):
        rig.store.read_head(SOURCE, 100)


class CountingStream(httpx.SyncByteStream):
    """
    A body of 1 MiB blocks that counts how many blocks were read.

    :ivar int blocks: How many blocks the reader asked for.
    """

    def __init__(self, total_blocks: int) -> None:
        """
        Build the stream.

        :param int total_blocks: How many blocks it could give.
        :returns: Nothing.
        :rtype: None
        """
        self.total_blocks = total_blocks
        self.blocks = 0

    def __iter__(self) -> Iterator[bytes]:
        """
        Give the blocks, counting each one as it is read.

        :returns: The blocks.
        :rtype: Iterator[bytes]
        """
        for _ in range(self.total_blocks):
            self.blocks += 1
            yield b"x" * 1024**2


def seed_head(
    rig: HttpStoreRig, source: ModelSource, headers: dict[str, str]
) -> None:
    """
    Replace the HEAD reply of a source with the given headers.

    :param HttpStoreRig rig: The rig.
    :param ModelSource source: The source.
    :param dict[str, str] headers: The reply headers.
    :returns: Nothing.
    :rtype: None
    """
    reply = httpx.Response(302, headers=headers)
    rig.hub.router.head(resolve_url(source)).mock(return_value=reply)


def cdn_gets(rig: HttpStoreRig) -> list[httpx.Request]:
    """
    List the requests that reached the CDN.

    :param HttpStoreRig rig: The rig.
    :returns: The requests, in order.
    :rtype: list[httpx.Request]
    """
    return [r for r in rig.hub.requests if r.url.host == "cdn.test"]


def test_read_head_stops_reading_a_server_that_ignores_range() -> None:
    """
    A 200 with a huge body is not read to the end.

    :returns: Nothing. Passes when at most two 1 MiB blocks of a
        ten-block body were read.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    body = CountingStream(10)
    cdn = f"{CDN_URL}/{SOURCE.file}"
    rig.hub.router.get(cdn).mock(return_value=httpx.Response(200, stream=body))
    assert len(rig.store.read_head(SOURCE, 100)) == 100
    assert body.blocks <= 2


def test_http_400_is_an_error() -> None:
    """
    The first error status is 400 itself, not 401.

    :returns: Nothing. Passes when a 400 reply to inspect and to a ranged
        read are both SourceUnavailable naming 400.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.head(resolve_url(SOURCE)).respond(400)
    rig.hub.router.get(resolve_url(SOURCE)).respond(400)
    with pytest.raises(SourceUnavailable, match="400"):
        rig.store.inspect(SOURCE)
    with pytest.raises(SourceUnavailable, match="400"):
        rig.store.read_head(SOURCE, 10)


def test_a_resumed_get_still_sends_the_range_and_the_token() -> None:
    """
    With a token set, the GET that resumes carries both headers.

    :returns: Nothing. Passes when the GET to the hub has the range from
        the part size and the bearer token.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])
    store = HttpModelStore(
        rig.directory,
        base_url=BASE_URL,
        token=TOKEN,
        client=rig.hub.client(),
    )
    list(store.download(SOURCE))
    gets = [
        r
        for r in rig.hub.requests
        if r.method == "GET" and r.url.host == "hub.test"
    ]
    assert gets[0].headers["range"] == "bytes=100-"
    assert gets[0].headers["authorization"] == f"Bearer {TOKEN}"


def test_a_trailing_slash_in_the_base_url_is_ignored() -> None:
    """
    `https://hub.test/` and `https://hub.test` give the same URLs.

    :returns: Nothing. Passes when the request URL has no double slash.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    store = HttpModelStore(
        rig.directory, base_url=BASE_URL + "/", client=rig.hub.client()
    )
    store.inspect(SOURCE)
    assert str(rig.hub.requests[0].url) == resolve_url(SOURCE)


def test_the_revision_is_part_of_the_url() -> None:
    """
    A revision other than `main` is requested, not `main`.

    :returns: Nothing. Passes when the HEAD went to `/resolve/v2/`.
    :rtype: None
    """
    rig = HttpStoreRig()
    source = ModelSource("acme/models-GGUF", "a-model.gguf", "v2")
    rig.seed_good(source, CONTENT)
    rig.store.inspect(source)
    assert "/resolve/v2/a-model.gguf" in str(rig.hub.requests[0].url)


def test_a_part_file_larger_than_the_file_is_downloaded_again() -> None:
    """
    A part file that cannot belong to this file is discarded.

    :returns: Nothing. Passes when no Range was sent and the final file
        equals the content.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT + b"extra")
    list(rig.store.download(SOURCE))
    assert [r.headers.get("range") for r in cdn_gets(rig)] == [None]
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_a_part_file_of_the_full_size_needs_no_get() -> None:
    """
    A part file with every byte is verified and renamed.

    :returns: Nothing. Passes when no request reached the CDN, the final
        file exists and the part is gone.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT)
    updates = list(rig.store.download(SOURCE))
    assert updates[-1].done
    assert cdn_gets(rig) == []
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT
    assert not part_of(rig).exists()


def test_a_body_longer_than_declared_deletes_the_part() -> None:
    """
    Too many bytes are an error and leave no part file behind.

    :returns: Nothing. Passes when ModelStoreError is raised and the part
        file does not exist.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    cdn = f"{CDN_URL}/{SOURCE.file}"
    rig.hub.router.get(cdn).mock(
        return_value=httpx.Response(200, content=CONTENT + b"more")
    )
    with pytest.raises(ModelStoreError, match="more bytes"):
        list(rig.store.download(SOURCE))
    assert not part_of(rig).exists()


def test_a_finished_file_of_the_wrong_size_is_downloaded_again() -> None:
    """
    Only a file of the declared size counts as finished.

    :returns: Nothing. Passes when no ChecksumMismatch is raised and the
        file now holds the content.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    (rig.directory / SOURCE.file).write_bytes(b"short")
    list(rig.store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_the_digest_loses_a_weak_prefix_and_its_case() -> None:
    """
    `W/"ABC..."` is read as the lowercase digest.

    :returns: Nothing. Passes when inspect gives the lowercase digest.
    :rtype: None
    """
    digest = "ab" * 32
    headers = {
        "location": f"{CDN_URL}/{SOURCE.file}",
        "x-linked-size": "10",
        "x-linked-etag": f'W/"{digest.upper()}"',
    }
    rig = HttpStoreRig()
    seed_head(rig, SOURCE, headers)
    assert rig.store.inspect(SOURCE).sha256 == digest


def test_an_etag_without_a_size_is_a_store_error() -> None:
    """
    Both `x-linked-*` headers are needed.

    :returns: Nothing. Passes when ModelStoreError says the SHA-256 cannot
        be obtained.
    :rtype: None
    """
    rig = HttpStoreRig()
    seed_head(rig, SOURCE, {"x-linked-etag": f'"{"ab" * 32}"'})
    with pytest.raises(ModelStoreError, match="SHA-256"):
        rig.store.inspect(SOURCE)


def test_a_chunk_size_below_one_is_refused(tmp_path: Path) -> None:
    """
    A store that could not read a byte is not built.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when chunk_bytes=0 raises ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="chunk_bytes"):
        HttpModelStore(tmp_path, chunk_bytes=0)


def test_a_model_description_that_is_not_json_is_refused() -> None:
    """
    The licence of a repository whose API reply is not JSON is a store
    error, not a guess.

    :returns: Nothing. Passes when ModelStoreError is raised.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.seed_licence(SOURCE, "mit")
    rig.hub.router.routes.clear()
    rig.hub.router.get(url__startswith=f"{BASE_URL}/api/models/").mock(
        return_value=httpx.Response(200, text="<html>")
    )
    with pytest.raises(ModelStoreError):
        rig.store.licence(SOURCE)


def test_tags_that_are_not_a_list_give_no_licence() -> None:
    """
    A `tags` value that is not a list is read as no tags.

    :returns: Nothing. Passes when the licence is None.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.hub.router.get(url__startswith=f"{BASE_URL}/api/models/").mock(
        return_value=httpx.Response(200, json={"tags": "license:mit"})
    )
    assert rig.store.licence(SOURCE) is None


def test_a_refused_pin_deletes_the_part_file_and_fetches_nothing() -> None:
    """
    A pin that differs from the server digest leaves no part file behind.

    :returns: Nothing. Passes when ChecksumMismatch is raised, the part
        file is gone and no request reached the CDN.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])
    pinned = ModelSource(SOURCE.repo, SOURCE.file, sha256="0" * 64)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(pinned))
    assert not part_of(rig).exists()
    assert not [r for r in rig.hub.requests if r.url.host == "cdn.test"]
