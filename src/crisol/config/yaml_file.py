"""Read and write YAML for the config files and the generated config.

One reader turns every read or parse failure into the caller's own error,
so the files that read YAML share the messages `cannot read` and `invalid
YAML`. One dumper writes the generated llama-swap config.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml


class BlockDumper(yaml.SafeDumper):
    """
    A dumper that writes multi-line text as a literal block (`|`).
    """


def represent_text(dumper: yaml.SafeDumper, value: str) -> yaml.Node:
    """
    Represent text, using a literal block when it has a newline.

    :param yaml.SafeDumper dumper: The dumper.
    :param str value: The text.
    :returns: The YAML node.
    :rtype: yaml.Node
    """
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


BlockDumper.add_representer(str, represent_text)


def read_yaml_file(path: Path, fail: Callable[[str], Exception]) -> Any:
    """
    Read a UTF-8 YAML file, turning every failure into the caller's error.

    :param Path path: The file.
    :param Callable[[str], Exception] fail: Builds the error to raise from
        a message.
    :returns: The parsed document; None for an empty file.
    :rtype: Any
    :raises Exception: What `fail` builds, with `<path>: cannot read: ...`
        for an unreadable or undecodable file and `<path>: invalid YAML:
        ...` for broken YAML.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise fail(f"{path}: cannot read: {error}") from error
    return parse_yaml(path, text, fail)


def parse_yaml_bytes(
    path: Path, raw: bytes, fail: Callable[[str], Exception]
) -> Any:
    """
    Parse UTF-8 YAML bytes, turning every failure into the caller's error.

    :param Path path: The file the bytes came from, for messages.
    :param bytes raw: The file content.
    :param Callable[[str], Exception] fail: Builds the error to raise from
        a message.
    :returns: The parsed document; None for empty content.
    :rtype: Any
    :raises Exception: What `fail` builds, with `<path>: invalid YAML: ...`
        for bytes that are not UTF-8 or not YAML.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise fail(f"{path}: invalid YAML: {error}") from error
    return parse_yaml(path, text, fail)


def parse_yaml(path: Path, text: str, fail: Callable[[str], Exception]) -> Any:
    """
    Parse YAML text, turning a syntax error into the caller's error.

    :param Path path: The file the text came from, for messages.
    :param str text: The YAML text.
    :param Callable[[str], Exception] fail: Builds the error to raise from
        a message.
    :returns: The parsed document; None for empty text.
    :rtype: Any
    :raises Exception: What `fail` builds, with `<path>: invalid YAML: ...`.
    """
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise fail(f"{path}: invalid YAML: {error}") from error


def dump_block_yaml(document: dict[str, Any]) -> str:
    """
    Dump a mapping in key order, multi-line text as literal blocks.

    :param dict[str, Any] document: The mapping.
    :returns: The YAML text, wide enough that no line is folded.
    :rtype: str
    """
    return yaml.dump(document, Dumper=BlockDumper, sort_keys=False, width=1000)
