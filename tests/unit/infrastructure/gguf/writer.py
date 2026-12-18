"""A tiny GGUF writer for tests: header and metadata only, no tensors.

The file is ordered constants, functions.
"""

import struct
from pathlib import Path

MAGIC = b"GGUF"
TYPE_U8 = 0
TYPE_U32 = 4
TYPE_F32 = 6
TYPE_BOOL = 7
TYPE_STRING = 8
TYPE_ARRAY = 9
TYPE_U64 = 10
SCALAR_FORMATS = {
    TYPE_U8: "<B",
    TYPE_U32: "<I",
    TYPE_F32: "<f",
    TYPE_BOOL: "<?",
    TYPE_U64: "<Q",
}
Entry = tuple[str, int, object]


def write_gguf(
    path: Path,
    entries: list[Entry],
    version: int = 3,
    magic: bytes = MAGIC,
) -> Path:
    """
    Write a GGUF file with the given metadata and no tensors.

    :param Path path: Where to write.
    :param list[Entry] entries: (key, value type, value) in file order. An
        array value is `(element type, list of elements)`.
    :param int version: The GGUF version to write.
    :param bytes magic: The four magic bytes.
    :returns: The path written.
    :rtype: Path
    """
    head = magic + struct.pack("<IQQ", version, 0, len(entries))
    body = b"".join(_entry(key, kind, value) for key, kind, value in entries)
    path.write_bytes(head + body)
    return path


def _entry(key: str, kind: int, value: object) -> bytes:
    """
    Encode one key-value pair.

    :param str key: The metadata key.
    :param int kind: The value type code.
    :param object value: The value.
    :returns: The encoded pair.
    :rtype: bytes
    """
    return _string(key) + struct.pack("<I", kind) + _value(kind, value)


def _value(kind: int, value: object) -> bytes:
    """
    Encode a value of the given type.

    :param int kind: The value type code.
    :param object value: The value.
    :returns: The encoded value.
    :rtype: bytes
    """
    if kind == TYPE_STRING:
        return _string(str(value))
    if kind == TYPE_ARRAY:
        return _array(value)
    return struct.pack(SCALAR_FORMATS[kind], value)


def _array(value: object) -> bytes:
    """
    Encode an array as element type, count, then the elements.

    :param object value: `(element type, list of elements)`.
    :returns: The encoded array.
    :rtype: bytes
    """
    assert isinstance(value, tuple)
    kind, items = value
    head = struct.pack("<IQ", kind, len(items))
    return head + b"".join(_value(kind, item) for item in items)


def _string(text: str) -> bytes:
    """
    Encode a string as a u64 length then UTF-8 bytes.

    :param str text: The text.
    :returns: The encoded string.
    :rtype: bytes
    """
    data = text.encode("utf-8")
    return struct.pack("<Q", len(data)) + data
