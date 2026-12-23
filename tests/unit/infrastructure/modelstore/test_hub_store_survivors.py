"""Tests that pin the details of the hub adapter that mutation testing found.

Each test fixes one observable detail: an exact message, an argument handed
to the library, the token a call may use, or a filesystem race.

The file is ordered constants, classes, then tests.
"""

import io
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar, cast

import httpx
import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore.hub_store import (
    HubModelStore,
    HubSetup,
    fetch,
    hub_download,
    library_token,
    load_hub,
    model_tags,
    parse_remote_file,
    partial_bytes,
    require_pinned_or_drop,
)
from crisol.infrastructure.modelstore.part_files import (
    DEFAULT_CHUNK_BYTES,
    hash_file,
)
from tests.contracts.hub_model_store_support import HubStoreRig

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
CONTENT = bytes(range(256)) * 4
TOKEN = "hf_secret_token_value"
OTHER_ENDPOINT = SimpleNamespace(ENDPOINT="https://hf-mirror.test")
GHOST_NAME = "a-model.gguf.0123.incomplete"
POLL_SECONDS = 0.005


class RecordingThread(threading.Thread):
    """
    A thread that records the keyword arguments it was built with.

    :cvar list[dict[str, Any]] built: One entry per thread built.
    """

    built: ClassVar[list[dict[str, Any]]] = []

    def __init__(self, **keywords: Any) -> None:
        """
        Record the arguments and build a real thread.

        :param Any keywords: The arguments of `threading.Thread`.
        :returns: Nothing.
        :rtype: None
        """
        RecordingThread.built.append(keywords)
        super().__init__(**keywords)


class GhostFolder:
    """
    A folder whose glob lists one file that is gone by the time it is used.

    :ivar Path ghost: The listed file, which does not exist.
    """

    def __init__(self, ghost: Path) -> None:
        """
        Remember the ghost.

        :param Path ghost: A path that does not exist.
        :returns: Nothing.
        :rtype: None
        """
        self.ghost = ghost

    def glob(self, _pattern: str) -> list[Path]:
        """
        List the ghost whatever the pattern.

        :param str _pattern: Ignored.
        :returns: The ghost.
        :rtype: list[Path]
        """
        return [self.ghost]


class GhostDirectory:
    """
    A models directory whose incomplete folder holds a ghost file.

    :ivar GhostFolder folder: What `directory / anything` gives.
    """

    def __init__(self, ghost: Path) -> None:
        """
        Build the folder.

        :param Path ghost: A path that does not exist.
        :returns: Nothing.
        :rtype: None
        """
        self.folder = GhostFolder(ghost)

    def __truediv__(self, _other: object) -> GhostFolder:
        """
        Give the ghost folder.

        :param object _other: Ignored.
        :returns: The folder.
        :rtype: GhostFolder
        """
        return self.folder


class ReadSizes:
    """
    A file object that records the size of every read.

    :ivar list[int | None] sizes: The `size` argument of each read.
    """

    def __init__(self, content: bytes) -> None:
        """
        Wrap some bytes.

        :param bytes content: What the file holds.
        :returns: Nothing.
        :rtype: None
        """
        self.sizes: list[int | None] = []
        self._stream = io.BytesIO(content)

    def read(self, size: int | None = None) -> bytes:
        """
        Record the size and read.

        :param int | None size: How many bytes were asked for.
        :returns: The bytes.
        :rtype: bytes
        """
        self.sizes.append(size)
        return self._stream.read(size)

    def __enter__(self) -> "ReadSizes":
        """
        Enter the context.

        :returns: Itself.
        :rtype: ReadSizes
        """
        return self

    def __exit__(self, *_error: object) -> None:
        """
        Leave the context.

        :param object _error: Ignored.
        :returns: Nothing.
        :rtype: None
        """


def library_with_endpoint(endpoint: SimpleNamespace | None) -> ModuleType:
    """
    Build a bare library object with a cached endpoint.

    :param SimpleNamespace | None endpoint: Its `constants`, or None.
    :returns: The stand-in module.
    :rtype: ModuleType
    """
    library = ModuleType("huggingface_hub")
    if endpoint is not None:
        cast(Any, library).constants = endpoint
    return library


def rig_on_other_endpoint() -> HubStoreRig:
    """
    Build a rig whose library cached a non-Hugging-Face endpoint.

    :returns: A rig with a token and one good file seeded.
    :rtype: HubStoreRig
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_good(SOURCE, CONTENT)
    cast(Any, rig.library).constants = OTHER_ENDPOINT
    return rig


def failing(error: Exception) -> Any:
    """
    Build a function that raises whatever it is called with.

    :param Exception error: What it raises.
    :returns: The function.
    :rtype: Any
    """

    def fail(*_arguments: object, **_keywords: object) -> str:
        raise error

    return fail


def test_a_poll_time_message_says_what_is_needed(tmp_path: Path) -> None:
    """
    The refusal of a bad poll time has the exact sentence.

    :param Path tmp_path: The models directory.
    :returns: Nothing. Passes when the message is the full sentence.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^poll_seconds must be above 0$"):
        HubModelStore(tmp_path, poll_seconds=0)


def test_a_missing_library_message_names_the_downloader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The missing-library error says what needs the library.

    :param pytest.MonkeyPatch monkeypatch: Blocks the library import.
    :returns: Nothing. Passes when the message is exact, with the hint.
    :rtype: None
    """
    monkeypatch.setitem(__import__("sys").modules, "huggingface_hub", None)
    with pytest.raises(ModelStoreError) as raised:
        load_hub()
    assert str(raised.value) == (
        "the hub downloader needs huggingface_hub; install it with "
        "pip install 'crisol-ai[hf]'"
    )


def test_no_entry_says_which_file_is_missing() -> None:
    """
    An empty answer names the repository and the file.

    :returns: Nothing. Passes when the message is exact.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable) as raised:
        parse_remote_file(SOURCE, [])
    assert str(raised.value) == f"{SOURCE.repo}: no file {SOURCE.file}"


def test_an_entry_without_an_lfs_field_is_refused_with_the_sentence() -> None:
    """
    An entry with no `lfs` attribute at all is the same refusal as `None`.

    :returns: Nothing. Passes when ModelStoreError has the exact message.
    :rtype: None
    """
    entry = SimpleNamespace(path=SOURCE.file, size=3)
    with pytest.raises(ModelStoreError) as raised:
        parse_remote_file(SOURCE, [entry])
    assert str(raised.value) == (
        f"cannot obtain the SHA-256 of {SOURCE.file}: the hub has no "
        "LFS data for it (not an LFS file?)"
    )


def test_the_token_is_kept_only_for_a_hugging_face_library() -> None:
    """
    The token survives for the default endpoint, not for another one.

    :returns: Nothing. Passes when a library with a mirror endpoint gives
        None and one without the constant gives the token.
    :rtype: None
    """
    other = library_with_endpoint(OTHER_ENDPOINT)
    default = library_with_endpoint(None)
    assert library_token(other, TOKEN) is None
    assert library_token(default, TOKEN) == TOKEN


def test_model_tags_asks_for_the_pinned_revision() -> None:
    """
    The model info is read for the source revision.

    :returns: Nothing. Passes when the library got repository and revision.
    :rtype: None
    """
    calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    class Api:
        def __init__(self, token: object = None) -> None:
            pass

        def model_info(self, *args: Any, **keywords: Any) -> Any:
            calls.append((args, keywords))
            return SimpleNamespace(tags=["gguf"])

    hub = ModuleType("huggingface_hub")
    cast(Any, hub).HfApi = Api
    source = ModelSource(SOURCE.repo, SOURCE.file, "rev-7")
    assert model_tags(hub, None, source) == ["gguf"]
    assert calls == [((SOURCE.repo,), {"revision": "rev-7"})]


def test_read_head_sends_no_token_to_another_endpoint() -> None:
    """
    A library on a mirror gets no `Authorization` header from `read_head`.

    :returns: Nothing. Passes when the ranged request has no bearer token.
    :rtype: None
    """
    rig = rig_on_other_endpoint()
    rig.store.read_head(SOURCE, 10)
    assert "authorization" not in rig.library.requests[0].headers


def test_read_head_masks_the_token_when_the_url_lookup_fails() -> None:
    """
    A failure of `hf_hub_url` never shows the token.

    :returns: Nothing. Passes when SourceUnavailable has the mask and not
        the token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    cast(Any, rig.library).hf_hub_url = failing(RuntimeError(f"bad {TOKEN}"))
    with pytest.raises(SourceUnavailable) as raised:
        rig.store.read_head(SOURCE, 10)
    assert TOKEN not in str(raised.value)
    assert "RuntimeError: bad ***" in str(raised.value)


def test_read_head_masks_the_token_when_the_request_fails() -> None:
    """
    A failure of the ranged GET never shows the token.

    :returns: Nothing. Passes when SourceUnavailable has the mask and not
        the token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_good(SOURCE, CONTENT)
    error = RuntimeError(f"bad {TOKEN}")

    def refuse(_request: httpx.Request) -> httpx.Response:
        raise error

    store = HubModelStore(
        rig.directory,
        token=TOKEN,
        hub_loader=lambda: rig.library,
        client=httpx.Client(transport=httpx.MockTransport(refuse)),
    )
    with pytest.raises(SourceUnavailable) as raised:
        store.read_head(SOURCE, 10)
    assert TOKEN not in str(raised.value)
    assert "RuntimeError: bad ***" in str(raised.value)


def test_a_token_that_is_not_sent_is_not_masked() -> None:
    """
    On another endpoint the token is not in play, so the text is untouched.

    :returns: Nothing. Passes when inspect and licence keep the library's
        text as it is.
    :rtype: None
    """
    rig = rig_on_other_endpoint()
    rig.library.failure_text = f"401 Unauthorized, bearer {TOKEN}"
    expected = f"FakeHubHTTPError: 401 Unauthorized, bearer {TOKEN}"
    with pytest.raises(SourceUnavailable) as inspected:
        rig.store.inspect(SOURCE)
    with pytest.raises(SourceUnavailable) as licensed:
        rig.store.licence(SOURCE)
    assert expected in str(inspected.value)
    assert expected in str(licensed.value)


def test_the_download_thread_is_a_daemon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The worker never keeps the process alive.

    :param pytest.MonkeyPatch monkeypatch: Swaps in the recording thread.
    :returns: Nothing. Passes when the thread was built with daemon=True.
    :rtype: None
    """
    RecordingThread.built = []
    monkeypatch.setattr(threading, "Thread", RecordingThread)
    rig = HubStoreRig()
    remote = rig.seed_good(SOURCE, CONTENT)
    setup = HubSetup(rig.library, rig.directory, None, POLL_SECONDS)
    list(fetch(setup, remote))
    assert [item["daemon"] for item in RecordingThread.built] == [True]


def test_fetch_starts_at_zero_and_names_the_file() -> None:
    """
    Without an incomplete file the updates say 0 bytes of the right file.

    :returns: Nothing. Passes when every update has the file name, 0 bytes
        and the full size as total.
    :rtype: None
    """
    rig = HubStoreRig()
    remote = rig.seed_good(SOURCE, CONTENT)
    setup = HubSetup(rig.library, rig.directory, None, POLL_SECONDS)
    updates = list(fetch(setup, remote))
    assert updates
    assert {u.name for u in updates} == {SOURCE.file}
    assert {u.downloaded_bytes for u in updates} == {0}
    assert {u.total_bytes for u in updates} == {len(CONTENT)}


def test_a_download_failure_masks_the_token() -> None:
    """
    The thread failure carries the mask, not the token.

    :returns: Nothing. Passes when SourceUnavailable has `***` and no
        token.
    :rtype: None
    """
    rig = HubStoreRig(token=TOKEN)
    rig.seed_good(SOURCE, CONTENT)
    cast(Any, rig.library).hf_hub_download = failing(
        RuntimeError(f"bad {TOKEN}")
    )
    with pytest.raises(SourceUnavailable) as raised:
        list(rig.store.download(SOURCE))
    assert TOKEN not in str(raised.value)
    assert "RuntimeError: bad ***" in str(raised.value)


def test_a_download_on_another_endpoint_keeps_the_error_type() -> None:
    """
    With no token to mask (False for the library) a failure is still
    SourceUnavailable.

    :returns: Nothing. Passes when the failure has the library's text.
    :rtype: None
    """
    rig = rig_on_other_endpoint()
    cast(Any, rig.library).hf_hub_download = failing(RuntimeError("boom"))
    with pytest.raises(SourceUnavailable, match="RuntimeError: boom"):
        list(rig.store.download(SOURCE))


def test_hub_download_creates_missing_parent_folders(tmp_path: Path) -> None:
    """
    A models directory several levels deep is created whole.

    :param Path tmp_path: The base folder.
    :returns: Nothing. Passes when the nested directory exists after the
        call and the library got it as `local_dir`.
    :rtype: None
    """
    seen: list[Path] = []
    hub = ModuleType("huggingface_hub")
    cast(Any, hub).hf_hub_download = lambda **kw: seen.append(kw["local_dir"])
    nested = tmp_path / "one" / "two"
    hub_download(HubSetup(hub, nested, None, POLL_SECONDS), SOURCE)
    assert nested.is_dir()
    assert seen == [nested]


def test_a_second_download_into_an_existing_folder_works(
    tmp_path: Path,
) -> None:
    """
    An existing models directory is not an error.

    :param Path tmp_path: The models directory, already there.
    :returns: Nothing. Passes when the call raises nothing.
    :rtype: None
    """
    hub = ModuleType("huggingface_hub")
    cast(Any, hub).hf_hub_download = lambda **_kw: None
    hub_download(HubSetup(hub, tmp_path, None, POLL_SECONDS), SOURCE)


def test_a_partial_file_that_vanished_is_not_an_error(tmp_path: Path) -> None:
    """
    A file listed and then removed by the library does not stop the refusal.

    :param Path tmp_path: Holds the path that does not exist.
    :returns: Nothing. Passes when ChecksumMismatch still comes out.
    :rtype: None
    """
    directory = cast(Path, GhostDirectory(tmp_path / GHOST_NAME))
    remote = RemoteFile(
        ModelSource(SOURCE.repo, SOURCE.file, sha256="0" * 64),
        10,
        "ab" * 32,
    )
    with pytest.raises(ChecksumMismatch):
        require_pinned_or_drop(remote, directory)


def test_a_partial_file_that_vanished_reads_as_zero(tmp_path: Path) -> None:
    """
    Progress for a file that disappears between listing and stat is 0.

    :param Path tmp_path: Holds the path that does not exist.
    :returns: Nothing. Passes when the size is exactly 0.
    :rtype: None
    """
    directory = cast(Path, GhostDirectory(tmp_path / GHOST_NAME))
    remote = RemoteFile(SOURCE, 100, "ab" * 32)
    assert partial_bytes(directory, remote) == 0


def test_hash_file_reads_in_bounded_blocks(tmp_path: Path) -> None:
    """
    The digest is computed block by block, never the whole file at once.

    :param Path tmp_path: Holds the stand-in path's name.
    :returns: Nothing. Passes when every read asked for the block size.
    :rtype: None
    """
    stream = ReadSizes(b"abc")
    path = SimpleNamespace(
        name="f.gguf", open=lambda _mode: stream, parent=tmp_path
    )
    hash_file(cast(Path, path))
    assert stream.sizes
    assert set(stream.sizes) == {DEFAULT_CHUNK_BYTES}
