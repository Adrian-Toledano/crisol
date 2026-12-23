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
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
    resolve_url,
)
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


def test_a_206_that_starts_elsewhere_is_not_appended() -> None:
    """
    A 206 whose `Content-Range` does not start at the part size is refused.

    :returns: Nothing. Passes when SourceUnavailable is raised and the
        part file still holds only the bytes it had.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.range_shift = 7
    part_of(rig).write_bytes(CONTENT[:100])
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    assert part_of(rig).read_bytes() == CONTENT[:100]


def test_a_206_without_a_content_range_is_not_appended() -> None:
    """
    A 206 that does not say which bytes it carries is refused.

    :returns: Nothing. Passes when SourceUnavailable is raised and the
        part file is unchanged.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    part_of(rig).write_bytes(CONTENT[:100])

    def strip(request: httpx.Request) -> httpx.Response:
        response = rig.server.handle(request)
        if response.status_code == 206:
            del response.headers["content-range"]
        return response

    store = ModelScopeModelStore(
        rig.directory,
        client=httpx.Client(transport=httpx.MockTransport(strip)),
    )
    with pytest.raises(SourceUnavailable):
        list(store.download(SOURCE))
    assert part_of(rig).read_bytes() == CONTENT[:100]


def test_a_redirect_to_http_is_refused() -> None:
    """
    A hop to a plain http URL is never followed.

    :returns: Nothing. Passes when SourceUnavailable names https and the
        CDN, which only the http URL points to, was not asked.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    resolve = RESOLVE_PATH.format(
        repo=SOURCE.repo, revision="master", file=SOURCE.file
    )
    rig.server.answer_with(
        resolve,
        httpx.Response(
            302, headers={"location": f"http://{CDN_HOST}/{SOURCE.file}"}
        ),
    )
    with pytest.raises(SourceUnavailable) as raised:
        list(rig.store.download(SOURCE))
    assert "https" in str(raised.value)
    assert cdn_gets(rig) == []


def test_a_later_redirect_hop_to_http_is_refused() -> None:
    """
    Every hop is checked, not only the first.

    :returns: Nothing. Passes when an https hop that leads to an http hop
        raises SourceUnavailable before the final URL is requested.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    resolve = RESOLVE_PATH.format(
        repo=SOURCE.repo, revision="master", file=SOURCE.file
    )
    rig.server.answer_with(
        resolve,
        httpx.Response(302, headers={"location": "https://ms.test/hop"}),
    )
    rig.server.answer_with(
        "/hop",
        httpx.Response(302, headers={"location": "http://ms.test/final"}),
    )
    with pytest.raises(SourceUnavailable):
        list(rig.store.download(SOURCE))
    assert "/final" not in [r.url.path for r in rig.server.requests]


def test_read_head_refuses_a_redirect_to_http() -> None:
    """
    The ranged read follows the same https-only rule as the download.

    :returns: Nothing. Passes when SourceUnavailable is raised and the CDN
        was not asked.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    resolve = RESOLVE_PATH.format(
        repo=SOURCE.repo, revision="master", file=SOURCE.file
    )
    rig.server.answer_with(
        resolve,
        httpx.Response(302, headers={"location": "http://cdn.ms.test/x"}),
    )
    with pytest.raises(SourceUnavailable):
        rig.store.read_head(SOURCE, 16)
    assert cdn_gets(rig) == []


def test_the_resolve_url_percent_encodes_the_revision() -> None:
    """
    A revision with a slash stays one path segment.

    :returns: Nothing. Passes when the revision is one encoded segment.
    :rtype: None
    """
    source = ModelSource("a/b", "f.gguf", "feat/x")
    url = resolve_url("https://ms.test", source)
    assert url == "https://ms.test/models/a/b/resolve/feat%2Fx/f.gguf"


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


def files_path() -> str:
    """
    Give the file list path of the test source.

    :returns: The URL path.
    :rtype: str
    """
    return FILES_PATH.format(repo=SOURCE.repo)


def entry(**fields: object) -> dict[str, object]:
    """
    Build a file list entry of the test source, with some fields changed.

    :param object fields: Fields that replace the good ones.
    :returns: The entry.
    :rtype: dict[str, object]
    """
    good: dict[str, object] = {
        "Path": SOURCE.file,
        "Size": len(CONTENT),
        "Sha256": DIGEST,
    }
    return {**good, **fields}


def list_with(rig: ModelScopeRig, *entries: dict[str, object]) -> None:
    """
    Make the file list answer with exactly these entries.

    :param ModelScopeRig rig: The rig.
    :param dict[str, object] entries: The entries of `Files`.
    :returns: Nothing.
    :rtype: None
    """
    rig.server.answer_with(files_path(), envelope({"Files": list(entries)}))


@pytest.mark.parametrize(
    ("status", "unavailable"), [(399, False), (400, True), (401, True)]
)
def test_the_error_boundary_is_status_400(
    status: int, unavailable: bool
) -> None:
    """
    A status below 400 is not an error; 400 and above is.

    :param int status: The status of the list reply.
    :param bool unavailable: Whether SourceUnavailable is expected.
    :returns: Nothing. Passes when only 400 and 401 raise.
    :rtype: None
    """
    rig = ModelScopeRig()
    body = {"Success": True, "Data": {"Files": [entry()]}}
    rig.server.answer_with(files_path(), httpx.Response(status, json=body))
    if unavailable:
        with pytest.raises(SourceUnavailable, match=str(status)):
            rig.store.inspect(SOURCE)
    else:
        assert rig.store.inspect(SOURCE).size_bytes == len(CONTENT)


def test_a_416_without_a_range_is_unavailable_and_does_not_loop() -> None:
    """
    A 416 to a GET that asked for no range is an error, not a retry.

    :returns: Nothing. Passes when SourceUnavailable names 416 and the CDN
        saw one request without a part file, and two with one.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.cdn_status = 416
    with pytest.raises(SourceUnavailable, match="416"):
        list(rig.store.download(SOURCE))
    assert len(cdn_gets(rig)) == 1
    part_of(rig).write_bytes(CONTENT[:100])
    with pytest.raises(SourceUnavailable, match="416"):
        list(rig.store.download(SOURCE))
    assert len(cdn_gets(rig)) == 3


def test_a_finished_file_with_wrong_content_is_a_mismatch_without_a_get() -> (
    None
):
    """
    A final file of the right size but other bytes is caught by the hash.

    :returns: Nothing. Passes when ChecksumMismatch is raised and the CDN
        was not asked.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    (rig.directory / SOURCE.file).write_bytes(b"x" * len(CONTENT))
    with pytest.raises(ChecksumMismatch):
        list(rig.store.download(SOURCE))
    assert cdn_gets(rig) == []


@pytest.mark.parametrize("size", [0, True, -5, "7", 1.5])
def test_a_list_entry_with_a_bad_size_is_a_store_error(size: object) -> None:
    """
    A size that is zero, a bool, negative or not a whole number is refused.

    :param object size: The `Size` of the entry.
    :returns: Nothing. Passes when ModelStoreError names the SHA-256.
    :rtype: None
    """
    rig = ModelScopeRig()
    list_with(rig, entry(Size=size))
    with pytest.raises(ModelStoreError, match="SHA-256"):
        rig.store.inspect(SOURCE)


def test_a_digest_of_65_hex_characters_is_refused() -> None:
    """
    A digest one character too long is not a SHA-256.

    :returns: Nothing. Passes when ModelStoreError is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    list_with(rig, entry(Sha256=DIGEST + "a"))
    with pytest.raises(ModelStoreError, match="SHA-256"):
        rig.store.inspect(SOURCE)


def test_an_uppercase_digest_is_accepted_in_lower_case() -> None:
    """
    The list may write the digest in capitals; the store keeps lower case.

    :returns: Nothing. Passes when the remote digest is the lower-case one.
    :rtype: None
    """
    rig = ModelScopeRig()
    list_with(rig, entry(Sha256=DIGEST.upper()))
    assert rig.store.inspect(SOURCE).sha256 == DIGEST


def test_a_file_in_a_subfolder_is_not_the_file() -> None:
    """
    `sub/<file>` is another file than `<file>`: no suffix matching.

    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    rig = ModelScopeRig()
    list_with(rig, entry(Path=f"sub/{SOURCE.file}"))
    with pytest.raises(SourceUnavailable):
        rig.store.inspect(SOURCE)


def test_a_base_url_with_a_trailing_slash_gives_no_double_slash() -> None:
    """
    The store trims the slash, so a path never starts with `//`.

    :returns: Nothing. Passes when the requested URL has one slash before
        `api`.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    store = ModelScopeModelStore(
        rig.directory, base_url="https://ms.test/", client=rig.server.client()
    )
    store.inspect(SOURCE)
    url = str(rig.server.requests[0].url)
    assert url.startswith("https://ms.test/api/v1/")
    assert "//api" not in url


def test_a_chunk_size_below_one_is_refused() -> None:
    """
    A chunk of zero bytes would never advance.

    :returns: Nothing. Passes when ValueError is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="chunk_bytes"):
        ModelScopeModelStore(Path("unused"), chunk_bytes=0)


def test_a_transport_error_names_its_type_in_every_call() -> None:
    """
    Whatever call fails to connect, the message names the error type.

    :returns: Nothing. Passes when inspect, read_head and download say
        `ConnectError`.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.make_unreachable(SOURCE)
    calls = (
        lambda: rig.store.inspect(SOURCE),
        lambda: rig.store.read_head(SOURCE, 16),
    )
    for call in calls:
        with pytest.raises(SourceUnavailable, match="ConnectError"):
            call()
    broken = ModelScopeRig()
    seed_good(broken, SOURCE, CONTENT)

    def fail(request: httpx.Request) -> httpx.Response:
        if request.url.path.startswith("/models/"):
            raise httpx.ConnectError("no route")
        return broken.server.handle(request)

    store = ModelScopeModelStore(
        broken.directory,
        client=httpx.Client(transport=httpx.MockTransport(fail)),
    )
    with pytest.raises(SourceUnavailable, match="ConnectError"):
        list(store.download(SOURCE))


def test_a_one_byte_range_the_cdn_refuses_restarts() -> None:
    """
    A part file of a single byte is still resumed, and a 416 restarts it.

    :returns: Nothing. Passes when the file equals the bytes.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.range_status = 416
    part_of(rig).write_bytes(CONTENT[:1])
    list(rig.store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT


def test_the_chunk_size_sets_the_progress_steps() -> None:
    """
    A one byte chunk gives one update per byte; one is a valid size.

    :returns: Nothing. Passes when the updates equal the file size.
    :rtype: None
    """
    rig = ModelScopeRig(chunk_bytes=1)
    content = b"abcdef"
    seed_good(rig, SOURCE, content)
    assert len(list(rig.store.download(SOURCE))) == len(content)


def test_a_206_that_starts_elsewhere_says_where_it_should_start() -> None:
    """
    The refusal names the byte that was asked for.

    :returns: Nothing. Passes when the message holds the offset.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.range_shift = 3
    part_of(rig).write_bytes(CONTENT[:100])
    with pytest.raises(SourceUnavailable, match="start at 100"):
        list(rig.store.download(SOURCE))


def test_a_failed_envelope_without_a_message_says_so() -> None:
    """
    `Success: false` with no `Message` still gives a reason.

    :returns: Nothing. Passes when the message says no reason was given.
    :rtype: None
    """
    rig = ModelScopeRig()
    body = {"Code": 1, "Success": False}
    rig.server.answer_with(files_path(), httpx.Response(200, json=body))
    with pytest.raises(SourceUnavailable, match="no reason given"):
        rig.store.inspect(SOURCE)


@pytest.mark.parametrize(
    ("data", "words"),
    [
        ({"Files": "no"}, "unreadable file list"),
        ({"Files": [entry(Size=None)]}, "Size and Sha256"),
    ],
)
def test_a_bad_list_names_what_is_wrong(
    data: dict[str, object], words: str
) -> None:
    """
    An unreadable list or entry says which part failed.

    :param dict[str, object] data: The `Data` member to serve.
    :param str words: Text the message must hold.
    :returns: Nothing. Passes when ModelStoreError holds the text.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.answer_with(files_path(), envelope(data))
    with pytest.raises(ModelStoreError, match=words):
        rig.store.inspect(SOURCE)


@pytest.mark.parametrize("text", ["[1]", '{"Data": 3}'])
def test_an_unreadable_reply_says_so(text: str) -> None:
    """
    A body that is not an envelope says the reply is unreadable.

    :param str text: The body.
    :returns: Nothing. Passes when ModelStoreError holds the words.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.answer_with(files_path(), httpx.Response(200, text=text))
    with pytest.raises(ModelStoreError, match="unreadable reply"):
        rig.store.inspect(SOURCE)


def test_a_licence_that_is_not_text_says_so() -> None:
    """
    A `License` of the wrong type names the licence.

    :returns: Nothing. Passes when the message says unreadable licence.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.answer_with(
        RECORD_PATH.format(repo=SOURCE.repo), envelope({"License": 5})
    )
    with pytest.raises(ModelStoreError, match="unreadable licence"):
        rig.store.licence(SOURCE)


def test_a_file_of_one_byte_is_listed() -> None:
    """
    The smallest size a file may have is one byte.

    :returns: Nothing. Passes when a one byte entry is accepted.
    :rtype: None
    """
    rig = ModelScopeRig()
    list_with(rig, entry(Size=1))
    assert rig.store.inspect(SOURCE).size_bytes == 1


@pytest.mark.parametrize("text", ["[1]", '{"Data": 3}', "nope"])
def test_an_unreadable_reply_message_is_exact(text: str) -> None:
    """
    The message of an unreadable reply is exactly the documented one.

    :param str text: The body.
    :returns: Nothing. Passes when the whole message matches.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.answer_with(files_path(), httpx.Response(200, text=text))
    with pytest.raises(ModelStoreError) as caught:
        rig.store.inspect(SOURCE)
    assert str(caught.value) == "ModelScope gave an unreadable reply"


def test_a_failed_envelope_without_a_message_is_exact() -> None:
    """
    The default reason is the whole text after the colon.

    :returns: Nothing. Passes when the whole message matches.
    :rtype: None
    """
    rig = ModelScopeRig()
    body = {"Code": 1, "Success": False}
    rig.server.answer_with(files_path(), httpx.Response(200, json=body))
    with pytest.raises(SourceUnavailable) as caught:
        rig.store.inspect(SOURCE)
    assert str(caught.value) == (
        "ModelScope refused the request: no reason given"
    )


def test_an_unreadable_file_list_message_is_exact() -> None:
    """
    The message of a file list that is not a list is exact.

    :returns: Nothing. Passes when the whole message matches.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.answer_with(files_path(), envelope({"Files": "no"}))
    with pytest.raises(ModelStoreError) as caught:
        rig.store.inspect(SOURCE)
    assert str(caught.value) == "ModelScope gave an unreadable file list"


def test_an_entry_without_a_digest_message_is_exact() -> None:
    """
    The message of a refused entry names the file and the cause.

    :returns: Nothing. Passes when the whole message matches.
    :rtype: None
    """
    rig = ModelScopeRig()
    list_with(rig, entry(Size=None))
    with pytest.raises(ModelStoreError) as caught:
        rig.store.inspect(SOURCE)
    assert str(caught.value) == (
        f"cannot obtain the SHA-256 of {SOURCE.file}: ModelScope listed "
        "no valid Size and Sha256"
    )


def test_an_unreadable_licence_message_is_exact() -> None:
    """
    The message of a licence that is not text is exact.

    :returns: Nothing. Passes when the whole message matches.
    :rtype: None
    """
    rig = ModelScopeRig()
    rig.server.answer_with(
        RECORD_PATH.format(repo=SOURCE.repo), envelope({"License": 5})
    )
    with pytest.raises(ModelStoreError) as caught:
        rig.store.licence(SOURCE)
    assert str(caught.value) == "ModelScope gave an unreadable licence"


def test_a_base_url_ending_in_x_keeps_its_last_letter() -> None:
    """
    Only slashes are trimmed from the base URL, never other letters.

    :returns: Nothing. Passes when the host still ends in `x` (httpx
        lower-cases the `X`).
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    store = ModelScopeModelStore(
        rig.directory, base_url="https://msX/", client=rig.server.client()
    )
    store.inspect(SOURCE)
    assert rig.server.requests[0].url.host == "msx"


def test_a_vanished_part_file_does_not_break_a_refused_range() -> None:
    """
    A 416 for a part file that is already gone still restarts cleanly.

    :returns: Nothing. Passes when the download finishes with the bytes.
    :rtype: None
    """
    rig = ModelScopeRig()
    seed_good(rig, SOURCE, CONTENT)
    rig.server.range_status = 416
    part = part_of(rig)
    part.write_bytes(CONTENT[:100])

    def handle(request: httpx.Request) -> httpx.Response:
        if "range" in request.headers:
            part.unlink(missing_ok=True)
        return rig.server.handle(request)

    store = ModelScopeModelStore(
        rig.directory,
        base_url="https://ms.test",
        chunk_bytes=64,
        client=httpx.Client(transport=httpx.MockTransport(handle)),
    )
    list(store.download(SOURCE))
    assert (rig.directory / SOURCE.file).read_bytes() == CONTENT
