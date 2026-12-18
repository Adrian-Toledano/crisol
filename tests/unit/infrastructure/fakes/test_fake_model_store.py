"""Tests for the extras of FakeModelStore beyond the contract."""

import hashlib

import pytest

from crisol.domain.model_files import ModelSource
from crisol.infrastructure.fakes.model_store import FakeModelStore

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")


def test_download_reports_one_update_per_chunk() -> None:
    """
    Progress arrives in chunks of the configured size.

    :returns: Nothing. Passes when the counts are 4, 8 and 10 of 10.
    :rtype: None
    """
    store = FakeModelStore(chunk_bytes=4)
    store.seed_remote(SOURCE, b"0123456789")
    counts = [p.downloaded_bytes for p in store.download(SOURCE)]
    assert counts == [4, 8, 10]


def test_a_chunk_size_below_one_is_rejected() -> None:
    """
    A chunk size of zero is refused, naming the field.

    :returns: Nothing. Passes when ValueError mentions chunk_bytes.
    :rtype: None
    """
    with pytest.raises(ValueError, match="chunk_bytes"):
        FakeModelStore(chunk_bytes=0)


def test_a_size_that_is_a_multiple_of_the_chunk_has_one_final_update() -> None:
    """
    An exact multiple of the chunk size does not repeat the last update.

    :returns: Nothing. Passes when the counts are 4 and 8 of 8.
    :rtype: None
    """
    store = FakeModelStore(chunk_bytes=4)
    store.seed_remote(SOURCE, b"01234567")
    counts = [p.downloaded_bytes for p in store.download(SOURCE)]
    assert counts == [4, 8]


def test_inspect_after_seed_corrupt_declares_the_other_hash() -> None:
    """
    The declared digest is the one of the content plus a zero byte.

    :returns: Nothing. Passes when inspect() returns that digest.
    :rtype: None
    """
    store = FakeModelStore()
    store.seed_corrupt(SOURCE, b"abc")
    expected = hashlib.sha256(b"abc\x00").hexdigest()
    assert store.inspect(SOURCE).sha256 == expected


@pytest.mark.parametrize("method", ["seed_remote", "seed_corrupt"])
def test_seeding_empty_content_is_rejected(method: str) -> None:
    """
    A source that serves no bytes cannot be seeded.

    :param str method: The seeding method, from the parametrize table.
    :returns: Nothing. Passes when ValueError mentions content.
    :rtype: None
    """
    store = FakeModelStore()
    with pytest.raises(ValueError, match="content"):
        getattr(store, method)(SOURCE, b"")
