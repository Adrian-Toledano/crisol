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
