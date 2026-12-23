"""Unit tests for the helpers the model stores share (`part_files`).

The file is ordered constants, then tests.
"""

import os
from pathlib import Path

import pytest

from crisol.domain.errors import ModelFileNotFound
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.part_files import remove_model_file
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
