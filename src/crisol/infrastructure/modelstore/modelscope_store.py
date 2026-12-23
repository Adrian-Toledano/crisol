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
from contextlib import contextmanager
from dataclasses import dataclass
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
    require_length,
)
from crisol.infrastructure.modelstore.http_store import (
    default_client,
    read_prefix,
)
from crisol.infrastructure.modelstore.part_files import (
    DEFAULT_CHUNK_BYTES,
    PART_SUFFIX,
    done_progress,
    is_complete,
    list_model_files,
    prepare_part,
    remove_model_file,
    replace_file,
    require_pinned_or_drop,
    verify,
    verify_part,
    write_chunks,
)

DEFAULT_BASE_URL = "https://modelscope.cn"
FIRST_ERROR_STATUS = 400
PARTIAL_CONTENT = 206
RANGE_REFUSED = 416


@dataclass(frozen=True, slots=True)
class ModelScopeLink:
    """
    How to talk to ModelScope.

    :ivar httpx.Client client: The HTTP client.
    :ivar str base_url: The ModelScope URL without a trailing slash.
    :ivar int chunk_bytes: Bytes read and reported per update, at least 1.
    """

    client: httpx.Client
    base_url: str
    chunk_bytes: int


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
        self._link = ModelScopeLink(
            client or default_client(), base_url.rstrip("/"), chunk_bytes
        )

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
        url = files_url(self._link.base_url, source)
        data = get_data(self._link.client, url)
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
        url = record_url(self._link.base_url, source)
        data = get_data(self._link.client, url)
        licence = data.get("License")
        if licence is not None and not isinstance(licence, str):
            raise ModelStoreError("ModelScope gave an unreadable licence")
        text = (licence or "").strip().lower()
        return text or None

    def read_head(self, source: ModelSource, length: int) -> bytes:
        """
        Read the first bytes of a file with a ranged GET.

        A CDN that ignores `Range` answers 200; the body is cut off at
        `length` instead of being read to the end.

        :param ModelSource source: The source to read.
        :param int length: How many bytes, at least 1.
        :returns: The first `min(length, size)` bytes.
        :rtype: bytes
        :raises ValueError: If length is less than 1.
        :raises SourceUnavailable: On a connection error or a 4xx/5xx.
        """
        require_length(length)
        headers = {"Range": f"bytes=0-{length - 1}"}
        try:
            with open_stream(self._link, source, headers) as response:
                raise_for_status(response)
                return read_prefix(response, length)
        except httpx.HTTPError as error:
            raise unavailable(error) from None

    def download(self, source: ModelSource) -> Iterator[Progress]:
        """
        Download a source, resuming a part file, then verify and rename.

        The signed CDN URL expires, so every GET starts at the `resolve`
        URL and follows the redirect again. If the CDN ignores `Range`
        (answers 200) or refuses it (416), the part file is restarted
        from zero. A finished file of the right size is verified and
        reported done without a new GET.

        :param ModelSource source: The source to download.
        :returns: Progress updates in order; the last one is done.
        :rtype: Iterator[Progress]
        :raises SourceUnavailable: If ModelScope cannot be reached or the
            body ends early. The part file is kept for a later resume.
        :raises ChecksumMismatch: If the bytes do not match, or the source
            pins another SHA-256 than the list declares (nothing is
            fetched). The part file is deleted.
        :raises ModelStoreError: For a disk failure or too many bytes.
        """
        remote = self.inspect(source)
        final = self.directory / source.file
        part = Path(f"{final}{PART_SUFFIX}")
        require_pinned_or_drop(remote, part)
        if is_complete(final, remote):
            yield done_progress(remote)
            verify(final, remote)
            return
        yield from fetch_part(self._link, remote, part)
        verify_part(part, remote)
        replace_file(part, final)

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


def resolve_url(base_url: str, source: ModelSource) -> str:
    """
    Build the `resolve` URL of a source, which redirects to the CDN.

    :param str base_url: The ModelScope URL without a trailing slash.
    :param ModelSource source: The source.
    :returns: The URL; the revision is percent-encoded.
    :rtype: str
    """
    revision = quote(source.revision, safe="")
    return f"{base_url}/models/{source.repo}/resolve/{revision}/{source.file}"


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
    raise_for_status(response)
    return read_envelope(response)


def raise_for_status(response: httpx.Response) -> None:
    """
    Turn an error status into SourceUnavailable naming the status.

    :param httpx.Response response: The reply.
    :returns: Nothing.
    :rtype: None
    :raises SourceUnavailable: For a status of 400 or more.
    """
    if response.status_code >= FIRST_ERROR_STATUS:
        raise SourceUnavailable(
            f"ModelScope answered HTTP {response.status_code} for "
            f"{response.request.url.path}"
        )


@contextmanager
def open_stream(
    link: ModelScopeLink, source: ModelSource, extra: dict[str, str]
) -> Iterator[httpx.Response]:
    """
    Open a streamed GET that follows the redirects to the CDN by hand.

    Every hop must be https: a redirect to plain http is refused, so the
    file never travels in clear text.

    :param ModelScopeLink link: The connection.
    :param ModelSource source: The source to ask for.
    :param dict[str, str] extra: Headers to add, such as `Range`.
    :returns: A context manager yielding the final reply.
    :rtype: Iterator[httpx.Response]
    :raises SourceUnavailable: If a hop is not https or there are too
        many hops.
    """
    max_hops = 10
    url = resolve_url(link.base_url, source)
    for _ in range(max_hops):
        with link.client.stream(
            "GET", url, headers=extra, follow_redirects=False
        ) as response:
            if not response.is_redirect:
                yield response
                return
            url = next_hop(response)
    raise SourceUnavailable("ModelScope redirected too many times")


def next_hop(response: httpx.Response) -> str:
    """
    Read where a redirect points and require https.

    :param httpx.Response response: A 3xx reply with a `Location`.
    :returns: The absolute URL of the next hop.
    :rtype: str
    :raises SourceUnavailable: If the hop is not https or has no target.
    """
    location = response.headers.get("location")
    if location is None:
        raise SourceUnavailable("ModelScope redirected to nowhere")
    target = response.url.join(location)
    if target.scheme != "https":
        raise SourceUnavailable(
            f"ModelScope redirected to {target.scheme}://{target.host}; "
            "only https hops are followed"
        )
    return str(target)


def fetch_part(
    link: ModelScopeLink, remote: RemoteFile, part: Path
) -> Iterator[Progress]:
    """
    Fill the part file with the missing bytes.

    :param ModelScopeLink link: The connection.
    :param RemoteFile remote: The file to fetch.
    :param Path part: The part file, possibly from an earlier call.
    :returns: Progress updates, the last one done.
    :rtype: Iterator[Progress]
    :raises SourceUnavailable: If the connection fails or ends early.
    :raises ModelStoreError: On a disk failure or too many bytes.
    """
    offset = prepare_part(part, remote.size_bytes)
    if offset < remote.size_bytes:
        yield from stream_part(link, remote, part, offset)
    else:
        yield done_progress(remote)


def stream_part(
    link: ModelScopeLink, remote: RemoteFile, part: Path, offset: int
) -> Iterator[Progress]:
    """
    Send the GET and append its chunks to the part file.

    A 200 answer to a ranged request means the CDN ignored `Range`: the
    part file is rewritten from zero. A 416 means the offset is not
    usable: the part file is deleted and the GET is sent again without
    `Range`.

    :param ModelScopeLink link: The connection.
    :param RemoteFile remote: The file to fetch.
    :param Path part: The part file.
    :param int offset: Bytes already in the part file.
    :returns: One Progress per chunk.
    :rtype: Iterator[Progress]
    :raises SourceUnavailable: If the connection fails or ends early.
    :raises ModelStoreError: On a disk failure or too many bytes.
    """
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    try:
        with open_stream(link, remote.source, headers) as response:
            refused = offset > 0 and response.status_code == RANGE_REFUSED
            if not refused:
                raise_for_status(response)
                resumed = response.status_code == PARTIAL_CONTENT
                if resumed:
                    require_range_start(response, offset)
                start = offset if resumed else 0
                body = response.iter_bytes(link.chunk_bytes)
                yield from write_chunks(remote, part, start, body)
    except httpx.HTTPError as error:
        raise unavailable(error) from None
    if refused:
        part.unlink(missing_ok=True)
        yield from stream_part(link, remote, part, 0)


def require_range_start(response: httpx.Response, offset: int) -> None:
    """
    Check that a 206 reply starts at the byte that was asked for.

    :param httpx.Response response: A 206 reply.
    :param int offset: The first byte asked for.
    :returns: Nothing.
    :rtype: None
    :raises SourceUnavailable: If `Content-Range` is missing or starts
        elsewhere; nothing is written.
    """
    declared = response.headers.get("content-range", "")
    if not declared.startswith(f"bytes {offset}-"):
        raise SourceUnavailable(
            f"ModelScope answered a range that does not start at {offset}"
        )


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
