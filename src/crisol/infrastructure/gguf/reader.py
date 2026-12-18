"""Read the attention geometry from a GGUF header (versions 2 and 3).

Only the magic, the version and the metadata key-value pairs are read, with
`struct`. Tensor info and tensor data are never touched. The metadata sits
at the start of the file, so `parse_gguf_head` reads it from just the first
bytes of a file that is not on disk; if those bytes end inside the metadata
it raises `TruncatedGguf`, so the caller can fetch a longer head.

Values of keys we do not need (tokenizer arrays have 150k+ entries) are
stepped over: fixed size elements by one seek, strings by their length
prefix.

Per-layer arrays: `head_count` and `head_count_kv` may be arrays with one
entry per layer (hybrid or Deci-style models; 0 means no attention in that
layer). They are kept per layer, so the fit check sums them exactly. A
missing `head_count_kv` means multi-head attention (llama.cpp uses
`head_count`). A missing `key_length`/`value_length` falls back to
`embedding_length / head_count`.

The file is ordered constants, classes, functions.
"""

import re
import struct
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from crisol.domain.errors import InvalidGguf, TruncatedGguf
from crisol.domain.gguf import GgufHeader

MAGIC = b"GGUF"
SUPPORTED_VERSIONS = frozenset({2, 3})
TYPE_STRING = 8
TYPE_ARRAY = 9
INTEGER_FORMATS = {
    0: "<B",
    1: "<b",
    2: "<H",
    3: "<h",
    4: "<I",
    5: "<i",
    10: "<Q",
    11: "<q",
}
OTHER_SIZES = {6: 4, 7: 1, 12: 8}
MAX_ARRAY_DEPTH = 8
SPLIT_NAME = re.compile(r"-\d+-of-\d+\.gguf$")
ARCHITECTURE_KEY = "general.architecture"
WANTED_SUFFIXES = (
    "block_count",
    "context_length",
    "embedding_length",
    "attention.head_count",
    "attention.head_count_kv",
    "attention.key_length",
    "attention.value_length",
)
Value = int | str | list[int]


class _Reader:
    """
    A bounds-checked cursor over an open GGUF file, or the head of one.

    `size` is what the stream holds and `total` what the whole file holds.
    They are equal for a complete file. Running out of bytes while
    `size < total` means more bytes would help (`TruncatedGguf`); running
    past `total` means the file is malformed (`InvalidGguf`).

    :ivar BinaryIO file: The open stream.
    :ivar int size: The bytes in the stream.
    :ivar int total: The size of the whole file in bytes.
    :ivar str label: The path or name, used in error messages.
    """

    def __init__(
        self, file: BinaryIO, size: int, total: int, label: str
    ) -> None:
        """
        Build the cursor.

        :param BinaryIO file: The open stream.
        :param int size: The bytes in the stream.
        :param int total: The size of the whole file in bytes.
        :param str label: The path or name, used in error messages.
        :returns: Nothing.
        :rtype: None
        """
        self.file = file
        self.size = size
        self.total = total
        self.label = label

    def fail(self, reason: str) -> InvalidGguf:
        """
        Build an error that names the file.

        :param str reason: What is wrong.
        :returns: The error to raise.
        :rtype: InvalidGguf
        """
        return InvalidGguf(f"{self.label}: {reason}")

    def short(self) -> InvalidGguf:
        """
        Build the error for running out of bytes.

        :returns: `TruncatedGguf` when the stream is only the head of a
            longer file, else `InvalidGguf`.
        :rtype: InvalidGguf
        """
        if self.size < self.total:
            return TruncatedGguf(
                f"{self.label}: head ends inside the metadata"
            )
        return self.fail("file is truncated")

    def take(self, count: int) -> bytes:
        """
        Read exactly `count` bytes.

        :param int count: How many bytes.
        :returns: The bytes.
        :rtype: bytes
        :raises InvalidGguf: If the stream ends first (`TruncatedGguf` for
            a head).
        """
        data = self.file.read(count)
        if len(data) != count:
            raise self.short()
        return data

    def unpack(self, fmt: str) -> int:
        """
        Read one number.

        :param str fmt: A little-endian struct format for one value.
        :returns: The number.
        :rtype: int
        :raises InvalidGguf: If the stream ends first (`TruncatedGguf` for
            a head).
        """
        (value,) = struct.unpack(fmt, self.take(struct.calcsize(fmt)))
        return int(value)

    def skip(self, count: int) -> None:
        """
        Step over `count` bytes without reading them.

        :param int count: How many bytes.
        :returns: Nothing.
        :rtype: None
        :raises InvalidGguf: If that goes past the end of the file, or
            `TruncatedGguf` if only past the end of the head.
        """
        position = self.file.tell()
        if count > self.total - position:
            raise self.fail("file is truncated")
        if count > self.size - position:
            raise self.short()
        self.file.seek(count, 1)

    def string(self) -> str:
        """
        Read a length-prefixed UTF-8 string.

        :returns: The text.
        :rtype: str
        :raises InvalidGguf: If the stream ends first (`TruncatedGguf` for
            a head) or the length is more than the file.
        """
        length = self.unpack("<Q")
        if length > self.total:
            raise self.fail("file is truncated")
        return self.take(length).decode("utf-8", errors="replace")


@dataclass(frozen=True, slots=True)
class _Fields:
    """
    The wanted keys of one file, looked up under its architecture.

    :ivar str architecture: The architecture prefix.
    :ivar dict[str, Value] found: Wanted key to value.
    """

    architecture: str
    found: dict[str, Value]

    def get(self, suffix: str) -> Value | None:
        """
        Look up `<architecture>.<suffix>`.

        :param str suffix: The key without the architecture prefix.
        :returns: The value, or None when absent.
        :rtype: Value | None
        """
        return self.found.get(f"{self.architecture}.{suffix}")


def read_gguf_header(path: Path) -> GgufHeader:
    """
    Read the attention geometry of a GGUF file.

    :param Path path: The `.gguf` file.
    :returns: The header facts, with the whole file size.
    :rtype: GgufHeader
    :raises InvalidGguf: If the file is not a readable GGUF; the message
        names the path.
    """
    reject_split(path.name, str(path))
    try:
        with path.open("rb") as file:
            size = path.stat().st_size
            return read_stream(_Reader(file, size, size, str(path)))
    except OSError as error:
        raise InvalidGguf(f"{path}: cannot read file: {error}") from error


def parse_gguf_head(head: bytes, file_size: int, name: str) -> GgufHeader:
    """
    Read the attention geometry from the first bytes of a GGUF file.

    The metadata comes first in the file, so the head is enough once it
    holds the whole metadata section. The tensors are never needed.

    :param bytes head: The first bytes of the file.
    :param int file_size: The size of the whole file in bytes.
    :param str name: The file name, used in error messages.
    :returns: The header facts, with the whole file size.
    :rtype: GgufHeader
    :raises TruncatedGguf: If the head ends inside the metadata and the
        file is longer than the head; a longer head may work.
    :raises InvalidGguf: If the bytes are not a readable GGUF; the message
        names the file.
    """
    reject_split(name, name)
    reader = _Reader(BytesIO(head), len(head), file_size, name)
    return read_stream(reader)


def reject_split(name: str, label: str) -> None:
    """
    Refuse a shard of a split model: its size would be underestimated.

    :param str name: The file name.
    :param str label: The path or name for the message.
    :returns: Nothing.
    :rtype: None
    :raises InvalidGguf: If the name is a shard (`-00001-of-00003.gguf`).
    """
    if SPLIT_NAME.search(name):
        raise InvalidGguf(f"{label}: split GGUF files are not supported")


def read_stream(reader: _Reader) -> GgufHeader:
    """
    Read the preamble and the metadata, then build the header.

    :param _Reader reader: The cursor at the start of the file.
    :returns: The header facts, with the size of the whole file.
    :rtype: GgufHeader
    :raises InvalidGguf: If the stream is not a readable GGUF
        (`TruncatedGguf` if it is a head that is too short).
    """
    count = read_preamble(reader)
    found = read_metadata(reader, count)
    return build_header(reader, found, reader.total)


def read_preamble(reader: _Reader) -> int:
    """
    Check the magic and version and return the metadata entry count.

    :param _Reader reader: The cursor at the file start.
    :returns: The number of key-value pairs.
    :rtype: int
    :raises InvalidGguf: If the magic or version is wrong.
    """
    if reader.take(len(MAGIC)) != MAGIC:
        raise reader.fail("not a GGUF file (bad magic)")
    version = reader.unpack("<I")
    if version not in SUPPORTED_VERSIONS:
        raise reader.fail(f"unsupported GGUF version {version}")
    reader.unpack("<Q")  # tensor count, unused
    return reader.unpack("<Q")


def read_metadata(reader: _Reader, count: int) -> dict[str, Value]:
    """
    Read the wanted keys and step over the rest.

    :param _Reader reader: The cursor after the preamble.
    :param int count: The number of key-value pairs.
    :returns: Wanted key to value.
    :rtype: dict[str, Value]
    """
    found: dict[str, Value] = {}
    for _ in range(count):
        key = reader.string()
        kind = reader.unpack("<I")
        if is_wanted(key):
            found[key] = read_value(reader, kind)
        else:
            skip_value(reader, kind, 0)
    return found


def is_wanted(key: str) -> bool:
    """
    Tell whether a key feeds the header.

    :param str key: A metadata key.
    :returns: True for the architecture and the geometry keys.
    :rtype: bool
    """
    if key == ARCHITECTURE_KEY:
        return True
    return key.endswith(WANTED_SUFFIXES)


def read_value(reader: _Reader, kind: int) -> Value:
    """
    Read a string, an integer or an array of integers.

    :param _Reader reader: The cursor at the value.
    :param int kind: The GGUF value type code.
    :returns: The value.
    :rtype: Value
    :raises InvalidGguf: If the type is not usable for a wanted key.
    """
    if kind in INTEGER_FORMATS:
        return reader.unpack(INTEGER_FORMATS[kind])
    if kind == TYPE_STRING:
        return reader.string()
    if kind == TYPE_ARRAY:
        return read_int_array(reader)
    raise reader.fail(f"unexpected value type {kind} for a wanted key")


def read_int_array(reader: _Reader) -> list[int]:
    """
    Read an array whose elements are integers.

    :param _Reader reader: The cursor after the array's type code.
    :returns: The elements.
    :rtype: list[int]
    :raises InvalidGguf: If the elements are not integers.
    """
    kind = reader.unpack("<I")
    count = reader.unpack("<Q")
    if kind not in INTEGER_FORMATS:
        raise reader.fail("expected an array of integers")
    if count > reader.total:
        raise reader.fail("file is truncated")
    return [reader.unpack(INTEGER_FORMATS[kind]) for _ in range(count)]


def skip_value(reader: _Reader, kind: int, depth: int) -> None:
    """
    Step over a value of any type without loading it.

    :param _Reader reader: The cursor at the value.
    :param int kind: The GGUF value type code.
    :param int depth: How many arrays enclose this value.
    :returns: Nothing.
    :rtype: None
    :raises InvalidGguf: If the type is unknown, the file is cut short or
        arrays nest too deep.
    """
    if kind == TYPE_STRING:
        reader.skip(reader.unpack("<Q"))
    elif kind == TYPE_ARRAY:
        skip_array(reader, depth + 1)
    else:
        reader.skip(fixed_size(reader, kind))


def fixed_size(reader: _Reader, kind: int) -> int:
    """
    Give the byte size of a fixed-size value type.

    :param _Reader reader: The cursor, for the error.
    :param int kind: The GGUF value type code.
    :returns: The size in bytes.
    :rtype: int
    :raises InvalidGguf: If the type code is unknown.
    """
    if kind in INTEGER_FORMATS:
        return struct.calcsize(INTEGER_FORMATS[kind])
    if kind in OTHER_SIZES:
        return OTHER_SIZES[kind]
    raise reader.fail(f"unknown value type {kind}")


def skip_array(reader: _Reader, depth: int) -> None:
    """
    Step over an array: one seek for fixed-size elements, else walk it.

    :param _Reader reader: The cursor after the array's type code.
    :param int depth: How many arrays enclose this one, itself included.
    :returns: Nothing.
    :rtype: None
    :raises InvalidGguf: If the file is cut short, the type is unknown or
        arrays nest too deep.
    """
    if depth > MAX_ARRAY_DEPTH:
        raise reader.fail("arrays are nested too deeply")
    kind = reader.unpack("<I")
    count = reader.unpack("<Q")
    if kind in (TYPE_STRING, TYPE_ARRAY):
        for _ in range(count):
            skip_value(reader, kind, depth)
    else:
        reader.skip(count * fixed_size(reader, kind))


def build_header(
    reader: _Reader, found: dict[str, Value], size: int
) -> GgufHeader:
    """
    Resolve the architecture prefix and build the header.

    :param _Reader reader: The cursor, for errors.
    :param dict[str, Value] found: The wanted keys.
    :param int size: The file size in bytes.
    :returns: The header.
    :rtype: GgufHeader
    :raises InvalidGguf: If a required key is missing or malformed, or the
        values do not make a valid header.
    """
    architecture = found.get(ARCHITECTURE_KEY)
    if not isinstance(architecture, str):
        raise reader.fail(f"missing key {ARCHITECTURE_KEY}")
    fields = _Fields(architecture, found)
    layers = required(reader, fields, "block_count")
    heads = present(reader, fields, "attention.head_count")
    head_count = largest(reader, heads)
    if head_count < 1:
        raise reader.fail("attention.head_count must be at least 1")
    try:
        return GgufHeader(
            architecture=architecture,
            block_count=layers,
            head_count=head_count,
            kv_heads_per_layer=per_layer(reader, fields, heads, layers),
            key_length=dimension(reader, fields, "key_length", head_count),
            value_length=dimension(reader, fields, "value_length", head_count),
            context_length=required(reader, fields, "context_length"),
            file_size_bytes=size,
        )
    except ValueError as error:
        raise reader.fail(f"invalid header: {error}") from error


def present(reader: _Reader, fields: _Fields, suffix: str) -> Value:
    """
    Require a key to exist.

    :param _Reader reader: The cursor, for errors.
    :param _Fields fields: The wanted keys.
    :param str suffix: The key without the architecture prefix.
    :returns: The value.
    :rtype: Value
    :raises InvalidGguf: If the key is missing.
    """
    value = fields.get(suffix)
    if value is None:
        raise reader.fail(f"missing key {fields.architecture}.{suffix}")
    return value


def required(reader: _Reader, fields: _Fields, suffix: str) -> int:
    """
    Require a key holding a plain integer.

    :param _Reader reader: The cursor, for errors.
    :param _Fields fields: The wanted keys.
    :param str suffix: The key without the architecture prefix.
    :returns: The integer.
    :rtype: int
    :raises InvalidGguf: If the key is missing or not an integer.
    """
    value = present(reader, fields, suffix)
    if not isinstance(value, int):
        raise reader.fail(f"key {fields.architecture}.{suffix} is not an int")
    return value


def largest(reader: _Reader, value: Value) -> int:
    """
    Collapse a scalar or per-layer value to one number.

    :param _Reader reader: The cursor, for errors.
    :param Value value: An integer or a list of integers.
    :returns: The integer, or the largest of the list.
    :rtype: int
    :raises InvalidGguf: If the value is not numeric or the list is empty.
    """
    if isinstance(value, list) and value:
        return max(value)
    if isinstance(value, int):
        return value
    raise reader.fail("attention.head_count is not a number")


def per_layer(
    reader: _Reader, fields: _Fields, heads: Value, layers: int
) -> tuple[int, ...]:
    """
    Give the KV heads of every layer, defaulting to `head_count`.

    :param _Reader reader: The cursor, for errors.
    :param _Fields fields: The wanted keys.
    :param Value heads: `head_count`, the default when no KV key exists.
    :param int layers: The layer count.
    :returns: One entry per layer.
    :rtype: tuple[int, ...]
    :raises InvalidGguf: If a value is not numeric or an array does not
        have one entry per layer.
    """
    value = fields.get("attention.head_count_kv")
    if value is None:
        value = heads
    if isinstance(value, list):
        if len(value) != layers:
            raise reader.fail("per-layer head array does not match layers")
        return tuple(value)
    if not isinstance(value, int):
        raise reader.fail("attention.head_count_kv is not a number")
    return (value,) * layers


def dimension(
    reader: _Reader, fields: _Fields, suffix: str, head_count: int
) -> int:
    """
    Give a head dimension, from the file or embedding / heads.

    :param _Reader reader: The cursor, for errors.
    :param _Fields fields: The wanted keys.
    :param str suffix: `key_length` or `value_length`.
    :param int head_count: The attention heads.
    :returns: The dimension.
    :rtype: int
    :raises InvalidGguf: If neither the key nor the embedding is present.
    """
    if fields.get(f"attention.{suffix}") is not None:
        return required(reader, fields, f"attention.{suffix}")
    return required(reader, fields, "embedding_length") // head_count
