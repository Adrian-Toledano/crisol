"""Model file entities: sources, remote metadata, files and progress."""

import re
import string
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from crisol.domain.errors import ChecksumMismatch

SHA256_LENGTH = 64
LOWER_HEX = frozenset(string.hexdigits.lower())
PLAIN_FILE_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]*")
REPO_NAME = re.compile(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+")
REVISION_NAME = re.compile(r"[A-Za-z0-9._/-]+")
LICENCE_TAG_PREFIX = "license:"
HUGGING_FACE = "huggingface"
MODELSCOPE = "modelscope"
PROVIDERS = (HUGGING_FACE, MODELSCOPE)
DEFAULT_REVISION = "main"
PROVIDER_BRANCH = {HUGGING_FACE: "main", MODELSCOPE: "master"}


@dataclass(frozen=True, slots=True)
class Mirror:
    """
    Where a provider other than the default keeps the same file.

    :ivar str provider: The provider name, one of `PROVIDERS`.
    :ivar str repo: The repository there, `owner/name`.
    :ivar str revision: The branch, tag or commit there. Commit shas differ
        between hosts, so it is per provider.
    """

    provider: str
    repo: str
    revision: str

    def __post_init__(self) -> None:
        """
        Validate the mirror.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If the provider is unknown or the repo or the
            revision is not safe for a URL. The message names it.
        """
        if self.provider not in PROVIDERS:
            raise ValueError(f"unknown provider {self.provider!r}")
        if REPO_NAME.fullmatch(self.repo) is None or ".." in self.repo:
            raise ValueError(f"repo must be owner/name: {self.repo!r}")
        if not is_safe_revision(self.revision):
            raise ValueError(f"revision is not safe: {self.revision!r}")


@dataclass(frozen=True, slots=True)
class ModelSource:
    """
    Where a GGUF file comes from.

    :ivar str repo: The repository, for example `Qwen/Qwen3-8B-GGUF`:
        `owner/name` of ASCII letters, digits, `.`, `_` and `-`.
    :ivar str file: The file name inside the repository: a plain name of
        ASCII letters, digits, `.`, `_` and `-`, not starting with `.` or
        `-`. No path, no subfolder.
    :ivar str revision: The branch, tag or commit: ASCII letters, digits,
        `.`, `_`, `-` and `/`, without `..`. Defaults to `main`.
    :ivar str | None sha256: The digest the registry pins, 64 lowercase
        hexadecimal characters, or None for no pin. A store refuses a
        server that declares another one. It does not take part in
        equality or hashing.
    :ivar tuple[Mirror, ...] mirrors: The same file at other providers.
        It does not take part in equality or hashing.
    """

    repo: str
    file: str
    revision: str = DEFAULT_REVISION
    sha256: str | None = field(default=None, compare=False)
    mirrors: tuple[Mirror, ...] = field(default=(), compare=False)

    def __post_init__(self) -> None:
        """
        Validate the source.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a field is blank, the file is not a plain
            file name, or the repo or revision is not safe for a URL. The
            message names it.
        """
        for name in ("repo", "file", "revision"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} must not be blank")
        if REPO_NAME.fullmatch(self.repo) is None or ".." in self.repo:
            raise ValueError(f"repo must be owner/name: {self.repo!r}")
        if not is_safe_revision(self.revision):
            raise ValueError(
                f"revision must be letters, digits, . _ - and /, without "
                f"'..': {self.revision!r}"
            )
        if not is_plain_file_name(self.file):
            raise ValueError(f"file must be a plain file name: {self.file!r}")
        if self.sha256 is not None and not is_sha256(self.sha256):
            raise ValueError("sha256 must be 64 lowercase hex characters")

    def for_provider(self, provider: str) -> "ModelSource":
        """
        Give the source as one provider knows it.

        :param str provider: One of `PROVIDERS`.
        :returns: This source for Hugging Face. For another provider, the
            matching mirror entry, else the same repo with that provider's
            default branch when the revision is `main`. The pin is kept.
        :rtype: ModelSource
        :raises ValueError: If the provider is unknown.
        """
        if provider not in PROVIDERS:
            raise ValueError(f"unknown provider {provider!r}")
        if provider == HUGGING_FACE:
            return self
        for mirror in self.mirrors:
            if mirror.provider == provider:
                return replace(
                    self,
                    repo=mirror.repo,
                    revision=mirror.revision,
                    mirrors=(),
                )
        branch = PROVIDER_BRANCH[provider]
        revision = (
            branch if self.revision == DEFAULT_REVISION else self.revision
        )
        return replace(self, revision=revision, mirrors=())


@dataclass(frozen=True, slots=True)
class RemoteFile:
    """
    What a source says about a file, known without downloading it.

    :ivar ModelSource source: The source that was inspected.
    :ivar int size_bytes: The file size in bytes, at least 1.
    :ivar str sha256: The SHA-256, 64 lowercase hexadecimal characters.
    """

    source: ModelSource
    size_bytes: int
    sha256: str

    def __post_init__(self) -> None:
        """
        Validate the remote file.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if self.size_bytes < 1:
            raise ValueError("size_bytes must be at least 1")
        if not is_sha256(self.sha256):
            raise ValueError("sha256 must be 64 lowercase hex characters")


@dataclass(frozen=True, slots=True)
class ModelFile:
    """
    A finished model file on disk.

    :ivar str name: The file name, unique in a store. Not blank.
    :ivar int size_bytes: The size in bytes, never negative.
    """

    name: str
    size_bytes: int

    def __post_init__(self) -> None:
        """
        Validate the file.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        if not self.name.strip():
            raise ValueError("name must not be blank")
        if self.size_bytes < 0:
            raise ValueError("size_bytes must not be negative")


@dataclass(frozen=True, slots=True)
class Progress:
    """
    How far a download has got.

    :ivar str name: The file being downloaded.
    :ivar int downloaded_bytes: Bytes on disk so far, between 0 and the
        total.
    :ivar int total_bytes: The full size in bytes, at least 1.
    """

    name: str
    downloaded_bytes: int
    total_bytes: int

    def __post_init__(self) -> None:
        """
        Validate the progress.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a count is invalid. The message names the
            field.
        """
        if self.total_bytes < 1:
            raise ValueError("total_bytes must be at least 1")
        if not 0 <= self.downloaded_bytes <= self.total_bytes:
            raise ValueError("downloaded_bytes must be within total_bytes")

    @property
    def done(self) -> bool:
        """
        Tell whether every byte has arrived.

        :returns: True when downloaded equals total.
        :rtype: bool
        """
        return self.downloaded_bytes == self.total_bytes


def is_sha256(value: str) -> bool:
    """
    Check that a string looks like a SHA-256 digest.

    The one place that says what a valid digest is: the domain entities
    and the stores use it.

    :param str value: The text to check.
    :returns: True for 64 lowercase hexadecimal characters.
    :rtype: bool
    """
    return len(value) == SHA256_LENGTH and set(value) <= LOWER_HEX


def is_safe_revision(revision: str) -> bool:
    """
    Check that a revision is safe to put in a URL.

    :param str revision: The branch, tag or commit.
    :returns: True for letters, digits, `.`, `_`, `-` and `/` with no
        `..`.
    :rtype: bool
    """
    return (
        REVISION_NAME.fullmatch(revision) is not None and ".." not in revision
    )


def is_plain_file_name(name: str) -> bool:
    """
    Check that a name is one file name, never a path.

    A plain name uses ASCII letters, digits, `.`, `_` and `-` only, and
    starts with a letter, a digit or `_`. So `..`, `/`, absolute paths,
    whitespace, quotes and a leading `-` or `.` are all rejected.

    :param str name: The name to check.
    :returns: True for a plain file name.
    :rtype: bool
    """
    return PLAIN_FILE_NAME.fullmatch(name) is not None


def licence_from_tags(tags: Iterable[str]) -> str | None:
    """
    Read the licence from the tags of a model card.

    The hub writes the card's `license:` field as a tag such as
    `license:apache-2.0`.

    :param Iterable[str] tags: The repository tags.
    :returns: The first licence tag without its prefix, in lower case, or
        None when no tag names a licence.
    :rtype: str | None
    """
    for tag in tags:
        lowered = tag.lower()
        if lowered.startswith(LICENCE_TAG_PREFIX):
            name = lowered.removeprefix(LICENCE_TAG_PREFIX).strip()
            if name:
                return name
    return None


def require_pinned(remote: RemoteFile) -> None:
    """
    Refuse a server that declares another digest than the pinned one.

    :param RemoteFile remote: What the server declared, with the source
        that carries the pin.
    :returns: Nothing. A source without a pin always passes.
    :rtype: None
    :raises ChecksumMismatch: If the pin is set and differs from the
        declared digest; `expected` is the pin.
    """
    pin = remote.source.sha256
    if pin is not None and pin != remote.sha256:
        raise ChecksumMismatch(remote.source.file, pin, remote.sha256)


def require_length(length: int) -> None:
    """
    Reject a head length that asks for no bytes.

    :param int length: The number of bytes wanted.
    :returns: Nothing.
    :rtype: None
    :raises ValueError: If length is less than 1; the message names it.
    """
    if length < 1:
        raise ValueError(f"length must be at least 1, got {length}")
