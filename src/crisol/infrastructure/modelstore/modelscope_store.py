"""A ModelStore that reads GGUF files from ModelScope over plain HTTPS.

ModelScope (modelscope.cn) has no documented API; this adapter uses the
calls its website makes, found by the research note
`docs/research/second-gguf-provider.md` and ADR-0043:

- `GET /api/v1/models/<repo>/repo/files?Revision=<rev>&Recursive=true`
  lists the files with `Size` and `Sha256`;
- `GET /api/v1/models/<repo>` gives the model record, with its `License`;
- `GET /models/<repo>/resolve/<rev>/<file>` answers 302 to a signed CDN URL.

A file whose list entry has no valid SHA-256 is refused: the store never
downloads a file it cannot verify. Every transport error and every 4xx or
5xx is `SourceUnavailable`. There is no account and no token.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from crisol.domain.errors import ModelStoreError, SourceUnavailable
from crisol.domain.model_files import (
    LOWER_HEX,
    SHA256_LENGTH,
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
)
from crisol.infrastructure.modelstore.http_store import default_client
from crisol.infrastructure.modelstore.part_files import (
    DEFAULT_CHUNK_BYTES,
    list_model_files,
    remove_model_file,
)

DEFAULT_BASE_URL = "https://modelscope.cn"
FIRST_ERROR_STATUS = 400


class ModelScopeModelStore:
    """
    A `ModelStore` over a models directory and ModelScope.

    :ivar Path directory: Where finished files and `.part` files live.
    """

    def __init__(
        self,
        directory: Path,
        base_url: str = DEFAULT_BASE_URL,
        chunk_bytes: int = DEFAULT_CHUNK_BYTES,
        client: httpx.Client | None = None,
    ) -> None:
        """
        Build the store. Nothing is read or created yet.

        :param Path directory: The models directory.
        :param str base_url: The ModelScope URL, no trailing slash needed.
        :param int chunk_bytes: Bytes read and reported per update, at
            least 1.
        :param httpx.Client | None client: The HTTP client. None builds one
            with a short connect timeout.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If chunk_bytes is less than 1.
        """
        if chunk_bytes < 1:
            raise ValueError("chunk_bytes must be at least 1")
        self.directory = directory
        self._base_url = base_url.rstrip("/")
        self._chunk_bytes = chunk_bytes
        self._client = client or default_client()

    def files(self) -> tuple[ModelFile, ...]:
        """
        List the finished `.gguf` files, sorted by name.

        :returns: The files, empty when the directory is missing.
        :rtype: tuple[ModelFile, ...]
        """
        return list_model_files(self.directory)

    def inspect(self, source: ModelSource) -> RemoteFile:
        """
        Read size and SHA-256 of a file from the repository's file list.

        :param ModelSource source: The source to inspect, with a ModelScope
            revision (`master` for the default branch).
        :returns: What ModelScope says about the file.
        :rtype: RemoteFile
        :raises SourceUnavailable: On a connection error, a 4xx/5xx, a
            failed envelope or a file that is not listed.
        :raises ModelStoreError: If the reply is unreadable or the entry
            has no valid size or SHA-256.
        """
        url = files_url(self._base_url, source)
        data = get_data(self._client, url)
        return remote_from_list(source, data)

    def licence(self, source: ModelSource) -> str | None:
        """
        Read the licence of the model record, no download.

        :param ModelSource source: The source whose record is read.
        :returns: The licence in lower case, or None when it is empty.
        :rtype: str | None
        :raises SourceUnavailable: On a connection error or a 4xx/5xx.
        :raises ModelStoreError: If the reply is not a model record.
        """
        data = get_data(self._client, record_url(self._base_url, source))
        licence = data.get("License")
        if licence is not None and not isinstance(licence, str):
            raise ModelStoreError("ModelScope gave an unreadable licence")
        text = (licence or "").strip().lower()
        return text or None

    def download(self, source: ModelSource) -> Iterator[Progress]:
        """
        Not implemented yet.

        :param ModelSource source: The source to download.
        :returns: Nothing.
        :rtype: Iterator[Progress]
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError(source.file)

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


def files_url(base_url: str, source: ModelSource) -> str:
    """
    Build the file list URL of a source's repository and revision.

    :param str base_url: The ModelScope URL without a trailing slash.
    :param ModelSource source: The source.
    :returns: The URL; the revision is percent-encoded.
    :rtype: str
    """
    revision = quote(source.revision, safe="")
    return (
        f"{base_url}/api/v1/models/{source.repo}/repo/files"
        f"?Revision={revision}&Recursive=true"
    )


def record_url(base_url: str, source: ModelSource) -> str:
    """
    Build the model record URL of a source's repository.

    :param str base_url: The ModelScope URL without a trailing slash.
    :param ModelSource source: The source.
    :returns: The URL.
    :rtype: str
    """
    return f"{base_url}/api/v1/models/{source.repo}"


def get_data(client: httpx.Client, url: str) -> dict[str, Any]:
    """
    GET a ModelScope API URL and return the `Data` member.

    :param httpx.Client client: The HTTP client.
    :param str url: The API URL.
    :returns: The `Data` object.
    :rtype: dict[str, Any]
    :raises SourceUnavailable: On a transport error, a 4xx/5xx or an
        envelope that says it failed.
    :raises ModelStoreError: If the body is not the expected JSON.
    """
    try:
        response = client.get(url)
    except httpx.HTTPError as error:
        raise unavailable(error) from None
    if response.status_code >= FIRST_ERROR_STATUS:
        raise SourceUnavailable(
            f"ModelScope answered HTTP {response.status_code} for "
            f"{response.request.url.path}"
        )
    return read_envelope(response)


def read_envelope(response: httpx.Response) -> dict[str, Any]:
    """
    Check the `Success` flag of a reply and give its `Data` object.

    :param httpx.Response response: A 2xx reply.
    :returns: The `Data` object.
    :rtype: dict[str, Any]
    :raises SourceUnavailable: If `Success` is false; the message carries
        ModelScope's own `Message`.
    :raises ModelStoreError: If the body is not a JSON object with a
        `Data` object.
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise ModelStoreError("ModelScope gave an unreadable reply")
    if body.get("Success") is False:
        reason = body.get("Message", "no reason given")
        raise SourceUnavailable(f"ModelScope refused the request: {reason}")
    data = body.get("Data")
    if not isinstance(data, dict):
        raise ModelStoreError("ModelScope gave an unreadable reply")
    return data


def remote_from_list(source: ModelSource, data: dict[str, Any]) -> RemoteFile:
    """
    Find the source's file in a file list and describe it.

    :param ModelSource source: The source.
    :param dict[str, Any] data: The `Data` object of the file list.
    :returns: The remote file.
    :rtype: RemoteFile
    :raises SourceUnavailable: If the file is not listed.
    :raises ModelStoreError: If the entry has no valid size or SHA-256.
    """
    entries = data.get("Files")
    if not isinstance(entries, list):
        raise ModelStoreError("ModelScope gave an unreadable file list")
    for entry in entries:
        if isinstance(entry, dict) and entry.get("Path") == source.file:
            return remote_from_entry(source, entry)
    raise SourceUnavailable(
        f"{source.file} is not in {source.repo} at {source.revision}"
    )


def remote_from_entry(
    source: ModelSource, entry: dict[str, Any]
) -> RemoteFile:
    """
    Read size and SHA-256 from one file list entry.

    :param ModelSource source: The source.
    :param dict[str, Any] entry: The entry with `Size` and `Sha256`.
    :returns: The remote file.
    :rtype: RemoteFile
    :raises ModelStoreError: If a value is missing or malformed; the
        message says the SHA-256 cannot be obtained.
    """
    size = entry.get("Size")
    digest = entry.get("Sha256")
    if (
        isinstance(size, int)
        and not isinstance(size, bool)
        and size >= 1
        and isinstance(digest, str)
        and is_hex_digest(digest.lower())
    ):
        return RemoteFile(source, size, digest.lower())
    raise ModelStoreError(
        f"cannot obtain the SHA-256 of {source.file}: ModelScope listed no "
        "valid Size and Sha256"
    )


def is_hex_digest(text: str) -> bool:
    """
    Tell whether text is 64 lowercase hexadecimal characters.

    :param str text: The text.
    :returns: True for a SHA-256 digest.
    :rtype: bool
    """
    return len(text) == SHA256_LENGTH and set(text) <= LOWER_HEX


def unavailable(error: httpx.HTTPError) -> SourceUnavailable:
    """
    Describe a transport error.

    :param httpx.HTTPError error: What httpx raised.
    :returns: The domain error.
    :rtype: SourceUnavailable
    """
    text = f"{type(error).__name__}: {error}"
    return SourceUnavailable(f"cannot reach ModelScope ({text})")
