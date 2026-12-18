"""Tests for the extras of FakeModelStore beyond the contract."""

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
