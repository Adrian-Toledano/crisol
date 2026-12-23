"""Tests for the model file entities and the ModelStore errors.

A `ModelSource` says where a GGUF file comes from, a `RemoteFile` what the
source says about it, a `ModelFile` what is on disk, and a `Progress` how far
a download is (plan section 3, ADR-0025).

The file is ordered constants, functions, then tests.
"""

from dataclasses import FrozenInstanceError

import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelFileNotFound,
    ModelStoreError,
    ProviderError,
    SourceUnavailable,
)
from crisol.domain.model_files import (
    MODELSCOPE,
    Mirror,
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
    is_plain_file_name,
    is_sha256,
    licence_from_tags,
    require_pinned,
)

SHA = "a" * 64
SOURCE = ModelSource(repo="Qwen/Qwen3-8B-GGUF", file="q4.gguf")


def test_model_source_defaults_to_the_main_revision() -> None:
    """
    A source names a repo and a file, and follows `main` unless told.

    :returns: Nothing. Passes when the revision defaults to "main".
    :rtype: None
    """
    assert SOURCE.repo == "Qwen/Qwen3-8B-GGUF"
    assert SOURCE.file == "q4.gguf"
    assert SOURCE.revision == "main"


@pytest.mark.parametrize("field", ["repo", "file", "revision"])
def test_model_source_rejects_a_blank_field(field: str) -> None:
    """
    No part of a source may be blank.

    :param str field: The field to blank, from the parametrize table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    values = {"repo": "a/b", "file": "m.gguf", "revision": "main"}
    values[field] = "  "
    with pytest.raises(ValueError, match=field):
        ModelSource(values["repo"], values["file"], values["revision"])


BAD_REPOS = (
    "justone",
    "a/b/c",
    "a//b",
    "/b",
    "a/",
    "a/b?x=1",
    "a/b#x",
    "a/b c",
    "a/..",
    "a\\b",
    "a/b\n",
    "caf\u00e9/model",
)
BAD_REVISIONS = (
    "a..b",
    "..",
    "a?b",
    "a#b",
    "a b",
    "a\nb",
    "a\\b",
    "caf\u00e9",
)


@pytest.mark.parametrize("repo", BAD_REPOS)
def test_model_source_rejects_a_repo_that_is_not_owner_slash_name(
    repo: str,
) -> None:
    """
    The repo ends up in a URL, so only `owner/name` is allowed.

    :param str repo: A bad repository, from the parametrize table.
    :returns: Nothing. Passes when ValueError names the repo field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="repo must be"):
        ModelSource(repo=repo, file="m.gguf")


@pytest.mark.parametrize("revision", BAD_REVISIONS)
def test_model_source_rejects_an_unsafe_revision(revision: str) -> None:
    """
    The revision ends up in a URL: no `..`, `?`, `#`, spaces or others.

    :param str revision: A bad revision, from the parametrize table.
    :returns: Nothing. Passes when ValueError names the revision field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="revision must be"):
        ModelSource(repo="a/b", file="m.gguf", revision=revision)


@pytest.mark.parametrize("revision", ["main", "v1.2", "refs/pr/3", "a1b2c3"])
def test_model_source_accepts_branches_tags_and_commits(
    revision: str,
) -> None:
    """
    Letters, digits, dot, underscore, hyphen and slash make a revision.

    :param str revision: A good revision, from the parametrize table.
    :returns: Nothing. Passes when the source keeps the revision.
    :rtype: None
    """
    source = ModelSource(repo="Org/a.b_c-1", file="m.gguf", revision=revision)
    assert source.revision == revision


UNSAFE_FILE_NAMES = (
    "../x.gguf",
    "..",
    ".",
    "a/b.gguf",
    "/etc/passwd",
    "sub/../x.gguf",
    "a\\b.gguf",
    "a b.gguf",
    "a\n.gguf",
    'a"b.gguf',
    "a'b.gguf",
    "-rf.gguf",
    ".hidden.gguf",
    "caf\u00e9.gguf",
)
PLAIN_FILE_NAMES = (
    "q4.gguf",
    "Qwen3-8B_Q4_K_M.v2.gguf",
    "a..b.gguf",
    "_x.gguf",
    "a",
    "7",
)


@pytest.mark.parametrize("name", UNSAFE_FILE_NAMES)
def test_model_source_rejects_a_file_that_is_not_a_plain_name(
    name: str,
) -> None:
    """
    A source file is one plain name, never a path.

    :param str name: An unsafe file name, from the parametrize table.
    :returns: Nothing. Passes when ValueError names the file field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="file must be a plain file name"):
        ModelSource(repo="a/b", file=name)


@pytest.mark.parametrize("name", PLAIN_FILE_NAMES)
def test_model_source_accepts_a_plain_file_name(name: str) -> None:
    """
    Letters, digits, dot, underscore and hyphen make a valid file name.

    :param str name: A plain file name, from the parametrize table.
    :returns: Nothing. Passes when the source keeps the name.
    :rtype: None
    """
    assert ModelSource(repo="a/b", file=name).file == name


@pytest.mark.parametrize("name", PLAIN_FILE_NAMES)
def test_is_plain_file_name_accepts_plain_names(name: str) -> None:
    """
    The shared check agrees with the source.

    :param str name: A plain file name, from the parametrize table.
    :returns: Nothing. Passes when the check is true.
    :rtype: None
    """
    assert is_plain_file_name(name)


@pytest.mark.parametrize("name", [*UNSAFE_FILE_NAMES, ""])
def test_is_plain_file_name_rejects_unsafe_names(name: str) -> None:
    """
    The shared check rejects paths, traversal and odd characters.

    :param str name: An unsafe file name, from the parametrize table.
    :returns: Nothing. Passes when the check is false.
    :rtype: None
    """
    assert not is_plain_file_name(name)


def test_model_source_is_frozen() -> None:
    """
    A source cannot be changed after it is built.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    with pytest.raises(FrozenInstanceError):
        SOURCE.repo = "x/y"  # type: ignore[misc]


def test_remote_file_keeps_its_fields() -> None:
    """
    A remote file exposes the source, its size and its SHA-256.

    :returns: Nothing. Passes when every attribute matches the inputs.
    :rtype: None
    """
    remote = RemoteFile(source=SOURCE, size_bytes=10, sha256=SHA)
    assert (remote.source, remote.size_bytes, remote.sha256) == (
        SOURCE,
        10,
        SHA,
    )


@pytest.mark.parametrize("size", [0, -1])
def test_remote_file_rejects_a_size_below_one(size: int) -> None:
    """
    A remote file always has bytes.

    :param int size: An invalid size, from the parametrize table.
    :returns: Nothing. Passes when ValueError names size_bytes.
    :rtype: None
    """
    with pytest.raises(ValueError, match="size_bytes"):
        RemoteFile(source=SOURCE, size_bytes=size, sha256=SHA)


@pytest.mark.parametrize("sha", ["abc", "A" * 64, "g" * 64, "a" * 65])
def test_remote_file_rejects_a_bad_sha256(sha: str) -> None:
    """
    The SHA-256 is exactly 64 lowercase hexadecimal characters.

    :param str sha: An invalid digest, from the parametrize table.
    :returns: Nothing. Passes when ValueError names sha256.
    :rtype: None
    """
    with pytest.raises(ValueError, match="sha256"):
        RemoteFile(source=SOURCE, size_bytes=1, sha256=sha)


def test_model_file_keeps_its_fields() -> None:
    """
    A file on disk has a name and a size.

    :returns: Nothing. Passes when the attributes match the inputs.
    :rtype: None
    """
    file = ModelFile(name="q4.gguf", size_bytes=5)
    assert (file.name, file.size_bytes) == ("q4.gguf", 5)


def test_model_file_rejects_blank_name_and_negative_size() -> None:
    """
    A file needs a name and cannot have a negative size.

    :returns: Nothing. Passes when each bad value raises ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="name"):
        ModelFile(name=" ", size_bytes=1)
    with pytest.raises(ValueError, match="size_bytes"):
        ModelFile(name="a.gguf", size_bytes=-1)


def test_progress_can_start_at_zero_bytes() -> None:
    """
    A download that has not received a byte is valid and not done.

    :returns: Nothing. Passes when 0 of 5 builds and is not done.
    :rtype: None
    """
    progress = Progress("a.gguf", downloaded_bytes=0, total_bytes=5)
    assert not progress.done


def test_progress_one_byte_short_is_not_done() -> None:
    """
    Progress is done only at the total, not one byte before it.

    :returns: Nothing. Passes when total - 1 of total is not done.
    :rtype: None
    """
    assert not Progress("a.gguf", downloaded_bytes=9, total_bytes=10).done


def test_progress_reports_when_it_is_done() -> None:
    """
    Progress is done exactly when every byte has arrived.

    :returns: Nothing. Passes when `done` is false midway and true at end.
    :rtype: None
    """
    assert not Progress("a.gguf", downloaded_bytes=5, total_bytes=10).done
    assert Progress("a.gguf", downloaded_bytes=10, total_bytes=10).done


@pytest.mark.parametrize(
    ("downloaded", "total", "field"),
    [
        (-1, 10, "downloaded_bytes"),
        (11, 10, "downloaded_bytes"),
        (0, 0, "total_bytes"),
    ],
)
def test_progress_rejects_inconsistent_counts(
    downloaded: int, total: int, field: str
) -> None:
    """
    Downloaded bytes stay between 0 and a positive total.

    :param int downloaded: Downloaded bytes, from the parametrize table.
    :param int total: Total bytes, from the parametrize table.
    :param str field: The field the message must name.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        Progress("a.gguf", downloaded_bytes=downloaded, total_bytes=total)


def test_model_file_not_found_remembers_the_name() -> None:
    """
    Removing an unknown name raises an error that carries the name.

    :returns: Nothing. Passes when the name is on the error and message.
    :rtype: None
    """
    error = ModelFileNotFound("x.gguf")
    assert error.name == "x.gguf"
    assert str(error) == "model file not found: x.gguf"


def test_checksum_mismatch_remembers_both_digests() -> None:
    """
    A failed verification carries the expected and the actual digest.

    :returns: Nothing. Passes when both are on the error.
    :rtype: None
    """
    error = ChecksumMismatch("a.gguf", expected=SHA, actual="b" * 64)
    assert (error.expected, error.actual) == (SHA, "b" * 64)
    assert error.name == "a.gguf"
    assert str(error) == (
        f"checksum mismatch for a.gguf: expected {SHA}, got {'b' * 64}"
    )


@pytest.mark.parametrize(
    "error_type", [SourceUnavailable, ModelFileNotFound, ChecksumMismatch]
)
def test_store_errors_share_one_base(error_type: type[Exception]) -> None:
    """
    Every store failure is a ModelStoreError, and none is a ProviderError.

    :param type[Exception] error_type: A store error, from the table.
    :returns: Nothing. Passes when only the store base matches.
    :rtype: None
    """
    assert issubclass(error_type, ModelStoreError)
    assert not issubclass(error_type, ProviderError)


def test_a_model_file_may_be_empty() -> None:
    """
    A file of zero bytes is listed, not refused.

    :returns: Nothing. Passes when size 0 is kept and -1 is refused.
    :rtype: None
    """
    assert ModelFile(name="empty.gguf", size_bytes=0).size_bytes == 0
    with pytest.raises(ValueError, match="size_bytes"):
        ModelFile(name="empty.gguf", size_bytes=-1)


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        (["gguf", "license:apache-2.0"], "apache-2.0"),
        (["License:MIT"], "mit"),
        (["gguf", "text-generation"], None),
        ([], None),
        (["license:"], None),
        (["license:  "], None),
        (["LICENSE:Apache-2.0"], "apache-2.0"),
        (["license:", "license:mit"], "mit"),
        (["license:other", "license:mit"], "other"),
    ],
)
def test_licence_from_tags_reads_the_first_licence_tag(
    tags: list[str], expected: str | None
) -> None:
    """
    The card's licence is the first `license:` tag, in lower case.

    :param list[str] tags: The repository tags, from the table.
    :param str | None expected: The licence, or None for no tag.
    :returns: Nothing. Passes when the result equals the expected one.
    :rtype: None
    """
    assert licence_from_tags(tags) == expected


def test_a_source_has_no_pin_and_no_mirror_by_default() -> None:
    """
    A source written before the pin existed has neither field.

    :returns: Nothing. Passes when both are empty.
    :rtype: None
    """
    assert SOURCE.sha256 is None
    assert SOURCE.mirrors == ()


def test_a_pin_and_mirrors_do_not_change_what_a_source_equals() -> None:
    """
    A pinned source is the same key as the plain one.

    :returns: Nothing. Passes when equality and hash ignore the extras.
    :rtype: None
    """
    pinned = ModelSource(
        SOURCE.repo,
        SOURCE.file,
        sha256=SHA,
        mirrors=(Mirror(MODELSCOPE, "Qwen/Other-GGUF", "master"),),
    )
    assert pinned == SOURCE
    assert hash(pinned) == hash(SOURCE)


@pytest.mark.parametrize("sha", ["", "A" * 64, "a" * 63, "g" * 64])
def test_a_source_rejects_a_pin_that_is_not_a_sha256(sha: str) -> None:
    """
    A pin is 64 lowercase hex characters.

    :param str sha: A bad digest.
    :returns: Nothing. Passes when ValueError names sha256.
    :rtype: None
    """
    with pytest.raises(ValueError, match="sha256"):
        ModelSource("a/b", "f.gguf", sha256=sha)


def test_a_mirror_is_validated_like_a_source() -> None:
    """
    A mirror repo must be owner/name and its revision safe.

    :returns: Nothing. Passes when both bad mirrors raise ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="repo"):
        Mirror(MODELSCOPE, "noslash", "master")
    with pytest.raises(ValueError, match="revision"):
        Mirror(MODELSCOPE, "a/b", "../x")


def test_the_hugging_face_view_of_a_source_is_the_source() -> None:
    """
    Asking for the default provider changes nothing.

    :returns: Nothing. Passes when the same object comes back.
    :rtype: None
    """
    assert SOURCE.for_provider("huggingface") is SOURCE


def test_a_mirror_gives_its_repo_and_revision_and_keeps_the_pin() -> None:
    """
    The ModelScope view uses the mirror entry and the same pin.

    :returns: Nothing. Passes when repo, revision, file and pin follow.
    :rtype: None
    """
    source = ModelSource(
        "Qwen/A-GGUF",
        "a.gguf",
        sha256=SHA,
        mirrors=(Mirror(MODELSCOPE, "Other/A-GGUF", "abc123"),),
    )
    view = source.for_provider(MODELSCOPE)
    assert (view.repo, view.file, view.revision) == (
        "Other/A-GGUF",
        "a.gguf",
        "abc123",
    )
    assert view.sha256 == SHA


def test_without_a_mirror_the_default_branch_becomes_master() -> None:
    """
    ModelScope names its default branch `master`; a pinned one stays.

    :returns: Nothing. Passes when main maps to master and v1 stays v1.
    :rtype: None
    """
    assert SOURCE.for_provider(MODELSCOPE).revision == "master"
    tagged = ModelSource(SOURCE.repo, SOURCE.file, "v1")
    assert tagged.for_provider(MODELSCOPE).revision == "v1"


def test_an_unknown_provider_is_refused() -> None:
    """
    Only the listed providers exist.

    :returns: Nothing. Passes when ValueError names the provider.
    :rtype: None
    """
    with pytest.raises(ValueError, match="provider"):
        SOURCE.for_provider("nowhere")


def test_a_provider_view_has_no_mirrors_left() -> None:
    """
    The view of one provider does not carry the mirror list on.

    :returns: Nothing. Passes when `mirrors` is empty on the mirror-hit path
        and on the default-branch path.
    :rtype: None
    """
    hit = ModelSource(
        "Qwen/A-GGUF",
        "a.gguf",
        mirrors=(Mirror(MODELSCOPE, "Other/A-GGUF", "abc123"),),
    )
    assert hit.for_provider(MODELSCOPE).mirrors == ()
    assert SOURCE.for_provider(MODELSCOPE).mirrors == ()


def test_a_mirror_of_an_unknown_provider_is_refused() -> None:
    """
    A mirror names one of the known providers.

    :returns: Nothing. Passes when ValueError is raised for "bogus".
    :rtype: None
    """
    with pytest.raises(ValueError, match="provider"):
        Mirror("bogus", "a/b", "main")


def test_a_mirror_repo_with_dot_dot_is_refused() -> None:
    """
    A repo path may not climb out with `..`.

    :returns: None; a pass means ValueError for `a/..`.
    :rtype: None
    """
    with pytest.raises(ValueError, match="owner/name"):
        Mirror(MODELSCOPE, "a/..", "main")


def test_a_view_for_another_provider_drops_every_mirror() -> None:
    """
    The default-branch path also clears a mirror list that has no entry for
    the asked provider.

    :returns: None; a pass means `mirrors` is empty.
    :rtype: None
    """
    source = ModelSource(
        "Qwen/A-GGUF",
        "a.gguf",
        mirrors=(Mirror("huggingface", "Other/A-GGUF", "main"),),
    )
    assert source.for_provider(MODELSCOPE).mirrors == ()


def test_a_progress_of_one_byte_is_valid() -> None:
    """
    The smallest file has one byte.

    :returns: None; a pass means Progress("a", 1, 1) is built and is done.
    :rtype: None
    """
    assert Progress("a", 1, 1).done


def test_a_pin_mismatch_names_the_file_and_both_digests() -> None:
    """
    The error carries the file, the pin and the declared digest.

    :returns: None; a pass means the three fields are the ones given.
    :rtype: None
    """
    pinned = ModelSource("a/b", "f.gguf", sha256="1" * 64)
    with pytest.raises(ChecksumMismatch) as raised:
        require_pinned(RemoteFile(pinned, 5, "2" * 64))
    assert raised.value.name == "f.gguf"
    assert raised.value.expected == "1" * 64
    assert raised.value.actual == "2" * 64


@pytest.mark.parametrize(
    ("text", "valid"),
    [
        ("a" * 64, True),
        ("0123456789abcdef" * 4, True),
        ("a" * 63, False),
        ("a" * 65, False),
        ("A" * 64, False),
        ("g" * 64, False),
        ("", False),
    ],
)
def test_a_sha256_is_64_lowercase_hex_characters(
    text: str, valid: bool
) -> None:
    """
    The one public digest check accepts only 64 lowercase hex characters.

    :param str text: The text to check.
    :param bool valid: Whether it is a digest.
    :returns: None; a pass means the answer is the expected one.
    :rtype: None
    """
    assert is_sha256(text) is valid
