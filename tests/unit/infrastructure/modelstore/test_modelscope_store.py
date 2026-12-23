"""Unit tests for ModelScopeModelStore beyond the shared contract.

A `FakeModelScope` over `httpx.MockTransport` plays the server; nothing
touches the network.

The file is ordered constants, then tests.
"""

import httpx
import pytest

from crisol.domain.errors import ModelStoreError, SourceUnavailable
from crisol.domain.model_files import ModelSource
from tests.contracts.modelscope_store_support import (
    FILES_PATH,
    RECORD_PATH,
    ModelScopeRig,
    digest_of,
    envelope,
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
