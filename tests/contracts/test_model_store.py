"""Contract tests for the ModelStore port (plan section 3, Since 0.4).

Each test states one invariant from the port docstring and runs against every
implementation in `MODEL_STORE_FACTORIES`.

The file is ordered constants, functions, then tests.
"""

import hashlib

import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelFileNotFound,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource, Progress
from tests.contracts.model_store_harness import ModelStoreHarness

pytestmark = pytest.mark.contract

SOURCE_A = ModelSource("acme/models-GGUF", "a-model.gguf")
SOURCE_B = ModelSource("acme/models-GGUF", "b-model.gguf")
CONTENT_A = b"alpha bytes" * 100
CONTENT_B = b"beta bytes" * 50


def download_all(
    harness: ModelStoreHarness, source: ModelSource
) -> list[Progress]:
    """
    Run a download to the end and collect every update.

    :param ModelStoreHarness harness: The implementation under test.
    :param ModelSource source: The source to download.
    :returns: The progress updates, in order.
    :rtype: list[Progress]
    """
    return list(harness.store.download(source))


def download_until_mismatch(
    harness: ModelStoreHarness, source: ModelSource
) -> tuple[list[Progress], ChecksumMismatch]:
    """
    Run a download that must end in a checksum mismatch.

    :param ModelStoreHarness harness: The implementation under test.
    :param ModelSource source: A source that declares a wrong digest.
    :returns: The updates that arrived before the error, and the error.
    :rtype: tuple[list[Progress], ChecksumMismatch]
    """
    seen: list[Progress] = []
    try:
        for update in harness.store.download(source):
            seen.append(update)
    except ChecksumMismatch as error:
        return seen, error
    raise AssertionError("the download did not raise ChecksumMismatch")


def test_a_new_store_lists_no_files(harness_store: ModelStoreHarness) -> None:
    """
    A store with nothing downloaded lists no files.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when files() is empty.
    :rtype: None
    """
    assert harness_store.store.files() == ()


def test_download_ends_with_a_done_progress(
    harness_store: ModelStoreHarness,
) -> None:
    """
    The last update of a download has every byte.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the last Progress is done and has the
        file's total size.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    updates = download_all(harness_store, SOURCE_A)
    assert updates[-1].done
    assert updates[-1].total_bytes == len(CONTENT_A)


def test_download_progress_never_goes_back(
    harness_store: ModelStoreHarness,
) -> None:
    """
    Updates arrive in order, so the downloaded bytes never decrease.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the counts are in non-decreasing order.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    updates = download_all(harness_store, SOURCE_A)
    counts = [update.downloaded_bytes for update in updates]
    assert counts == sorted(counts)


def test_a_downloaded_file_is_listed_with_its_size(
    harness_store: ModelStoreHarness,
) -> None:
    """
    After a download, files() lists the file under its name and size.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when exactly one entry has the source's file
        name and the content's size.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    download_all(harness_store, SOURCE_A)
    files = harness_store.store.files()
    assert [(f.name, f.size_bytes) for f in files] == [
        (SOURCE_A.file, len(CONTENT_A))
    ]


def test_downloading_a_finished_file_again_ends_done(
    harness_store: ModelStoreHarness,
) -> None:
    """
    Repeating a finished download ends done and adds no second entry.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the last update of the second call is
        done and files() has one entry with the right size.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    download_all(harness_store, SOURCE_A)
    updates = download_all(harness_store, SOURCE_A)
    assert updates[-1].done
    files = harness_store.store.files()
    assert [(f.name, f.size_bytes) for f in files] == [
        (SOURCE_A.file, len(CONTENT_A))
    ]


def test_files_are_sorted_by_name(harness_store: ModelStoreHarness) -> None:
    """
    files() lists by name whatever the download order.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when names come out sorted after downloading
        the later name first.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_B, CONTENT_B)
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    download_all(harness_store, SOURCE_B)
    download_all(harness_store, SOURCE_A)
    names = [f.name for f in harness_store.store.files()]
    assert names == [SOURCE_A.file, SOURCE_B.file]


def test_inspect_returns_size_and_sha256_without_downloading(
    harness_store: ModelStoreHarness,
) -> None:
    """
    inspect() reports what the source declares and leaves the store alone.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the result equals what the source
        declares and files() is unchanged.
    :rtype: None
    """
    declared = harness_store.seed_remote(SOURCE_A, CONTENT_A)
    before = harness_store.store.files()
    remote = harness_store.store.inspect(SOURCE_A)
    assert remote == declared
    assert remote.size_bytes == len(CONTENT_A)
    assert harness_store.store.files() == before


def test_inspect_raises_source_unavailable_when_unreachable(
    harness_store: ModelStoreHarness,
) -> None:
    """
    inspect() reports an unreachable source as SourceUnavailable.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable):
        harness_store.store.inspect(harness_store.unreachable_source)


def test_download_raises_source_unavailable_when_unreachable(
    harness_store: ModelStoreHarness,
) -> None:
    """
    download() reports an unreachable source as SourceUnavailable.

    The error may be raised when the call is made or when the first update
    is read, so the test consumes the iterator.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable):
        download_all(harness_store, harness_store.unreachable_source)


def test_download_raises_checksum_mismatch_for_wrong_bytes(
    harness_store: ModelStoreHarness,
) -> None:
    """
    Bytes that do not match the declared SHA-256 raise ChecksumMismatch.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when ChecksumMismatch is raised.
    :rtype: None
    """
    harness_store.seed_corrupt(SOURCE_A, CONTENT_A)
    with pytest.raises(ChecksumMismatch):
        download_all(harness_store, SOURCE_A)


def test_progress_arrives_before_the_checksum_mismatch(
    harness_store: ModelStoreHarness,
) -> None:
    """
    The bytes are reported as they arrive; the check comes after them.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when at least one update came before the
        error.
    :rtype: None
    """
    harness_store.seed_corrupt(SOURCE_A, CONTENT_A)
    seen, _ = download_until_mismatch(harness_store, SOURCE_A)
    assert seen


def test_the_checksum_mismatch_names_the_file_and_both_digests(
    harness_store: ModelStoreHarness,
) -> None:
    """
    `expected` is the digest the source declared, `actual` the one of the
    bytes that arrived.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the three fields are not swapped.
    :rtype: None
    """
    harness_store.seed_corrupt(SOURCE_A, CONTENT_A)
    declared = harness_store.store.inspect(SOURCE_A).sha256
    _, error = download_until_mismatch(harness_store, SOURCE_A)
    assert error.name == SOURCE_A.file
    assert error.expected == declared
    assert error.actual == hashlib.sha256(CONTENT_A).hexdigest()


def test_a_failed_verification_leaves_no_listed_file(
    harness_store: ModelStoreHarness,
) -> None:
    """
    A file that failed verification is never visible under its name.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when files() does not list the name after
        ChecksumMismatch.
    :rtype: None
    """
    harness_store.seed_corrupt(SOURCE_A, CONTENT_A)
    with pytest.raises(ChecksumMismatch):
        download_all(harness_store, SOURCE_A)
    names = [f.name for f in harness_store.store.files()]
    assert SOURCE_A.file not in names


def test_remove_deletes_a_known_file(
    harness_store: ModelStoreHarness,
) -> None:
    """
    remove(name) deletes the file and leaves the others.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when only the other file remains listed.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    harness_store.seed_remote(SOURCE_B, CONTENT_B)
    download_all(harness_store, SOURCE_A)
    download_all(harness_store, SOURCE_B)
    harness_store.store.remove(SOURCE_A.file)
    names = [f.name for f in harness_store.store.files()]
    assert names == [SOURCE_B.file]


def test_remove_raises_model_file_not_found_for_an_unknown_name(
    harness_store: ModelStoreHarness,
) -> None:
    """
    remove() of a name that is not present is never silent.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when ModelFileNotFound is raised for the name.
    :rtype: None
    """
    with pytest.raises(ModelFileNotFound) as raised:
        harness_store.store.remove("not-a-file.gguf")
    assert raised.value.name == "not-a-file.gguf"


@pytest.mark.parametrize("name", ["../x.gguf", "a/b.gguf", "/etc/passwd"])
def test_remove_raises_model_file_not_found_for_a_path(
    harness_store: ModelStoreHarness, name: str
) -> None:
    """
    remove() never treats a path as a file name.

    :param ModelStoreHarness harness_store: The implementation under test.
    :param str name: A traversal or absolute path, from the table.
    :returns: Nothing. Passes when ModelFileNotFound names the path and the
        listed file is untouched.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    download_all(harness_store, SOURCE_A)
    with pytest.raises(ModelFileNotFound) as raised:
        harness_store.store.remove(name)
    assert raised.value.name == name
    assert [f.name for f in harness_store.store.files()] == [SOURCE_A.file]


def test_inspect_after_a_corrupt_seed_reports_the_declared_hash(
    harness_store: ModelStoreHarness,
) -> None:
    """
    A corrupt source declares one digest and serves other bytes.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when inspect() gives the size of the served
        bytes and a digest that is not theirs.
    :rtype: None
    """
    harness_store.seed_corrupt(SOURCE_A, CONTENT_A)
    remote = harness_store.store.inspect(SOURCE_A)
    assert remote.size_bytes == len(CONTENT_A)
    assert remote.sha256 != hashlib.sha256(CONTENT_A).hexdigest()


def test_read_head_returns_the_first_bytes_of_the_file(
    harness_store: ModelStoreHarness,
) -> None:
    """
    read_head(source, n) gives exactly the first n bytes.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the bytes equal the content's prefix.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    head = harness_store.store.read_head(SOURCE_A, 100)
    assert head == CONTENT_A[:100]


def test_read_head_longer_than_the_file_gives_the_whole_file(
    harness_store: ModelStoreHarness,
) -> None:
    """
    Asking for more bytes than the file has is not an error.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the bytes equal the whole content.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    head = harness_store.store.read_head(SOURCE_A, len(CONTENT_A) * 10)
    assert head == CONTENT_A


def test_read_head_downloads_and_lists_nothing(
    harness_store: ModelStoreHarness,
) -> None:
    """
    Reading a head never puts a file in the store.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when files() is still empty.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    harness_store.store.read_head(SOURCE_A, 100)
    assert harness_store.store.files() == ()


@pytest.mark.parametrize("length", [0, -1])
def test_read_head_rejects_a_length_below_one(
    harness_store: ModelStoreHarness, length: int
) -> None:
    """
    A head of no bytes is a caller bug, never silently empty.

    :param ModelStoreHarness harness_store: The implementation under test.
    :param int length: A length that is not positive, from the table.
    :returns: Nothing. Passes when ValueError is raised.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    with pytest.raises(ValueError, match="length"):
        harness_store.store.read_head(SOURCE_A, length)


def test_read_head_raises_source_unavailable_when_unreachable(
    harness_store: ModelStoreHarness,
) -> None:
    """
    read_head() reports an unreachable source as SourceUnavailable.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable):
        harness_store.store.read_head(harness_store.unreachable_source, 100)


def test_licence_returns_the_tag_of_the_card(
    harness_store: ModelStoreHarness,
) -> None:
    """
    licence() gives the licence tag the repository card carries.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the seeded tag comes back.
    :rtype: None
    """
    harness_store.seed_licence(SOURCE_A, "apache-2.0")
    assert harness_store.store.licence(SOURCE_A) == "apache-2.0"


def test_licence_is_none_when_the_card_has_no_licence_tag(
    harness_store: ModelStoreHarness,
) -> None:
    """
    A reachable card without a licence tag gives None, not an error.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the result is None.
    :rtype: None
    """
    harness_store.seed_licence(SOURCE_A, None)
    assert harness_store.store.licence(SOURCE_A) is None


def test_licence_downloads_and_lists_nothing(
    harness_store: ModelStoreHarness,
) -> None:
    """
    Reading the licence never puts a file in the store.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when files() is still empty.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    harness_store.seed_licence(SOURCE_A, "mit")
    harness_store.store.licence(SOURCE_A)
    assert harness_store.store.files() == ()


def test_licence_raises_source_unavailable_when_unreachable(
    harness_store: ModelStoreHarness,
) -> None:
    """
    licence() reports an unreachable source as SourceUnavailable.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable):
        harness_store.store.licence(harness_store.unreachable_source)


def pinned(source: ModelSource, sha256: str) -> ModelSource:
    """
    Give the same source with a pinned digest.

    :param ModelSource source: The source.
    :param str sha256: The digest the registry pins.
    :returns: A source equal to the first, carrying the pin.
    :rtype: ModelSource
    """
    return ModelSource(source.repo, source.file, source.revision, sha256)


def test_a_pin_that_differs_from_the_server_refuses_the_download(
    harness_store: ModelStoreHarness,
) -> None:
    """
    A server that declares another digest than the pinned one is refused
    before any byte is fetched, and nothing is listed.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when ChecksumMismatch names the pin as the
        expected digest, no update arrived and no file is listed.
    :rtype: None
    """
    harness_store.seed_remote(SOURCE_A, CONTENT_A)
    pin = hashlib.sha256(b"other").hexdigest()
    seen, error = download_until_mismatch(harness_store, pinned(SOURCE_A, pin))
    assert seen == []
    assert error.expected == pin
    assert harness_store.store.files() == ()


def test_a_pin_equal_to_the_server_digest_downloads(
    harness_store: ModelStoreHarness,
) -> None:
    """
    A pin that matches the server digest changes nothing.

    :param ModelStoreHarness harness_store: The implementation under test.
    :returns: Nothing. Passes when the file is downloaded and listed.
    :rtype: None
    """
    remote = harness_store.seed_remote(SOURCE_A, CONTENT_A)
    updates = download_all(harness_store, pinned(SOURCE_A, remote.sha256))
    assert updates[-1].done
    assert [f.name for f in harness_store.store.files()] == [SOURCE_A.file]
