"""A ModelStore that keeps sources and files in memory."""

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelFileNotFound,
    SourceUnavailable,
)
from crisol.domain.model_files import (
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
    require_length,
    require_pinned,
)

DEFAULT_CHUNK_BYTES = 1024


@dataclass(frozen=True, slots=True)
class _Remote:
    """
    What one fake source serves and declares.

    :ivar bytes content: The bytes the source serves.
    :ivar str declared_sha256: The SHA-256 the source declares.
    """

    content: bytes
    declared_sha256: str


class FakeModelStore:
    """
    A `ModelStore` with seeded sources, no network and no disk.

    A source that was never seeded is unreachable. A download yields one
    `Progress` per chunk, then verifies the SHA-256 before listing the file.
    """

    def __init__(self, chunk_bytes: int = DEFAULT_CHUNK_BYTES) -> None:
        """
        Build an empty fake.

        :param int chunk_bytes: Bytes per progress update, at least 1.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If chunk_bytes is less than 1.
        """
        if chunk_bytes < 1:
            raise ValueError("chunk_bytes must be at least 1")
        self._chunk_bytes = chunk_bytes
        self._remotes: dict[ModelSource, _Remote] = {}
        self._files: dict[str, int] = {}
        self._licences: dict[str, str | None] = {}

    def seed_remote(self, source: ModelSource, content: bytes) -> RemoteFile:
        """
        Make a source serve these bytes with their real SHA-256.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes it serves, not empty.
        :returns: What the source declares.
        :rtype: RemoteFile
        :raises ValueError: If content is empty.
        """
        return self._seed(source, content, content)

    def seed_corrupt(self, source: ModelSource, content: bytes) -> None:
        """
        Make a source declare the SHA-256 of other bytes than it serves.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes it serves, not empty.
        :returns: Nothing.
        :rtype: None
        :raises ValueError: If content is empty.
        """
        self._seed(source, content, content + b"\x00")

    def seed_licence(self, source: ModelSource, licence: str | None) -> None:
        """
        Make the card of a source's repository carry a licence tag.

        :param ModelSource source: A source of the repository.
        :param str | None licence: The tag, or None for no licence tag.
        :returns: Nothing.
        :rtype: None
        """
        self._licences[source.repo] = licence

    def files(self) -> tuple[ModelFile, ...]:
        """
        List the finished files.

        :returns: The files sorted by name.
        :rtype: tuple[ModelFile, ...]
        """
        return tuple(
            ModelFile(name, self._files[name]) for name in sorted(self._files)
        )

    def inspect(self, source: ModelSource) -> RemoteFile:
        """
        Read what a seeded source declares.

        :param ModelSource source: The source to inspect.
        :returns: Its size and declared SHA-256.
        :rtype: RemoteFile
        :raises SourceUnavailable: If the source was never seeded.
        """
        remote = self._remote(source)
        return RemoteFile(source, len(remote.content), remote.declared_sha256)

    def read_head(self, source: ModelSource, length: int) -> bytes:
        """
        Read the first bytes a seeded source serves.

        :param ModelSource source: The source to read.
        :param int length: How many bytes, at least 1.
        :returns: The first `min(length, size)` bytes.
        :rtype: bytes
        :raises ValueError: If length is less than 1.
        :raises SourceUnavailable: If the source was never seeded.
        """
        require_length(length)
        return self._remote(source).content[:length]

    def licence(self, source: ModelSource) -> str | None:
        """
        Read the licence a repository card was seeded with.

        :param ModelSource source: The source whose card is read.
        :returns: The seeded tag, or None for a card without one.
        :rtype: str | None
        :raises SourceUnavailable: If no card was seeded for the repo.
        """
        if source.repo not in self._licences:
            raise SourceUnavailable(f"source unreachable: {source.repo}")
        return self._licences[source.repo]

    def download(self, source: ModelSource) -> Iterator[Progress]:
        """
        Download a source, verify it, then list it.

        :param ModelSource source: The source to download.
        :returns: One update per chunk. The last one is done.
        :rtype: Iterator[Progress]
        :raises SourceUnavailable: If the source was never seeded.
        :raises ChecksumMismatch: If the bytes do not match the SHA-256, or
            the source pins another one than the declared.
        """
        remote = self._remote(source)
        require_pinned(self.inspect(source))
        total = len(remote.content)
        yield from self._chunks(source.file, total)
        self._verify(source.file, remote)
        self._files[source.file] = total

    def remove(self, name: str) -> None:
        """
        Delete one finished file.

        :param str name: The file name.
        :returns: Nothing.
        :rtype: None
        :raises ModelFileNotFound: If no file has that name.
        """
        if name not in self._files:
            raise ModelFileNotFound(name)
        del self._files[name]

    def _seed(
        self, source: ModelSource, content: bytes, declared_for: bytes
    ) -> RemoteFile:
        """
        Store a source serving `content` and declaring another digest.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :param bytes declared_for: The bytes whose SHA-256 is declared.
        :returns: What the source declares.
        :rtype: RemoteFile
        :raises ValueError: If content is empty.
        """
        if not content:
            raise ValueError("content must not be empty")
        digest = hashlib.sha256(declared_for).hexdigest()
        self._remotes[source] = _Remote(content, digest)
        return RemoteFile(source, len(content), digest)

    def _remote(self, source: ModelSource) -> _Remote:
        """
        Find a seeded source.

        :param ModelSource source: The source to find.
        :returns: What it serves.
        :rtype: _Remote
        :raises SourceUnavailable: If the source was never seeded.
        """
        if source not in self._remotes:
            raise SourceUnavailable(f"source unreachable: {source.repo}")
        return self._remotes[source]

    def _chunks(self, name: str, total: int) -> Iterator[Progress]:
        """
        Yield progress in chunks until every byte has arrived.

        :param str name: The file being downloaded.
        :param int total: The full size in bytes.
        :returns: The updates, the last one done.
        :rtype: Iterator[Progress]
        """
        for end in range(self._chunk_bytes, total, self._chunk_bytes):
            yield Progress(name, end, total)
        yield Progress(name, total, total)

    def _verify(self, name: str, remote: _Remote) -> None:
        """
        Compare the served bytes with the declared SHA-256.

        :param str name: The file being verified.
        :param _Remote remote: The source data.
        :returns: Nothing.
        :rtype: None
        :raises ChecksumMismatch: If the digests differ.
        """
        actual = hashlib.sha256(remote.content).hexdigest()
        if actual != remote.declared_sha256:
            raise ChecksumMismatch(name, remote.declared_sha256, actual)
