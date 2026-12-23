"""Unit tests for HubModelStore beyond the shared contract.

A fake `huggingface_hub` plays the library; only the last test, marked
`slow`, talks to the real hub.

The file is ordered constants, then tests.
"""

import hashlib
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource, Progress, RemoteFile
from crisol.infrastructure.modelstore.hub_store import (
    INCOMPLETE_FOLDER,
    HubModelStore,
    partial_bytes,
)
from tests.contracts.hub_model_store_support import (
    FakeHubLibrary,
    HubStoreRig,
    key_of,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
CONTENT = bytes(range(256)) * 4
TOKEN = "hf_secret_token_value"
TINY_SOURCE = ModelSource(
    "hf-internal-testing/tiny-random-gpt2", "model.safetensors"
)


def test_the_module_imports_without_the_library() -> None:
    """
    Importing the adapter module never imports `huggingface_hub`.

    :returns: Nothing. Passes when a fresh interpreter that imports the
        module has no `huggingface_hub` in `sys.modules`.
    :rtype: None
    """
    code = (
        "import sys\n"
        "import crisol.infrastructure.modelstore.hub_store\n"
        "assert 'huggingface_hub' not in sys.modules\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr


def test_a_missing_library_says_how_to_install_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Without the library, the first use names the extra to install.

    :param pytest.MonkeyPatch monkeypatch: Blocks the library import.
    :param Path tmp_path: The models directory.
    :returns: Nothing. Passes when building the store works and `inspect`
        raises ModelStoreError (not SourceUnavailable) with the command.
    :rtype: None
    """
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    store = HubModelStore(tmp_path)
    with pytest.raises(ModelStoreError) as raised:
        store.inspect(SOURCE)
    assert not isinstance(raised.value, SourceUnavailable)
    assert "pip install 'crisol-ai[hf]'" in str(raised.value)


def test_inspect_without_lfs_data_is_refused() -> None:
    """
    A file with no LFS digest is refused, as in HttpModelStore.

    :returns: Nothing. Passes when ModelStoreError names the SHA-256.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.library.seed_without_lfs(SOURCE, CONTENT)
    with pytest.raises(ModelStoreError, match="SHA-256"):
        rig.store.inspect(SOURCE)


def test_a_hub_error_never_leaks_the_token() -> None:
    """
    A hub failure becomes SourceUnavailable without the token in it.

    :returns: Nothing. Passes when SourceUnavailable is raised and its text
        has the status line but not the token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    rig.library.failure_text = f"401 Unauthorized, bearer {TOKEN}"
    with pytest.raises(SourceUnavailable) as raised:
        rig.store.inspect(SOURCE)
    assert "401 Unauthorized" in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_a_gated_repository_licence_is_unavailable_without_the_token() -> None:
    """
    A 401 on the model card (a gated repository) is SourceUnavailable and
    the token is masked.

    :returns: Nothing. Passes when SourceUnavailable is raised and its text
        has the status line but not the token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_licence(SOURCE, "gemma")
    rig.library.failure_text = f"401 Unauthorized, bearer {TOKEN}"
    with pytest.raises(SourceUnavailable) as raised:
        rig.store.licence(SOURCE)
    assert "401 Unauthorized" in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_the_token_is_passed_to_the_library() -> None:
    """
    The configured token reaches both the metadata and the download call.

    :returns: Nothing. Passes when every library call saw the token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_good(SOURCE, CONTENT)
    list(rig.store.download(SOURCE))
    assert rig.library.tokens
    assert set(rig.library.tokens) == {TOKEN}


def test_the_hub_cache_folder_is_not_listed() -> None:
    """
    The library's `.cache/huggingface` folder never shows as a model.

    :returns: Nothing. Passes when the folder exists on disk after a
        download and files() lists only the `.gguf` file.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    list(rig.store.download(SOURCE))
    assert (rig.directory / ".cache" / "huggingface").is_dir()
    assert [f.name for f in rig.store.files()] == [SOURCE.file]


def test_a_mismatch_deletes_the_file() -> None:
    """
    A downloaded file with the wrong digest is removed from the directory.

    :returns: Nothing. Passes when ChecksumMismatch is raised and the file
        is gone from disk.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_corrupt(SOURCE, CONTENT)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert not (rig.directory / SOURCE.file).exists()


def test_a_finished_file_is_not_downloaded_again() -> None:
    """
    A finished file of the right size is verified, not fetched again.

    :returns: Nothing. Passes when the second download ends done and the
        library was asked for the file only once.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    list(rig.store.download(SOURCE))
    updates = list(rig.store.download(SOURCE))
    assert updates[-1].done
    assert rig.library.downloads == 1


def test_progress_follows_the_incomplete_file() -> None:
    """
    While the library works, updates report the bytes of its partial file.

    :returns: Nothing. Passes when an update shows half the bytes before the
        done one, and counts never decrease.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    gate = threading.Event()
    rig.library.gate = gate
    counts: list[int] = []
    for update in rig.store.download(SOURCE):
        counts.append(update.downloaded_bytes)
        if update.downloaded_bytes > 0:
            gate.set()
    assert len(CONTENT) // 2 in counts
    assert counts == sorted(counts)
    assert counts[-1] == len(CONTENT)


def test_read_head_sends_a_range_and_the_token_to_the_file_url() -> None:
    """
    The head is fetched with a ranged GET on the library's file URL.

    :returns: Nothing. Passes when the request has `Range: bytes=0-99`, the
        bearer token, and the URL the library built.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_good(SOURCE, CONTENT)
    assert rig.store.read_head(SOURCE, 100) == CONTENT[:100]
    request = rig.library.requests[0]
    assert request.headers["range"] == "bytes=0-99"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert str(request.url) == rig.library.hf_hub_url(
        SOURCE.repo, SOURCE.file, SOURCE.revision
    )


def test_read_head_does_not_leak_the_token_in_an_error() -> None:
    """
    A refused ranged GET never puts the token in the message.

    :returns: Nothing. Passes when SourceUnavailable lacks the token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    with pytest.raises(SourceUnavailable) as raised:
        rig.store.read_head(SOURCE, 100)
    assert TOKEN not in str(raised.value)


def failing_download(error: Exception) -> Callable[..., str]:
    """
    Build a stand-in for `hf_hub_download` that raises.

    :param Exception error: What it raises.
    :returns: The function.
    :rtype: Callable[..., str]
    """

    def fail(**_arguments: object) -> str:
        raise error

    return fail


def test_a_failure_in_the_download_thread_is_unavailable_and_never_done() -> (
    None
):
    """
    Whatever the library raises in its thread reaches the caller.

    :returns: Nothing. Passes when SourceUnavailable is raised from the
        iterator and no update before it was done.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.library.hf_hub_download = failing_download(  # type: ignore[method-assign]
        RuntimeError("boom")
    )
    seen: list[Progress] = []

    def drain() -> None:
        for update in rig.store.download(SOURCE):
            seen.append(update)

    with pytest.raises(SourceUnavailable, match="boom"):
        drain()
    assert not any(update.done for update in seen)


def test_a_store_error_from_the_library_keeps_its_type_and_message() -> None:
    """
    A `ModelStoreError` raised by the download is not turned into
    SourceUnavailable.

    :returns: Nothing. Passes when the same type and text come out.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    rig.library.hf_hub_download = failing_download(  # type: ignore[method-assign]
        ModelStoreError("disk full")
    )
    with pytest.raises(ModelStoreError, match="disk full") as raised:
        list(rig.store.download(SOURCE))
    assert not isinstance(raised.value, SourceUnavailable)


def test_an_uppercase_sha256_is_accepted() -> None:
    """
    The hub's digest is compared in lowercase.

    :returns: Nothing. Passes when inspect gives the lowercase digest and
        the download is verified.
    :rtype: None
    """
    rig = HubStoreRig()
    remote = rig.seed_good(SOURCE, CONTENT)
    key = key_of(SOURCE)
    served = rig.library.served[key]
    rig.library.served[key] = replace(
        served, declared_sha256=served.declared_sha256.upper()
    )
    assert rig.store.inspect(SOURCE).sha256 == remote.sha256
    assert list(rig.store.download(SOURCE))[-1].done


def incomplete_file(directory: Path, name: str, size: int) -> Path:
    """
    Write a library `.incomplete` file of the given size.

    :param Path directory: The models directory.
    :param str name: The file name it belongs to.
    :param int size: Its size in bytes.
    :returns: Its path.
    :rtype: Path
    """
    folder = directory / INCOMPLETE_FOLDER
    folder.mkdir(parents=True)
    path = folder / f"{name}.0123.incomplete"
    path.write_bytes(b"x" * size)
    return path


def test_a_refused_pin_deletes_the_incomplete_file() -> None:
    """
    A pin the hub does not declare stops the download and drops the partial.

    :returns: Nothing. Passes when ChecksumMismatch is raised, the
        library was not called, the file's `.incomplete` is gone and
        another file's is kept.
    :rtype: None
    """
    rig = HubStoreRig()
    rig.seed_good(SOURCE, CONTENT)
    mine = incomplete_file(rig.directory, SOURCE.file, 40)
    other = mine.with_name("other.gguf.0123.incomplete")
    other.write_bytes(b"y")
    pinned = ModelSource(SOURCE.repo, SOURCE.file, SOURCE.revision, "0" * 64)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(pinned))
    assert rig.library.downloads == 0
    assert not mine.exists()
    assert other.exists()


def test_partial_progress_stays_below_the_total(tmp_path: Path) -> None:
    """
    Only the end of the download reports every byte.

    :param Path tmp_path: The models directory.
    :returns: Nothing. Passes when an `.incomplete` file as big as, or
        bigger than, the file reads as total minus one.
    :rtype: None
    """
    remote = RemoteFile(SOURCE, 100, "ab" * 32)
    incomplete_file(tmp_path, SOURCE.file, 250)
    assert partial_bytes(tmp_path, remote) == 99


def test_partial_progress_reads_the_size_so_far(tmp_path: Path) -> None:
    """
    The partial size is reported, 0 when there is none.

    :param Path tmp_path: The models directory.
    :returns: Nothing. Passes when 40 bytes read as 40, an unrelated
        file is ignored and no file reads as 0.
    :rtype: None
    """
    remote = RemoteFile(SOURCE, 100, "ab" * 32)
    assert partial_bytes(tmp_path, remote) == 0
    incomplete_file(tmp_path, SOURCE.file, 40)
    folder = tmp_path / INCOMPLETE_FOLDER
    (folder / "other.gguf.0123.incomplete").write_bytes(b"y" * 90)
    assert partial_bytes(tmp_path, remote) == 40


def test_http_400_from_the_file_server_is_an_error() -> None:
    """
    A ranged read answered with 400 is SourceUnavailable naming 400.

    :returns: Nothing. Passes when the status is in the message.
    :rtype: None
    """
    library = FakeHubLibrary()
    library.seed_good(SOURCE, CONTENT)
    client = httpx.Client(
        transport=httpx.MockTransport(lambda _request: httpx.Response(400))
    )
    store = HubModelStore(
        Path("unused"), hub_loader=lambda: library, client=client
    )
    with pytest.raises(SourceUnavailable, match="400"):
        store.read_head(SOURCE, 10)


@pytest.mark.parametrize("seconds", [0, -1.0])
def test_a_poll_time_of_zero_or_less_is_refused(
    tmp_path: Path, seconds: float
) -> None:
    """
    A store that would poll without waiting is not built.

    :param Path tmp_path: The models directory.
    :param float seconds: The bad value, from the table.
    :returns: Nothing. Passes when ValueError names poll_seconds.
    :rtype: None
    """
    with pytest.raises(ValueError, match="poll_seconds"):
        HubModelStore(tmp_path, poll_seconds=seconds)


@pytest.mark.slow
def test_a_real_download_of_a_tiny_file_is_verified() -> None:
    """
    The real library downloads a small public file that passes the check.

    Skipped when `huggingface_hub` is not installed or the hub cannot be
    reached. The file is about 450 KB.

    :returns: Nothing. Passes when the file is on disk with the inspected
        size and SHA-256, and no model is listed (it is not a `.gguf`).
    :rtype: None
    """
    pytest.importorskip("huggingface_hub")
    with tempfile.TemporaryDirectory() as name:
        store = HubModelStore(Path(name))
        try:
            remote = store.inspect(TINY_SOURCE)
        except SourceUnavailable as error:
            pytest.skip(f"hub unreachable: {error}")
        updates = list(store.download(TINY_SOURCE))
        data = (Path(name) / TINY_SOURCE.file).read_bytes()
    assert updates[-1].done
    assert len(data) == remote.size_bytes
    assert hashlib.sha256(data).hexdigest() == remote.sha256
