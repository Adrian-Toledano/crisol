"""Tests for the write and download side of the HTTP store.

They pin details that other tests left unchecked: names and messages in
errors and progress, directory creation and the part file clean-up.

The file is ordered constants, then tests.
"""

from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore import part_files
from crisol.infrastructure.modelstore.http_store import (
    HttpLink,
    HttpModelStore,
    write_part,
)
from crisol.infrastructure.modelstore.part_files import (
    hash_file,
    prepare_part,
    replace_file,
    verify_part,
)
from tests.contracts.http_model_store_support import (
    BASE_URL,
    CDN_URL,
    HttpStoreRig,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
CONTENT = bytes(range(256)) * 4
TOKEN = "hf_secret_token_value"
CHUNK_BYTES = 64
DIGEST = "0" * 64


def remote_of(content: bytes) -> RemoteFile:
    """
    Describe `content` as the file the hub declares.

    :param bytes content: The bytes of the file.
    :returns: A remote file with a made-up digest.
    :rtype: RemoteFile
    """
    return RemoteFile(SOURCE, len(content), DIGEST)


def test_a_complete_file_reports_its_name_in_the_done_update() -> None:
    """
    The update of a file already on disk names that file.

    :returns: None; a pass means the one update carries the file name.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    (rig.directory / SOURCE.file).write_bytes(CONTENT)
    updates = list(rig.store.download(SOURCE))
    assert [u.name for u in updates] == [SOURCE.file]


def test_a_full_size_part_reports_its_name_in_the_done_update() -> None:
    """
    A part file that already has every byte reports the file name.

    :returns: None; a pass means the done update names the file.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    part = rig.directory / f"{SOURCE.file}.part"
    part.write_bytes(CONTENT)
    updates = list(rig.store.download(SOURCE))
    assert [u.name for u in updates] == [SOURCE.file]


def test_hash_file_error_names_the_file(tmp_path: Path) -> None:
    """
    A file that cannot be read gives a message naming it.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the message starts with `cannot read`
        and the file name.
    :rtype: None
    """
    unreadable = tmp_path / "folder.gguf"
    unreadable.mkdir()
    with pytest.raises(ModelStoreError) as raised:
        hash_file(unreadable)
    assert str(raised.value).startswith("cannot read folder.gguf: ")


def test_download_creates_missing_parent_directories(tmp_path: Path) -> None:
    """
    A models directory several levels deep is created when missing.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the nested directory holds the file.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    nested = tmp_path / "one" / "two" / "models"
    store = HttpModelStore(nested, base_url=BASE_URL, client=rig.hub.client())
    list(store.download(SOURCE))
    assert (nested / SOURCE.file).read_bytes() == CONTENT


def test_prepare_part_error_names_the_part_file(tmp_path: Path) -> None:
    """
    A directory that cannot be made gives a message naming the part file.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the message starts with `cannot prepare`
        and the part name.
    :rtype: None
    """
    blocker = tmp_path / "blocker"
    blocker.write_bytes(b"")
    part = blocker / "inside" / "a-model.gguf.part"
    with pytest.raises(ModelStoreError) as raised:
        prepare_part(part, 10)
    assert str(raised.value).startswith("cannot prepare a-model.gguf.part: ")


def test_a_transport_error_while_streaming_is_masked_and_described() -> None:
    """
    A failure during the body GET hides the token and names the error type.

    :returns: None; a pass means the message has `***` and the error type
        but not the token.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.router.get(f"{CDN_URL}/{SOURCE.file}").mock(
        side_effect=httpx.ConnectError(f"failed with {TOKEN}")
    )
    store = HttpModelStore(
        rig.directory,
        base_url=BASE_URL,
        token=TOKEN,
        client=rig.hub.client(),
    )
    with pytest.raises(SourceUnavailable) as raised:
        list(store.download(SOURCE))
    message = str(raised.value)
    assert TOKEN not in message
    assert "ConnectError: failed with ***" in message


def test_progress_is_reported_once_per_chunk() -> None:
    """
    Each update covers at most the configured chunk size, and names the file.

    :returns: None; a pass means every chunk gives its own update.
    :rtype: None
    """
    rig = HttpStoreRig(chunk_bytes=CHUNK_BYTES)
    rig.seed_good(SOURCE, CONTENT)
    updates = list(rig.store.download(SOURCE))
    expected = [
        min(offset + CHUNK_BYTES, len(CONTENT))
        for offset in range(0, len(CONTENT), CHUNK_BYTES)
    ]
    assert [u.downloaded_bytes for u in updates] == expected
    assert {u.name for u in updates} == {SOURCE.file}


def test_a_short_body_message_names_the_file_and_the_counts() -> None:
    """
    The early end of a body says which file and how many bytes arrived.

    :returns: None; a pass means the message is exact.
    :rtype: None
    """
    rig = HttpStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.hub.router.get(f"{CDN_URL}/{SOURCE.file}").mock(
        return_value=httpx.Response(200, content=CONTENT[:50])
    )
    with pytest.raises(SourceUnavailable) as raised:
        list(rig.store.download(SOURCE))
    expected = f"{SOURCE.file}: body ended at 50 of {len(CONTENT)} bytes"
    assert str(raised.value) == expected


def test_write_part_disk_error_names_the_part_file(tmp_path: Path) -> None:
    """
    A part file that cannot be opened gives a message naming it.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the message starts with `cannot write`
        and the part name.
    :rtype: None
    """
    link = HttpLink(httpx.Client(), BASE_URL, None, CHUNK_BYTES)
    part = tmp_path / "missing-dir" / "a-model.gguf.part"
    response = httpx.Response(200, content=CONTENT)
    with pytest.raises(ModelStoreError) as raised:
        list(write_part(link, remote_of(CONTENT), part, 0, response))
    assert str(raised.value).startswith("cannot write a-model.gguf.part: ")
    link.client.close()


def test_verify_part_tolerates_a_part_that_is_already_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A mismatch is still reported when the part file vanished meanwhile.

    :param Path tmp_path: A temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Replaces the hashing step.
    :returns: None; a pass means ChecksumMismatch, not FileNotFoundError.
    :rtype: None
    """
    part = tmp_path / "a-model.gguf.part"

    def fail(*_: object) -> None:
        raise ChecksumMismatch(SOURCE.file, DIGEST, "1" * 64)

    monkeypatch.setattr(part_files, "verify", fail)
    with pytest.raises(ChecksumMismatch):
        verify_part(part, remote_of(CONTENT))


def test_replace_file_error_names_the_part_file(tmp_path: Path) -> None:
    """
    A rename that fails gives a message naming the part file.

    :param Path tmp_path: A temporary directory.
    :returns: None; a pass means the message starts with `cannot rename`
        and the part name.
    :rtype: None
    """
    part = tmp_path / "a-model.gguf.part"
    with pytest.raises(ModelStoreError) as raised:
        replace_file(part, tmp_path / "a-model.gguf")
    assert str(raised.value).startswith("cannot rename a-model.gguf.part: ")
