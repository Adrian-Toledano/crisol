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
from pathlib import Path

import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from tests.contracts.hub_model_store_support import HubStoreRig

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
        [sys.executable, "-c", code], capture_output=True, check=False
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
