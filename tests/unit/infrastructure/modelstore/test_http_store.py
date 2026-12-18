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
