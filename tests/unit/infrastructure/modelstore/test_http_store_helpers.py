"""Unit tests for the helpers shared by the HTTP and hub stores.

The file is ordered constants, then tests.
"""

from pathlib import Path
from unittest.mock import Mock

import pytest

from crisol.domain.errors import ModelStoreError
from crisol.infrastructure.modelstore.http_store import (
    auth_headers,
    default_client,
    masked_error,
)
from crisol.infrastructure.modelstore.part_files import (
    check_not_over,
    remove_model_file,
)

TOKEN = "hf_secret_token"


def test_default_client_has_the_documented_timeouts() -> None:
    """
    The client waits 60 seconds in general and 10 to connect.

    :returns: None; a pass means every timeout of the client is set.
    :rtype: None
    """
    client = default_client()
    try:
        timeout = client.timeout
        assert (timeout.read, timeout.write, timeout.pool) == (
            60.0,
            60.0,
            60.0,
        )
        assert timeout.connect == 10.0
    finally:
        client.close()


def test_masked_error_names_the_type_and_hides_the_token() -> None:
    """
    The text is `Type: message` with the token replaced by `***`.

    :returns: None; a pass means the exact text has no token.
    :rtype: None
    """
    error = ValueError(f"bad {TOKEN} and {TOKEN}")
    assert masked_error(TOKEN, error) == "ValueError: bad *** and ***"


@pytest.mark.parametrize("token", [None, ""])
def test_masked_error_without_a_token_keeps_the_message(
    token: str | None,
) -> None:
    """
    No token (or an empty one) leaves the message as it is.

    :param str | None token: A missing or empty token.
    :returns: None; a pass means the text is unchanged.
    :rtype: None
    """
    assert masked_error(token, OSError("disk full")) == "OSError: disk full"


def test_auth_headers_use_the_authorization_name() -> None:
    """
    The bearer token goes in a header named exactly `Authorization`.

    :returns: None; a pass means the key and value are exact and the
        given headers are kept.
    :rtype: None
    """
    headers = auth_headers(TOKEN, {"Range": "bytes=0-1"})
    assert headers == {
        "Range": "bytes=0-1",
        "Authorization": f"Bearer {TOKEN}",
    }


def test_remove_model_file_reports_a_failed_deletion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    A deletion that fails is a ModelStoreError naming the file and cause.

    :param Path tmp_path: Temporary directory.
    :param pytest.MonkeyPatch monkeypatch: Makes the unlink fail.
    :returns: None; a pass means the message names file and cause.
    :rtype: None
    """
    (tmp_path / "m.gguf").write_bytes(b"x")

    monkeypatch.setattr(Path, "unlink", Mock(side_effect=OSError("read-only")))
    with pytest.raises(ModelStoreError) as caught:
        remove_model_file(tmp_path, "m.gguf")
    assert str(caught.value) == "cannot remove m.gguf: read-only"


def test_check_not_over_tolerates_a_missing_part_file(
    tmp_path: Path,
) -> None:
    """
    An oversized body is a ModelStoreError even if the part is gone.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means ModelStoreError, not FileNotFoundError.
    :rtype: None
    """
    part = tmp_path / "m.gguf.part"
    with pytest.raises(ModelStoreError):
        check_not_over(part, 11, 10)


def test_check_not_over_removes_the_part_file(tmp_path: Path) -> None:
    """
    An oversized body deletes the part file; an exact one keeps it.

    :param Path tmp_path: Temporary directory.
    :returns: None; a pass means the file is deleted only when over.
    :rtype: None
    """
    part = tmp_path / "m.gguf.part"
    part.write_bytes(b"x")
    check_not_over(part, 10, 10)
    assert part.exists()
    with pytest.raises(ModelStoreError):
        check_not_over(part, 11, 10)
    assert not part.exists()
