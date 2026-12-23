"""Disk helpers shared by the model stores: part files, verify, rename.

A download is written to `<name>.part`, hashed whole and only then renamed
over the final name, so a partial file never has its final name. Both HTTP
stores (Hugging Face style and ModelScope) and the hub store use these. The
file also holds the redirect walk that refuses any hop that is not https.

The file is ordered constants, then functions.
"""

import hashlib
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from io import BufferedWriter
from pathlib import Path

import httpx

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelFileNotFound,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.hub_url import is_loopback_url, require_https
from crisol.domain.model_files import (
    ModelFile,
    Progress,
    RemoteFile,
    is_plain_file_name,
    require_pinned,
)
from crisol.domain.sizes import MIB

DEFAULT_CHUNK_BYTES = MIB
MODEL_SUFFIX = ".gguf"
PART_SUFFIX = ".part"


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


def write_chunks(
    remote: RemoteFile, part: Path, start: int, chunks: Iterable[bytes]
) -> Iterator[Progress]:
    """
    Write body chunks from `start`, truncating the part when it is 0.

    :param RemoteFile remote: The file being fetched.
    :param Path part: The part file.
    :param int start: Where the body begins in the file.
    :param Iterable[bytes] chunks: The body, in order.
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
            for chunk in chunks:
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
    declared = response.headers.get("content-range", "").lower()
    if not declared.startswith(f"bytes {offset}-"):
        raise SourceUnavailable(
            f"the server answered a range that does not start at {offset}"
        )


def hold_back_done(updates: Iterable[Progress]) -> Iterator[Progress]:
    """
    Pass the updates on, except the ones that say every byte is there.

    The store reports done itself, after the digest is checked and the
    file has its final name.

    :param Iterable[Progress] updates: The updates of a fetch.
    :returns: The updates that are not done.
    :rtype: Iterator[Progress]
    """
    for update in updates:
        if not update.done:
            yield update


@contextmanager
def open_https_stream(
    client: httpx.Client, url: str, headers: dict[str, str]
) -> Iterator[httpx.Response]:
    """
    Open a streamed GET and follow its redirects by hand, https only.

    Every hop is checked, so a redirect to plain http is refused and the
    file never travels in clear text. The `Authorization` header is
    dropped when a hop leaves the host that was first asked.

    :param httpx.Client client: The HTTP client.
    :param str url: The first URL.
    :param dict[str, str] headers: The request headers.
    :returns: A context manager yielding the final reply.
    :rtype: Iterator[httpx.Response]
    :raises SourceUnavailable: If the first URL or a hop is not https or
        there are more than 10 of them.
    """
    require_https_first(url)
    local_ok = is_loopback_url(url)
    max_redirects = 10
    redirects = 0
    while True:
        with client.stream(
            "GET", url, headers=headers, follow_redirects=False
        ) as response:
            if not response.is_redirect:
                yield response
                return
            if redirects == max_redirects:
                raise SourceUnavailable("the server redirected too many times")
            target = next_hop(response, local_ok)
            headers = headers_for_hop(headers, response.url, target)
        url = str(target)
        redirects += 1


def require_https_first(url: str) -> None:
    """
    Refuse a first URL that is not https, before anything is sent.

    :param str url: The first URL.
    :returns: Nothing.
    :rtype: None
    :raises SourceUnavailable: If the URL is not https (http to this
        machine is allowed).
    """
    try:
        require_https(url)
    except ValueError as error:
        raise SourceUnavailable(str(error)) from None


def next_hop(response: httpx.Response, local_ok: bool) -> httpx.URL:
    """
    Read where a redirect points and require https.

    Plain http to this machine is a valid hop only when the first URL was
    on this machine too, so a remote server cannot aim the client at a
    local service.

    :param httpx.Response response: A redirect reply. httpx calls any 3xx
        a redirect, with or without a `Location`; the second kind is
        refused here.
    :param bool local_ok: True when the first URL was on this machine.
    :returns: The absolute URL of the next hop.
    :rtype: httpx.URL
    :raises SourceUnavailable: If the reply has no `Location`, or the hop
        is not https (http to this machine is allowed) or is not a URL.
    """
    if not response.has_redirect_location:
        raise SourceUnavailable(
            f"the server answered HTTP {response.status_code} without a "
            "Location to follow"
        )
    try:
        target = response.url.join(response.headers["location"])
        require_https(str(target))
    except (ValueError, httpx.InvalidURL):
        raise refused_hop() from None
    if target.scheme != "https" and not local_ok:
        raise refused_hop()
    return target


def refused_hop() -> SourceUnavailable:
    """
    Build the error for a hop that is not allowed.

    :returns: The error, naming the https rule.
    :rtype: SourceUnavailable
    """
    return SourceUnavailable(
        "the server redirected to a URL that is not https; only https "
        "hops are followed"
    )


def headers_for_hop(
    headers: dict[str, str], source: httpx.URL, target: httpx.URL
) -> dict[str, str]:
    """
    Drop the credential when a redirect leaves the host.

    :param dict[str, str] headers: The headers of the request just sent.
    :param httpx.URL source: The URL that redirected.
    :param httpx.URL target: Where it points.
    :returns: The same headers for the same origin, else without
        `Authorization`.
    :rtype: dict[str, str]
    """
    credential_header = "authorization"
    here = (source.scheme, source.host, source.port)
    there = (target.scheme, target.host, target.port)
    if here == there:
        return headers
    return {
        name: value
        for name, value in headers.items()
        if name.lower() != credential_header
    }
