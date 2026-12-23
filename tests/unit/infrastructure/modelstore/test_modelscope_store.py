"""Unit tests for ModelScopeModelStore beyond the shared contract.

A `FakeModelScope` over `httpx.MockTransport` plays the server; nothing
touches the network.

The file is ordered constants, then tests.
"""

from pathlib import Path

import httpx
import pytest

from crisol.domain.errors import (
    ChecksumMismatch,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.model_files import ModelSource
from tests.contracts.modelscope_store_support import (
    CDN_HOST,
    FILES_PATH,
    RECORD_PATH,
    RESOLVE_PATH,
    ModelScopeRig,
    digest_of,
    envelope,
    seed_corrupt,
    seed_good,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf", "master")
CONTENT = bytes(range(256)) * 4
DIGEST = digest_of(CONTENT)


def test_inspect_reads_size_and_sha256_from_the_file_list() -> None:
    """
    The size and digest come from the file list, not from the file URL.

    :returns: Nothing. Passes when both match and the list was asked with
        the revision and `Recursive=true`.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_file(SOURCE, len(CONTENT), DIGEST.upper())
    remote = rig.store.inspect(SOURCE)
    assert (remote.size_bytes, remote.sha256) == (len(CONTENT), DIGEST)
    params = rig.server.requests[0].url.params
    assert params["Revision"] == "master"
    assert params["Recursive"] == "true"


def test_inspect_finds_the_file_among_others() -> None:
    """
    Other files of the repository do not confuse the lookup.

    :returns: Nothing. Passes when the size of the named file is returned.
    :rtype: None
    """
    rig = ModelScopeRig()
    other = ModelSource(SOURCE.repo, "b-model.gguf", "master")
    rig.server.seed_file(other, 5, digest_of(b"zz"))
    rig.server.seed_file(SOURCE, len(CONTENT), DIGEST)
    assert rig.store.inspect(SOURCE).size_bytes == len(CONTENT)


def test_a_file_not_in_the_list_is_unavailable() -> None:
    """
    A file the repository does not list is a missing source.

    :returns: Nothing. Passes when SourceUnavailable names the file.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_file(
        ModelSource(SOURCE.repo, "b-model.gguf", "master"), 5, DIGEST
    )
    with pytest.raises(SourceUnavailable, match=r"a-model\.gguf"):
        rig.store.inspect(SOURCE)


def test_a_file_without_a_sha256_cannot_be_inspected() -> None:
    """
    The store never takes a file it cannot verify.

    :returns: Nothing. Passes when ModelStoreError says the digest is
        missing.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_file(SOURCE, len(CONTENT), None)
    with pytest.raises(ModelStoreError, match="SHA-256"):
        rig.store.inspect(SOURCE)


def test_a_malformed_digest_cannot_be_inspected() -> None:
    """
    A digest that is not 64 hex characters is refused.

    :returns: Nothing. Passes when ModelStoreError is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_file(SOURCE, len(CONTENT), "xyz")
    with pytest.raises(ModelStoreError, match="SHA-256"):
        rig.store.inspect(SOURCE)


@pytest.mark.parametrize("status", [401, 403, 404, 500, 503])
def test_an_error_status_is_unavailable(status: int) -> None:
    """
    Any 4xx or 5xx from the list call is `SourceUnavailable`.

    :param int status: The HTTP status.
    :returns: Nothing. Passes when the status is named in the message.
    :rtype: None
    """
    rig = ModelScopeRig()
    path = FILES_PATH.format(repo=SOURCE.repo)
    rig.server.answer_with(path, httpx.Response(status))
    with pytest.raises(SourceUnavailable, match=str(status)):
        rig.store.inspect(SOURCE)


def test_an_unsuccessful_envelope_is_unavailable() -> None:
    """
    A 200 whose body says `Success: false` is not trusted.

    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    path = FILES_PATH.format(repo=SOURCE.repo)
    body = {"Code": 10010, "Success": False, "Message": "nope"}
    rig.server.answer_with(path, httpx.Response(200, json=body))
    with pytest.raises(SourceUnavailable, match="nope"):
        rig.store.inspect(SOURCE)


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '{"Data": []}'])
def test_an_unreadable_body_is_a_store_error(text: str) -> None:
    """
    A body that is not the expected JSON is `ModelStoreError`.

    :param str text: A body.
    :returns: Nothing. Passes when ModelStoreError is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    path = FILES_PATH.format(repo=SOURCE.repo)
    rig.server.answer_with(path, httpx.Response(200, text=text))
    with pytest.raises(ModelStoreError):
        rig.store.inspect(SOURCE)


def test_a_connection_error_is_unavailable() -> None:
    """
    A transport error never escapes as an httpx error.

    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.make_unreachable(SOURCE)
    with pytest.raises(SourceUnavailable, match="ModelScope"):
        rig.store.inspect(SOURCE)


def test_a_revision_is_percent_encoded() -> None:
    """
    A revision with a slash is sent as one query value.

    :returns: Nothing. Passes when the query holds `release/1`.
    :rtype: None
    """
    rig = ModelScopeRig()
    source = ModelSource(SOURCE.repo, SOURCE.file, "release/1")
    rig.server.seed_file(source, len(CONTENT), DIGEST)
    rig.store.inspect(source)
    assert rig.server.requests[0].url.params["Revision"] == "release/1"
    assert "release%2F1" in str(rig.server.requests[0].url)


def test_licence_reads_the_model_record() -> None:
    """
    The licence is the lower-cased `License` of the model record.

    :returns: Nothing. Passes when `Apache-2.0` is returned as
        `apache-2.0` from the record path.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_licence(SOURCE, " Apache-2.0 ")
    assert rig.store.licence(SOURCE) == "apache-2.0"
    path = rig.server.requests[0].url.path
    assert path == RECORD_PATH.format(repo=SOURCE.repo)


@pytest.mark.parametrize("value", [None, "", "  "])
def test_a_record_without_a_licence_gives_none(value: str | None) -> None:
    """
    An empty or missing licence is unknown, not an error.

    :param str | None value: The `License` value.
    :returns: Nothing. Passes when None is returned.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_licence(SOURCE, value)
    assert rig.store.licence(SOURCE) is None


def test_licence_of_an_unknown_repository_is_unavailable() -> None:
    """
    A repository the server does not know is unavailable.

    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    with pytest.raises(SourceUnavailable):
        rig.store.licence(SOURCE)


def test_a_licence_that_is_not_text_is_a_store_error() -> None:
    """
    A `License` of the wrong type is an unreadable record.

    :returns: Nothing. Passes when ModelStoreError is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    path = RECORD_PATH.format(repo=SOURCE.repo)
    rig.server.answer_with(path, envelope({"License": 7}))
    with pytest.raises(ModelStoreError):
        rig.store.licence(SOURCE)


def test_files_and_remove_use_the_models_directory() -> None:
    """
    Listing and removing work on the finished files of the directory.

    :returns: Nothing. Passes when a seeded file is listed, then removed.
    :rtype: None
    """
    rig = ModelScopeRig()
    (rig.directory / "x.gguf").write_bytes(b"1234")
    (rig.directory / "y.gguf.part").write_bytes(b"12")
    assert [f.name for f in rig.store.files()] == ["x.gguf"]
    rig.store.remove("x.gguf")
    assert rig.store.files() == ()


def part_of(rig: ModelScopeRig) -> Path:
    """
    Give the part file path of the test source.

    :param ModelScopeRig rig: The rig.
    :returns: The `.part` path.
    :rtype: Path
    """
    return rig.directory / f"{SOURCE.file}.part"


def cdn_gets(rig: ModelScopeRig) -> list[httpx.Request]:
    """
    List the requests that reached the CDN.

    :param ModelScopeRig rig: The rig.
    :returns: The CDN requests, in order.
    :rtype: list[httpx.Request]
    """
    return [r for r in rig.server.requests if r.url.host == CDN_HOST]


def test_download_follows_the_redirect_to_the_cdn() -> None:
    """
    The resolve URL answers 302 and the bytes come from the CDN.

    :returns: Nothing. Passes when the file is written, the resolve URL
        was asked once and the CDN once.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    updates = list(rig.store.download(SOURCE))
    assert updates[-1].done
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT
    resolve = RESOLVE_PATH.format(
        repo=SOURCE.repo, revision="master", file=SOURCE.file
    )
    paths = [r.url.path for r in rig.server.requests]
    assert paths.count(resolve) == 1
    assert len(cdn_gets(rig)) == 1
    assert not part_of(rig).exists()


def test_resume_asks_for_a_range_and_resolves_the_url_again() -> None:
    """
    A part file is continued from its size, through a fresh signed URL.

    :returns: Nothing. Passes when the CDN got `Range: bytes=100-`, the
        old signature was not reused and the final file equals the bytes.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])
    list(rig.store.download(SOURCE))
    gets = cdn_gets(rig)
    assert [r.headers.get("range") for r in gets] == ["bytes=100-"]
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_a_cdn_that_ignores_range_restarts_from_zero() -> None:
    """
    A 200 answer to a ranged request replaces the part file.

    :returns: Nothing. Passes when the file equals the bytes, with no
        duplicated prefix.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.honour_range = False
    part_of(rig).write_bytes(CONTENT[:100])
    list(rig.store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_a_range_the_cdn_refuses_restarts_without_a_range() -> None:
    """
    A 416 for the part file's offset makes a full download.

    :returns: Nothing. Passes when the second CDN request has no `Range`
        and the file equals the bytes.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.range_status = 416
    part_of(rig).write_bytes(CONTENT[:100])
    list(rig.store.download(SOURCE))
    ranges = [r.headers.get("range") for r in cdn_gets(rig)]
    assert ranges == ["bytes=100-", None]
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_a_part_file_of_the_full_size_is_verified_without_a_get() -> None:
    """
    A part file that already has every byte is only hashed and renamed.

    :returns: Nothing. Passes when no CDN request was made.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT)
    list(rig.store.download(SOURCE))
    assert cdn_gets(rig) == []
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_a_dropped_body_keeps_the_part_file_for_a_resume() -> None:
    """
    A body shorter than the size is `SourceUnavailable` and resumable.

    :returns: Nothing. Passes when the part keeps the received bytes and a
        second call finishes the file.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.truncate_to = 300
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    assert part_of(rig).stat().st_size == 300
    rig.server.truncate_to = 0
    list(rig.store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_a_wrong_digest_deletes_the_part_file() -> None:
    """
    Bytes that do not match the listed digest leave nothing behind.

    :returns: Nothing. Passes when ChecksumMismatch is raised and neither
        the part nor the final file exists.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_corrupt(rig, SOURCE, CONTENT)
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert not part_of(rig).exists()
    assert not (rig.directory / SOURCE.file).exists()


def test_a_refused_pin_deletes_the_part_file_and_fetches_nothing() -> None:
    """
    A pin that differs from the listed digest stops before the CDN.

    :returns: Nothing. Passes when ChecksumMismatch names the pin, the
        part file is gone and no CDN request was made.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])
    pinned = ModelSource(SOURCE.repo, SOURCE.file, "master", "0" * 64)
    with pytest.raises(ChecksumMismatch) as raised:
        list(rig.store.download(pinned))
    assert raised.value.expected == "0" * 64
    assert not part_of(rig).exists()
    assert cdn_gets(rig) == []


def test_a_cdn_error_is_unavailable() -> None:
    """
    A 403 from the CDN is `SourceUnavailable`, not an httpx error.

    :returns: Nothing. Passes when SourceUnavailable names the status.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.cdn_status = 403
    with pytest.raises(SourceUnavailable, match="403"):
        list(rig.store.download(SOURCE))


def test_more_bytes_than_listed_is_a_store_error() -> None:
    """
    A body longer than the list says is refused and the part deleted.

    :returns: Nothing. Passes when ModelStoreError is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.seed_remote(SOURCE, CONTENT + b"extra", CONTENT)
    rig.server.lie_about_size(SOURCE, len(CONTENT))
    with pytest.raises(ModelStoreError, match="more bytes"):
        list(rig.store.download(SOURCE))
    assert not part_of(rig).exists()


def test_read_head_sends_a_range_and_keeps_only_the_prefix() -> None:
    """
    The head is a ranged GET, cut to the length even if Range is ignored.

    :returns: Nothing. Passes when the first bytes come back and the CDN
        saw `Range: bytes=0-9`.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.honour_range = False
    assert rig.store.read_head(SOURCE, 10) == CONTENT[:10]
    assert cdn_gets(rig)[0].headers["range"] == "bytes=0-9"


def test_read_head_rejects_a_length_below_one() -> None:
    """
    A head of no bytes is a caller error.

    :returns: Nothing. Passes when ValueError is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    with pytest.raises(ValueError, match="length"):
        rig.store.read_head(SOURCE, 0)
