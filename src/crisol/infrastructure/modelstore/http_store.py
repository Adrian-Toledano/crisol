"""A ModelStore that downloads GGUF files over HTTP from Hugging Face.

`inspect` sends a HEAD to `/<repo>/resolve/<revision>/<file>` and does not
follow the redirect: the hub answers it with `x-linked-size` and
`x-linked-etag`, which for LFS files is the file's SHA-256. A file without
those headers (not stored in LFS) has no obtainable SHA-256, so `inspect`
raises `ModelStoreError` saying so: the store never downloads a file it
cannot verify. Gated repositories answer 401 and are `SourceUnavailable`.

`read_head` sends a ranged GET (`Range: bytes=0-<n-1>`) and keeps at most
`n` bytes, so a server that ignores `Range` and answers 200 is cut off
instead of being read to the end.

`download` writes `<name>.part`, resumes with a `Range` header, hashes the
whole part file and only then renames it over the final name.

The file is ordered constants, classes, then functions.
"""

import hashlib
import os
from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass
from io import BufferedWriter
from pathlib import Path
from urllib.parse import quote

import httpx

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelFileNotFound,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import (
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
    is_plain_file_name,
    licence_from_tags,
    require_length,
    require_pinned,
)
from crisol.domain.sizes import MIB

DEFAULT_BASE_URL = "https://huggingface.co"
DEFAULT_CHUNK_BYTES = MIB
MODEL_SUFFIX = ".gguf"
PART_SUFFIX = ".part"
PARTIAL_CONTENT = 206
FIRST_ERROR_STATUS = 400


@dataclass(frozen=True, slots=True)
class HttpLink:
    """
    How to talk to the hub.

    :ivar httpx.Client client: The HTTP client.
    :ivar str base_url: The hub URL without a trailing slash.
    :ivar str | None token: A bearer token, or None.
    :ivar int chunk_bytes: Bytes read and reported per update, at least 1.
    """

    client: httpx.Client
    base_url: str
    token: str | None
    chunk_bytes: int


class HttpModelStore:
    """
    A `ModelStore` over a models directory and a Hugging Face style hub.

    :ivar Path directory: Where finished files and `.part` files live.
    """

    def __init__(
        self,
        directory: Path,
        base_url: str = DEFAULT_BASE_URL,
        token: str | None = None,
        chunk_bytes: int = DEFAULT_CHUNK_BYTES,
        client: httpx.Client | None = None,
    ) -> None:
        """
        Build the store. Nothing is read or created yet.

        :param Path directory: The models directory.
        :param str base_url: The hub URL, no trailing slash needed.
        :param str | None token: A bearer token for gated repositories. It
            is sent only as an `Authorization` header and is never logged
            or put in an error message.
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
        self._link = HttpLink(
            client or default_client(),
            base_url.rstrip("/"),
            token,
            chunk_bytes,
        )

    def files(self) -> tuple[ModelFile, ...]:
        """
        List the finished `.gguf` files, sorted by name.

        Part files and hidden files are ignored.

        :returns: The files, empty when the directory is missing.
        :rtype: tuple[ModelFile, ...]
        """
        return list_model_files(self.directory)

    def inspect(self, source: ModelSource) -> RemoteFile:
        """
        Read size and SHA-256 from a HEAD that does not follow redirects.

        :param ModelSource source: The source to inspect.
        :returns: What the hub says about the file.
        :rtype: RemoteFile
        :raises SourceUnavailable: On a connection error or a 4xx/5xx.
        :raises ModelStoreError: If the reply has no usable SHA-256 or size.
        """
        response = send(self._link, "HEAD", source, follow=False)
        raise_for_status(response)
        return parse_remote_file(source, response.headers)

    def read_head(self, source: ModelSource, length: int) -> bytes:
        """
        Read the first bytes of a file with a ranged GET.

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
            with open_stream(self._link, "GET", source, headers) as response:
                raise_for_status(response)
                return read_prefix(response, length)
        except httpx.HTTPError as error:
            raise unavailable(self._link.token, error) from None

    def licence(self, source: ModelSource) -> str | None:
        """
        Read the licence tag from the hub's model API, no download.

        :param ModelSource source: The source whose card is read.
        :returns: The licence tag in lower case, or None for no tag.
        :rtype: str | None
        :raises SourceUnavailable: On a connection error or a 4xx/5xx.
        :raises ModelStoreError: If the reply is not a model description.
        """
        url = model_api_url(self._link.base_url, source)
        try:
            response = self._link.client.get(
                url, headers=auth_headers(self._link.token, {})
            )
        except httpx.HTTPError as error:
            raise unavailable(self._link.token, error) from None
        raise_for_status(response)
        return licence_from_tags(tags_of(response))

    def download(self, source: ModelSource) -> Iterator[Progress]:
        """
        Download a source, resuming a part file, then verify and rename.

        A finished file of the right size is verified and reported done
        without a new GET; if it fails verification it is left in place.

        :param ModelSource source: The source to download.
        :returns: Progress updates in order; the last one is done.
        :rtype: Iterator[Progress]
        :raises SourceUnavailable: If the hub cannot be reached or the body
            ends early. The part file is kept for a later resume.
        :raises ChecksumMismatch: If the bytes do not match, or the source
            pins another SHA-256 than the server declares (nothing is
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


def send(
    link: HttpLink, method: str, source: ModelSource, follow: bool
) -> httpx.Response:
    """
    Send a request and read its whole reply.

    :param HttpLink link: The hub connection.
    :param str method: The HTTP method.
    :param ModelSource source: The source to ask for.
    :param bool follow: Whether to follow redirects.
    :returns: The reply.
    :rtype: httpx.Response
    :raises SourceUnavailable: On a transport error.
    """
    try:
        return link.client.request(
            method,
            resolve_url(link.base_url, source),
            headers=auth_headers(link.token, {}),
            follow_redirects=follow,
        )
    except httpx.HTTPError as error:
        raise unavailable(link.token, error) from None


def open_stream(
    link: HttpLink, method: str, source: ModelSource, extra: dict[str, str]
) -> AbstractContextManager[httpx.Response]:
    """
    Open a streamed request that follows redirects to the CDN.

    :param HttpLink link: The hub connection.
    :param str method: The HTTP method.
    :param ModelSource source: The source to ask for.
    :param dict[str, str] extra: Headers to add.
    :returns: A context manager yielding the reply.
    :rtype: AbstractContextManager[httpx.Response]
    """
    return link.client.stream(
        method,
        resolve_url(link.base_url, source),
        headers=auth_headers(link.token, extra),
        follow_redirects=True,
    )


def resolve_url(base_url: str, source: ModelSource) -> str:
    """
    Build the `/resolve/` URL of a source.

    :param str base_url: The hub URL without a trailing slash.
    :param ModelSource source: The source.
    :returns: The URL.
    :rtype: str
    """
    return f"{base_url}/{source.repo}/resolve/{source.revision}/{source.file}"


def model_api_url(base_url: str, source: ModelSource) -> str:
    """
    Build the model API URL of a source's repository and revision.

    :param str base_url: The hub URL without a trailing slash.
    :param ModelSource source: The source.
    :returns: The URL; the revision is percent-encoded.
    :rtype: str
    """
    revision = quote(source.revision, safe="")
    return f"{base_url}/api/models/{source.repo}/revision/{revision}"


def tags_of(response: httpx.Response) -> list[str]:
    """
    Read the tag list of a model API reply.

    :param httpx.Response response: The reply.
    :returns: The tags that are strings; empty when there are none.
    :rtype: list[str]
    :raises ModelStoreError: If the body is not a JSON object.
    """
    try:
        body = response.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise ModelStoreError("the hub gave an unreadable model description")
    tags = body.get("tags", [])
    if not isinstance(tags, list):
        return []
    return [tag for tag in tags if isinstance(tag, str)]


def default_client() -> httpx.Client:
    """
    Build the HTTP client used when none is given.

    :returns: A client with a 60 second timeout and a 10 second connect
        timeout.
    :rtype: httpx.Client
    """
    return httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0))


def list_model_files(directory: Path) -> tuple[ModelFile, ...]:
    """
    List the finished `.gguf` files of a directory, sorted by name.

    Part files and hidden files are ignored.

    :param Path directory: The models directory.
    :returns: The files, empty when the directory is missing.
    :rtype: tuple[ModelFile, ...]
    """
    if not directory.is_dir():
        return ()
    paths = sorted(directory.glob(f"*{MODEL_SUFFIX}"))
    return tuple(
        ModelFile(path.name, path.stat().st_size)
        for path in paths
        if path.is_file() and not path.name.startswith(".")
    )


def remove_model_file(directory: Path, name: str) -> None:
    """
    Delete one finished model file of a directory.

    :param Path directory: The models directory.
    :param str name: The file name, as listed by `list_model_files`.
    :returns: Nothing.
    :rtype: None
    :raises ModelFileNotFound: If no listed file has that name.
    :raises ModelStoreError: If the deletion fails.
    """
    listed = {file.name for file in list_model_files(directory)}
    if not is_plain_file_name(name) or name not in listed:
        raise ModelFileNotFound(name)
    try:
        (directory / name).unlink()
    except OSError as error:
        raise ModelStoreError(f"cannot remove {name}: {error}") from error


def masked_error(token: str | None, error: Exception) -> str:
    """
    Format an error as `Type: message` with the token masked.

    :param str | None token: The token to mask, or None.
    :param Exception error: The error to describe.
    :returns: The text, with every token occurrence replaced by `***`.
    :rtype: str
    """
    text = f"{type(error).__name__}: {error}"
    if token:
        text = text.replace(token, "***")
    return text


def auth_headers(token: str | None, extra: dict[str, str]) -> dict[str, str]:
    """
    Add the bearer token, when there is one, to some headers.

    :param str | None token: The token, or None.
    :param dict[str, str] extra: Headers already chosen.
    :returns: The headers to send.
    :rtype: dict[str, str]
    """
    if token is None:
        return dict(extra)
    return {**extra, "Authorization": f"Bearer {token}"}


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
            f"the hub answered HTTP {response.status_code} for "
            f"{response.request.url.path}"
        )


def unavailable(
    token: str | None, error: httpx.HTTPError
) -> SourceUnavailable:
    """
    Describe a transport error without leaking the token.

    :param str | None token: The token to mask, or None.
    :param httpx.HTTPError error: What httpx raised.
    :returns: The domain error.
    :rtype: SourceUnavailable
    """
    text = masked_error(token, error)
    return SourceUnavailable(f"cannot reach the hub ({text})")


def parse_remote_file(
    source: ModelSource, headers: httpx.Headers
) -> RemoteFile:
    """
    Read size and SHA-256 from the `x-linked-*` headers.

    :param ModelSource source: The inspected source.
    :param httpx.Headers headers: The HEAD reply headers.
    :returns: The remote file.
    :rtype: RemoteFile
    :raises ModelStoreError: If a header is missing or malformed. The
        message says the SHA-256 cannot be obtained.
    """
    size = headers.get("x-linked-size", "")
    etag = headers.get("x-linked-etag", "").removeprefix("W/").strip('"')
    try:
        return RemoteFile(source, int(size), etag.lower())
    except ValueError:
        raise ModelStoreError(
            f"cannot obtain the SHA-256 of {source.file}: the hub sent no "
            "valid x-linked-size and x-linked-etag (not an LFS file?)"
        ) from None


def read_prefix(response: httpx.Response, length: int) -> bytes:
    """
    Read at most `length` bytes of a reply body, then stop.

    :param httpx.Response response: An open, streamed reply.
    :param int length: The most bytes to keep.
    :returns: The first `length` bytes, or the whole body if shorter.
    :rtype: bytes
    """
    chunks: list[bytes] = []
    received = 0
    for chunk in response.iter_bytes(DEFAULT_CHUNK_BYTES):
        chunks.append(chunk)
        received += len(chunk)
        if received >= length:
            break
    return b"".join(chunks)[:length]


def is_complete(final: Path, remote: RemoteFile) -> bool:
    """
    Tell whether the final file exists with the declared size.

    :param Path final: The final path.
    :param RemoteFile remote: The declared file.
    :returns: True for a regular file of the right size.
    :rtype: bool
    """
    return final.is_file() and final.stat().st_size == remote.size_bytes


def done_progress(remote: RemoteFile) -> Progress:
    """
    Build the done update of a file already on disk.

    :param RemoteFile remote: The file.
    :returns: A Progress with every byte.
    :rtype: Progress
    """
    return Progress(remote.source.file, remote.size_bytes, remote.size_bytes)


def require_pinned_or_drop(remote: RemoteFile, part: Path) -> None:
    """
    Refuse a pin the server does not declare and delete the part file.

    :param RemoteFile remote: What the server declared.
    :param Path part: The part file of the download.
    :returns: Nothing.
    :rtype: None
    :raises ChecksumMismatch: If the pin differs; the part file is gone.
    """
    try:
        require_pinned(remote)
    except ChecksumMismatch:
        part.unlink(missing_ok=True)
        raise


def verify(path: Path, remote: RemoteFile) -> None:
    """
    Check the SHA-256 of a file against the declared one.

    :param Path path: The file to hash.
    :param RemoteFile remote: The declared file.
    :returns: Nothing.
    :rtype: None
    :raises ChecksumMismatch: If the digests differ.
    :raises ModelStoreError: If the file cannot be read.
    """
    actual = hash_file(path)
    if actual != remote.sha256:
        raise ChecksumMismatch(remote.source.file, remote.sha256, actual)


def hash_file(path: Path) -> str:
    """
    Compute the SHA-256 of a file, reading it in blocks.

    :param Path path: The file.
    :returns: The digest in lowercase hex.
    :rtype: str
    :raises ModelStoreError: If the file cannot be read.
    """
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            while block := stream.read(DEFAULT_CHUNK_BYTES):
                digest.update(block)
    except OSError as error:
        raise ModelStoreError(f"cannot read {path.name}: {error}") from error
    return digest.hexdigest()


def fetch_part(
    link: HttpLink, remote: RemoteFile, part: Path
) -> Iterator[Progress]:
    """
    Fill the part file with the missing bytes.

    :param HttpLink link: The hub connection.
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


def prepare_part(part: Path, total: int) -> int:
    """
    Give the resume offset, discarding a part file longer than the file.

    :param Path part: The part file.
    :param int total: The declared size.
    :returns: Bytes to keep, 0 when there is no usable part file.
    :rtype: int
    :raises ModelStoreError: If the directory cannot be made or read.
    """
    try:
        part.parent.mkdir(parents=True, exist_ok=True)
        size = part.stat().st_size if part.is_file() else 0
        if size > total:
            part.unlink()
            return 0
        return size
    except OSError as error:
        raise ModelStoreError(
            f"cannot prepare {part.name}: {error}"
        ) from error


def stream_part(
    link: HttpLink, remote: RemoteFile, part: Path, offset: int
) -> Iterator[Progress]:
    """
    Send the GET and append its chunks to the part file.

    :param HttpLink link: The hub connection.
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
        with open_stream(link, "GET", remote.source, headers) as response:
            raise_for_status(response)
            resumed = response.status_code == PARTIAL_CONTENT
            start = offset if resumed else 0
            yield from write_part(link, remote, part, start, response)
    except httpx.HTTPError as error:
        raise unavailable(link.token, error) from None


def write_part(
    link: HttpLink,
    remote: RemoteFile,
    part: Path,
    start: int,
    response: httpx.Response,
) -> Iterator[Progress]:
    """
    Write the body from `start`, truncating the part when it is 0.

    :param HttpLink link: The hub connection.
    :param RemoteFile remote: The file being fetched.
    :param Path part: The part file.
    :param int start: Where the body begins in the file.
    :param httpx.Response response: The open reply.
    :returns: One Progress per chunk.
    :rtype: Iterator[Progress]
    :raises SourceUnavailable: If the body ends before the size.
    :raises ModelStoreError: On a disk failure or too many bytes.
    """
    total = remote.size_bytes
    received = start
    name = remote.source.file
    try:
        with open_part(part, start) as stream:
            for chunk in response.iter_bytes(link.chunk_bytes):
                stream.write(chunk)
                received += len(chunk)
                check_not_over(part, received, total)
                yield Progress(name, received, total)
            finish(stream)
    except OSError as error:
        message = f"cannot write {part.name}: {error}"
        raise ModelStoreError(message) from error
    if received < total:
        raise SourceUnavailable(
            f"{name}: body ended at {received} of {total} bytes"
        )


def open_part(part: Path, start: int) -> BufferedWriter:
    """
    Open the part file to append at `start`, or truncate it at 0.

    :param Path part: The part file.
    :param int start: Where the new bytes begin.
    :returns: A binary stream.
    :rtype: BufferedWriter
    """
    return part.open("ab" if start else "wb")


def check_not_over(part: Path, received: int, total: int) -> None:
    """
    Reject a body longer than the declared size and drop the part file.

    :param Path part: The part file.
    :param int received: Bytes in the file so far.
    :param int total: The declared size.
    :returns: Nothing.
    :rtype: None
    :raises ModelStoreError: If received is more than total.
    """
    if received > total:
        part.unlink(missing_ok=True)
        raise ModelStoreError(f"{part.name}: more bytes than declared")


def finish(stream: BufferedWriter) -> None:
    """
    Flush a part file to disk.

    :param BufferedWriter stream: The open binary stream.
    :returns: Nothing.
    :rtype: None
    """
    stream.flush()
    os.fsync(stream.fileno())


def verify_part(part: Path, remote: RemoteFile) -> None:
    """
    Hash the part file and delete it on a mismatch.

    :param Path part: The finished part file.
    :param RemoteFile remote: The declared file.
    :returns: Nothing.
    :rtype: None
    :raises ChecksumMismatch: If the SHA-256 differs; the part is deleted.
    """
    try:
        verify(part, remote)
    except ChecksumMismatch:
        part.unlink(missing_ok=True)
        raise


def replace_file(part: Path, final: Path) -> None:
    """
    Rename the verified part file to its final name, atomically.

    :param Path part: The verified part file.
    :param Path final: The final path.
    :returns: Nothing.
    :rtype: None
    :raises ModelStoreError: If the rename fails.
    """
    try:
        part.replace(final)
    except OSError as error:
        raise ModelStoreError(f"cannot rename {part.name}: {error}") from error
