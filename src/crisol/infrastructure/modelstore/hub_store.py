"""A ModelStore that downloads GGUF files with `huggingface_hub`.

This adapter is optional (ADR-0026): install it with `pip install
'crisol-ai[hf]'`. The library is imported lazily, inside `load_hub`, so this
module imports without it and the default install stays small. If the
library is missing, the first use raises `ModelStoreError` with the install
command. There is no fallback to `HttpModelStore`.

`read_head` asks the library for the file URL (`hf_hub_url`) and sends the
ranged GET itself with httpx, because the library has no ranged read. The
token goes only in the `Authorization` header.

`inspect` asks `HfApi.get_paths_info` for the size and LFS SHA-256 without
downloading. `download` runs `hf_hub_download(local_dir=...)` in a thread and
reports the size of the library's `.incomplete` file as progress, since the
library has no progress callback. The SHA-256 is always checked here after
the download, and the file is deleted on a mismatch. The library keeps its
bookkeeping in `<directory>/.cache/huggingface/`; `files()` lists only plain
`*.gguf` files, so that folder is never listed.

The file is ordered constants, classes, then functions.
"""

import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.hub_url import is_hugging_face_url
from crisol.domain.model_files import (
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
    licence_from_tags,
    require_length,
    require_pinned,
)
from crisol.infrastructure.modelstore.http_store import (
    auth_headers,
    default_client,
    masked_error,
    raise_for_status,
    read_prefix,
)
from crisol.infrastructure.modelstore.part_files import (
    done_progress,
    is_complete,
    list_model_files,
    open_https_stream,
    remove_model_file,
    verify,
    verify_part,
)

DEFAULT_POLL_SECONDS = 0.5
DEFAULT_ENDPOINT = "https://huggingface.co"
INSTALL_HINT = "pip install 'crisol-ai[hf]'"
INCOMPLETE_FOLDER = Path(".cache") / "huggingface" / "download"
INCOMPLETE_SUFFIX = ".incomplete"


@dataclass(frozen=True, slots=True)
class HubSetup:
    """
    What a library download needs.

    :ivar ModuleType hub: The `huggingface_hub` module.
    :ivar Path directory: The models directory.
    :ivar str | bool | None token: The library's `token=` value: the
        token, None, or False for no token at all.
    :ivar float poll_seconds: How often progress is reported.
    """

    hub: ModuleType
    directory: Path
    token: str | bool | None
    poll_seconds: float


class HubModelStore:
    """
    A `ModelStore` over a models directory and the `huggingface_hub` library.

    :ivar Path directory: Where finished files live. The library also
        writes a hidden `.cache/huggingface/` folder inside it.
    """

    def __init__(
        self,
        directory: Path,
        token: str | None = None,
        poll_seconds: float = DEFAULT_POLL_SECONDS,
        hub_loader: Callable[[], ModuleType] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        """
        Build the store. Nothing is read, created or imported yet.

        :param Path directory: The models directory.
        :param str | None token: A hub token for gated repositories. It is
            only handed to the library and never put in an error message.
        :param float poll_seconds: How often progress is reported while the
            library downloads, above 0.
        :param Callable[[], ModuleType] | None hub_loader: Returns the
            `huggingface_hub` module. None imports the real one on first
            use.
        :param httpx.Client | None client: The HTTP client for
            `read_head`. None builds one with a short connect timeout.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If poll_seconds is not above 0.
        """
        if poll_seconds <= 0:
            raise ValueError("poll_seconds must be above 0")
        self.directory = directory
        self._token = token
        self._poll_seconds = poll_seconds
        self._load = hub_loader or load_hub
        self._client = client or default_client()

    def files(self) -> tuple[ModelFile, ...]:
        """
        List the finished `.gguf` files, sorted by name.

        The library's hidden `.cache` folder and other files are ignored.

        :returns: The files, empty when the directory is missing.
        :rtype: tuple[ModelFile, ...]
        """
        return list_model_files(self.directory)

    def inspect(self, source: ModelSource) -> RemoteFile:
        """
        Read size and LFS SHA-256 from the hub's metadata, no download.

        :param ModelSource source: The source to inspect.
        :returns: What the hub says about the file.
        :rtype: RemoteFile
        :raises SourceUnavailable: If the hub, the repository or the file
            cannot be reached or found.
        :raises ModelStoreError: If the library is not installed, or the
            file has no LFS SHA-256.
        """
        hub = self._load()
        token = library_token(hub, self._token)
        credential = library_credential(hub, self._token)
        entries = guard(token, lambda: path_info(hub, credential, source))
        return parse_remote_file(source, entries)

    def read_head(self, source: ModelSource, length: int) -> bytes:
        """
        Read the first bytes of a file with a ranged GET on its hub URL.

        :param ModelSource source: The source to read.
        :param int length: How many bytes, at least 1.
        :returns: The first `min(length, size)` bytes.
        :rtype: bytes
        :raises ValueError: If length is less than 1.
        :raises SourceUnavailable: If the hub cannot be reached or refuses.
        :raises ModelStoreError: If the library is not installed.
        """
        require_length(length)
        hub = self._load()
        token = library_token(hub, self._token)
        url: str = guard(token, lambda: file_url(hub, source))
        head: bytes = guard(
            token, lambda: get_head(self._client, token, url, length)
        )
        return head

    def licence(self, source: ModelSource) -> str | None:
        """
        Read the licence tag from the library's model info, no download.

        :param ModelSource source: The source whose card is read.
        :returns: The licence tag in lower case, or None for no tag.
        :rtype: str | None
        :raises SourceUnavailable: If the hub or the repository cannot be
            reached or found.
        :raises ModelStoreError: If the library is not installed.
        """
        hub = self._load()
        token = library_token(hub, self._token)
        credential = library_credential(hub, self._token)
        tags = guard(token, lambda: model_tags(hub, credential, source))
        return licence_from_tags(tags)

    def download(self, source: ModelSource) -> Iterator[Progress]:
        """
        Download a source with the library, then verify its SHA-256.

        A finished file of the right size is verified and then reported
        done without a new download; if it fails verification it is left
        in place. The done update always comes last, after the check.

        :param ModelSource source: The source to download.
        :returns: Progress updates in order; the last one is done.
        :rtype: Iterator[Progress]
        :raises SourceUnavailable: If the hub cannot be reached.
        :raises ChecksumMismatch: If the bytes do not match. The file is
            deleted.
        :raises ModelStoreError: If the library is not installed or the
            disk fails.
        """
        remote = self.inspect(source)
        require_pinned_or_drop(remote, self.directory)
        final = self.directory / source.file
        if is_complete(final, remote):
            verify(final, remote)
            yield done_progress(remote)
            return
        hub = self._load()
        credential = library_credential(hub, self._token)
        setup = HubSetup(hub, self.directory, credential, self._poll_seconds)
        yield from fetch(setup, remote)
        verify_part(final, remote)
        yield done_progress(remote)

    def remove(self, name: str) -> None:
        """
        Delete one finished model file.

        :param str name: The file name, as listed by `files()`.
        :returns: Nothing.
        :rtype: None
        :raises ModelFileNotFound: If no listed file has that name.
        :raises ModelStoreError: If the deletion fails.
        """
        remove_model_file(self.directory, name)


def load_hub() -> ModuleType:
    """
    Import `huggingface_hub`, the optional dependency.

    :returns: The module.
    :rtype: ModuleType
    :raises ModelStoreError: If it is not installed; the message gives the
        install command.
    """
    try:
        import huggingface_hub
    except ImportError:
        raise ModelStoreError(
            "the hub downloader needs huggingface_hub; install it with "
            f"{INSTALL_HINT}"
        ) from None
    return huggingface_hub


def parse_remote_file(source: ModelSource, entries: list[Any]) -> RemoteFile:
    """
    Read size and SHA-256 from the entries `get_paths_info` returned.

    :param ModelSource source: The inspected source.
    :param list[Any] entries: The library's answer for one path.
    :returns: The remote file.
    :rtype: RemoteFile
    :raises SourceUnavailable: If the file is not in the repository.
    :raises ModelStoreError: If the entry has no LFS SHA-256.
    """
    if not entries:
        raise SourceUnavailable(f"{source.repo}: no file {source.file}")
    entry = entries[0]
    lfs = getattr(entry, "lfs", None)
    if lfs is None:
        raise ModelStoreError(
            f"cannot obtain the SHA-256 of {source.file}: the hub has no "
            "LFS data for it (not an LFS file?)"
        )
    return RemoteFile(source, int(entry.size), str(lfs.sha256).lower())


def library_token(hub: ModuleType, token: str | None) -> str | None:
    """
    Keep the token only if the library will send it to Hugging Face.

    The library reads `HF_ENDPOINT` once, when it is first imported, so the
    endpoint it really uses is its own `constants.ENDPOINT`, whatever the
    environment says now. A library without that constant is the default.

    :param ModuleType hub: The `huggingface_hub` module.
    :param str | None token: The hub token, or None.
    :returns: The token, or None when the library's endpoint is not https
        on huggingface.co or a subdomain.
    :rtype: str | None
    """
    return token if uses_hugging_face(hub) else None


def library_credential(
    hub: ModuleType, token: str | None
) -> str | bool | None:
    """
    Build the `token=` value for a library call.

    For the library None means the ambient `HF_TOKEN` or a cached login;
    only False turns that off. So another endpoint gets False.

    :param ModuleType hub: The `huggingface_hub` module.
    :param str | None token: The hub token, or None.
    :returns: The token (or None) for a Hugging Face endpoint, else False.
    :rtype: str | bool | None
    """
    return token if uses_hugging_face(hub) else False


def uses_hugging_face(hub: ModuleType) -> bool:
    """
    Tell whether the library's cached endpoint is https Hugging Face.

    :param ModuleType hub: The `huggingface_hub` module.
    :returns: True for the default endpoint or https on huggingface.co.
    :rtype: bool
    """
    constants = getattr(hub, "constants", None)
    endpoint = getattr(constants, "ENDPOINT", DEFAULT_ENDPOINT)
    return is_hugging_face_url(str(endpoint))


def path_info(
    hub: ModuleType, token: str | bool | None, source: ModelSource
) -> list[Any]:
    """
    Ask the library for the metadata of one file.

    :param ModuleType hub: The `huggingface_hub` module.
    :param str | bool | None token: The `token=` value for the library.
    :param ModelSource source: The source.
    :returns: The library's entries for the path.
    :rtype: list[Any]
    """
    api = hub.HfApi(token=token)
    entries: list[Any] = api.get_paths_info(
        source.repo, [source.file], revision=source.revision
    )
    return entries


def model_tags(
    hub: ModuleType, token: str | bool | None, source: ModelSource
) -> list[str]:
    """
    Ask the library for the tags of one repository revision.

    :param ModuleType hub: The `huggingface_hub` module.
    :param str | bool | None token: The `token=` value for the library.
    :param ModelSource source: The source.
    :returns: The repository tags.
    :rtype: list[str]
    """
    api = hub.HfApi(token=token)
    info = api.model_info(source.repo, revision=source.revision)
    return [str(tag) for tag in info.tags or []]


def guard(token: str | None, call: Callable[[], Any]) -> Any:
    """
    Run a library call, turning its failures into domain errors.

    :param str | None token: The token to mask in messages, or None.
    :param Callable[[], Any] call: The library call.
    :returns: Whatever the call returns.
    :rtype: Any
    :raises SourceUnavailable: For any library or network failure. The
        token is masked in the message.
    """
    try:
        return call()
    except ModelStoreError:
        raise
    except Exception as error:
        raise hub_failure(token, error) from None


def hub_failure(token: str | None, error: Exception) -> SourceUnavailable:
    """
    Describe a library error without leaking the token.

    :param str | None token: The token to mask, or None.
    :param Exception error: What the library raised.
    :returns: The domain error.
    :rtype: SourceUnavailable
    """
    text = masked_error(token, error)
    return SourceUnavailable(f"the hub failed ({text})")


def file_url(hub: ModuleType, source: ModelSource) -> str:
    """
    Ask the library for the URL of one file.

    :param ModuleType hub: The `huggingface_hub` module.
    :param ModelSource source: The source.
    :returns: The file URL.
    :rtype: str
    """
    url: str = hub.hf_hub_url(
        repo_id=source.repo,
        filename=source.file,
        revision=source.revision,
    )
    return url


def get_head(
    client: httpx.Client, token: str | None, url: str, length: int
) -> bytes:
    """
    Send the ranged GET and keep the first `length` bytes.

    :param httpx.Client client: The HTTP client.
    :param str | None token: The hub token, or None.
    :param str url: The file URL.
    :param int length: How many bytes, at least 1.
    :returns: The bytes.
    :rtype: bytes
    :raises SourceUnavailable: On a 4xx/5xx reply or a redirect hop that
        is not https.
    """
    headers = auth_headers(token, {"Range": f"bytes=0-{length - 1}"})
    with open_https_stream(client, url, headers) as response:
        raise_for_status(response)
        return read_prefix(response, length)


def fetch(setup: HubSetup, remote: RemoteFile) -> Iterator[Progress]:
    """
    Run the library's download in a thread and report its progress.

    If the caller stops reading early the thread still finishes the
    download in the background.

    :param HubSetup setup: The library, directory, token and poll time.
    :param RemoteFile remote: The file to fetch.
    :returns: One update per poll and at least one in all, none of them
        done.
    :rtype: Iterator[Progress]
    :raises SourceUnavailable: If the hub cannot be reached.
    :raises ModelStoreError: If the library is not installed.
    """
    failures: list[BaseException] = []
    worker = threading.Thread(
        target=run_download,
        args=(setup, remote.source, failures),
        daemon=True,
    )
    worker.start()
    reached = 0
    running = True
    while running:
        worker.join(setup.poll_seconds)
        running = worker.is_alive()
        reached = max(reached, partial_bytes(setup.directory, remote))
        yield Progress(remote.source.file, reached, remote.size_bytes)
    if failures:
        raise failures[0]


def run_download(
    setup: HubSetup, source: ModelSource, failures: list[BaseException]
) -> None:
    """
    Thread body: download, and hand any failure to the caller.

    :param HubSetup setup: The library, directory, token and poll time.
    :param ModelSource source: The source to download.
    :param list[BaseException] failures: Receives the failure, if any.
    :returns: Nothing.
    :rtype: None
    """
    try:
        secret = setup.token if isinstance(setup.token, str) else None
        guard(secret, lambda: hub_download(setup, source))
    except BaseException as error:
        failures.append(error)


def hub_download(setup: HubSetup, source: ModelSource) -> None:
    """
    Call `hf_hub_download` into the models directory.

    :param HubSetup setup: The library, directory, token and poll time.
    :param ModelSource source: The source to download.
    :returns: Nothing.
    :rtype: None
    """
    setup.directory.mkdir(parents=True, exist_ok=True)
    setup.hub.hf_hub_download(
        repo_id=source.repo,
        filename=source.file,
        revision=source.revision,
        local_dir=setup.directory,
        token=setup.token,
    )


def require_pinned_or_drop(remote: RemoteFile, directory: Path) -> None:
    """
    Refuse a pin the hub does not declare and delete the partial file.

    :param RemoteFile remote: What the hub declared.
    :param Path directory: The models directory.
    :returns: Nothing.
    :rtype: None
    :raises ChecksumMismatch: If the pin differs; the library's
        `.incomplete` files of this file are gone.
    """
    try:
        require_pinned(remote)
    except ChecksumMismatch:
        folder = directory / INCOMPLETE_FOLDER
        pattern = f"{remote.source.file}*{INCOMPLETE_SUFFIX}"
        for path in folder.glob(pattern):
            path.unlink(missing_ok=True)
        raise


def partial_bytes(directory: Path, remote: RemoteFile) -> int:
    """
    Measure the library's `.incomplete` file for a source.

    The result stays below the total, so only the end of the download
    reports done.

    :param Path directory: The models directory.
    :param RemoteFile remote: The file being fetched.
    :returns: Bytes seen so far, at most `size_bytes - 1`.
    :rtype: int
    """
    folder = directory / INCOMPLETE_FOLDER
    pattern = f"{remote.source.file}*{INCOMPLETE_SUFFIX}"
    try:
        sizes = [path.stat().st_size for path in folder.glob(pattern)]
    except OSError:
        return 0
    return min(max(sizes, default=0), remote.size_bytes - 1)
