"""Tests for the shared YAML reader and dumper.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.yaml_file import (
    dump_block_yaml,
    parse_yaml_bytes,
    read_yaml_file,
)


class CallerError(Exception):
    """
    The caller's own error, raised through the `fail` callback.
    """


def caller_failure(message: str) -> CallerError:
    """
    Build the caller's own error.

    :param str message: The message.
    :returns: A CallerError with that message.
    :rtype: CallerError
    """
    return CallerError(message)


def failure(message: str) -> ValueError:
    """
    Build the caller's error.

    :param str message: The message.
    :returns: A ValueError with that message.
    :rtype: ValueError
    """
    return ValueError(message)


def test_a_valid_file_is_parsed(tmp_path: Path) -> None:
    """
    A readable YAML file gives its document.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the mapping comes back.
    :rtype: None
    """
    path = tmp_path / "a.yaml"
    path.write_text("a: 1\n", encoding="utf-8")
    assert read_yaml_file(path, failure) == {"a": 1}


def test_an_empty_file_gives_none(tmp_path: Path) -> None:
    """
    An empty file parses to None, left for the caller to handle.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the result is None.
    :rtype: None
    """
    path = tmp_path / "a.yaml"
    path.write_text("", encoding="utf-8")
    assert read_yaml_file(path, failure) is None


def test_a_missing_file_is_a_cannot_read_error(tmp_path: Path) -> None:
    """
    An unreadable file raises the caller's error naming the path.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the message starts with the path and
        `cannot read`.
    :rtype: None
    """
    path = tmp_path / "gone.yaml"
    with pytest.raises(ValueError, match=rf"^{path}: cannot read: "):
        read_yaml_file(path, failure)


def test_an_undecodable_file_is_a_cannot_read_error(tmp_path: Path) -> None:
    """
    A file that is not UTF-8 raises the caller's error.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the message says `cannot read`.
    :rtype: None
    """
    path = tmp_path / "a.yaml"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(ValueError, match=rf"^{path}: cannot read: "):
        read_yaml_file(path, failure)


def test_broken_yaml_is_an_invalid_yaml_error(tmp_path: Path) -> None:
    """
    A syntax error raises the caller's error.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the message says `invalid YAML`.
    :rtype: None
    """
    path = tmp_path / "a.yaml"
    path.write_text("a: [1\n", encoding="utf-8")
    with pytest.raises(ValueError, match=rf"^{path}: invalid YAML: "):
        read_yaml_file(path, failure)


def test_bytes_that_are_not_utf_8_are_an_invalid_yaml_error() -> None:
    """
    Undecodable bytes are reported as invalid YAML.

    :returns: Nothing. Passes when the message says `invalid YAML`.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^x\.yaml: invalid YAML: "):
        parse_yaml_bytes(Path("x.yaml"), b"\xff\xfe\x00", failure)


def test_valid_bytes_are_parsed() -> None:
    """
    UTF-8 YAML bytes give their document.

    :returns: Nothing. Passes when the mapping comes back.
    :rtype: None
    """
    assert parse_yaml_bytes(Path("x"), b"a: 1\n", failure) == {"a": 1}


def test_every_read_error_is_raised_as_the_callers_error(
    tmp_path: Path,
) -> None:
    """
    Missing, undecodable and broken files all raise what `fail` builds.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when each case raises CallerError.
    :rtype: None
    """
    bad = tmp_path / "bad.yaml"
    bad.write_bytes(b"\xff\xfe\x00")
    broken = tmp_path / "broken.yaml"
    broken.write_text("a: [1\n", encoding="utf-8")
    for path in (tmp_path / "gone.yaml", bad, broken):
        with pytest.raises(CallerError):
            read_yaml_file(path, caller_failure)


def test_a_single_bad_byte_is_not_replaced_silently() -> None:
    """
    One undecodable byte inside valid YAML is an error, not a U+FFFD.

    :returns: Nothing. Passes when the invalid YAML error is raised.
    :rtype: None
    """
    with pytest.raises(CallerError, match=r"^x: invalid YAML: "):
        parse_yaml_bytes(Path("x"), b"a: \xff\n", caller_failure)


def test_a_python_object_tag_is_refused(tmp_path: Path) -> None:
    """
    A document that asks for a Python call is refused, not run.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the invalid YAML error is raised.
    :rtype: None
    """
    path = tmp_path / "evil.yaml"
    path.write_text(
        "x: !!python/object/apply:os.getcwd []\n", encoding="utf-8"
    )
    with pytest.raises(CallerError, match=r"invalid YAML: "):
        read_yaml_file(path, caller_failure)


def test_the_dump_keeps_key_order_and_uses_literal_blocks() -> None:
    """
    The dump keeps insertion order and writes multi-line text as `|`.

    :returns: Nothing. Passes when the text is the exact expected YAML.
    :rtype: None
    """
    text = dump_block_yaml({"z": "a\nb\n", "a": 1})
    assert text == "z: |\n  a\n  b\na: 1\n"
