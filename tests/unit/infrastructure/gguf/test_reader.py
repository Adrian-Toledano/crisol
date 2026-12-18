"""Tests for the GGUF header reader.

Files are tiny synthetic headers written by `writer.py`. The reader must
return the attention geometry and never touch tensor data.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.domain.errors import InvalidGguf, ModelStoreError
from crisol.domain.gguf import GgufHeader
from crisol.infrastructure.gguf.reader import read_gguf_header
from tests.unit.infrastructure.gguf.writer import (
    TYPE_ARRAY,
    TYPE_BOOL,
    TYPE_F32,
    TYPE_STRING,
    TYPE_U8,
    TYPE_U32,
    Entry,
    write_gguf,
)

ARCH: Entry = ("general.architecture", TYPE_STRING, "qwen3")
LAYERS: Entry = ("qwen3.block_count", TYPE_U32, 4)
CONTEXT: Entry = ("qwen3.context_length", TYPE_U32, 4096)
EMBEDDING: Entry = ("qwen3.embedding_length", TYPE_U32, 512)
HEADS: Entry = ("qwen3.attention.head_count", TYPE_U32, 8)
KV_HEADS: Entry = ("qwen3.attention.head_count_kv", TYPE_U32, 2)
KEY_LENGTH: Entry = ("qwen3.attention.key_length", TYPE_U32, 128)
VALUE_LENGTH: Entry = ("qwen3.attention.value_length", TYPE_U32, 96)
BASE = [ARCH, LAYERS, CONTEXT, EMBEDDING, HEADS, KV_HEADS]
FULL = [*BASE, KEY_LENGTH, VALUE_LENGTH]


def test_reads_the_attention_geometry(tmp_path: Path) -> None:
    """
    All fields come from the header, the size from the file.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when every field equals what was written.
    :rtype: None
    """
    path = write_gguf(tmp_path / "m.gguf", FULL)
    assert read_gguf_header(path) == GgufHeader(
        architecture="qwen3",
        block_count=4,
        head_count=8,
        kv_heads_per_layer=(2, 2, 2, 2),
        key_length=128,
        value_length=96,
        context_length=4096,
        file_size_bytes=path.stat().st_size,
    )


def test_reads_version_2(tmp_path: Path) -> None:
    """
    Version 2 files parse like version 3.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the layer count is read.
    :rtype: None
    """
    path = write_gguf(tmp_path / "m.gguf", FULL, version=2)
    assert read_gguf_header(path).block_count == 4


def test_head_dimension_falls_back_to_embedding_over_heads(
    tmp_path: Path,
) -> None:
    """
    Without key_length and value_length, both are embedding / heads.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when both dimensions are 512 / 8 = 64.
    :rtype: None
    """
    header = read_gguf_header(write_gguf(tmp_path / "m.gguf", BASE))
    assert (header.key_length, header.value_length) == (64, 64)


def test_kv_heads_default_to_head_count(tmp_path: Path) -> None:
    """
    Without head_count_kv the model uses plain multi-head attention.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when each layer has 8 KV heads.
    :rtype: None
    """
    entries = [e for e in FULL if e is not KV_HEADS]
    header = read_gguf_header(write_gguf(tmp_path / "m.gguf", entries))
    assert header.kv_heads_per_layer == (8, 8, 8, 8)


def test_per_layer_kv_heads_array_is_kept(tmp_path: Path) -> None:
    """
    An array head_count_kv gives one value per layer, zeros included.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the array comes back as a tuple.
    :rtype: None
    """
    array: Entry = (KV_HEADS[0], TYPE_ARRAY, (TYPE_U32, [0, 2, 0, 4]))
    entries = [array if e is KV_HEADS else e for e in FULL]
    header = read_gguf_header(write_gguf(tmp_path / "m.gguf", entries))
    assert header.kv_heads_per_layer == (0, 2, 0, 4)


def test_per_layer_array_of_wrong_length_is_rejected(tmp_path: Path) -> None:
    """
    A per-layer array must have one entry per layer.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf names the path.
    :rtype: None
    """
    array: Entry = (KV_HEADS[0], TYPE_ARRAY, (TYPE_U32, [1, 2]))
    entries = [array if e is KV_HEADS else e for e in FULL]
    path = write_gguf(tmp_path / "m.gguf", entries)
    with pytest.raises(InvalidGguf, match=r"m.gguf"):
        read_gguf_header(path)


def test_skips_other_values_of_every_type(tmp_path: Path) -> None:
    """
    Unwanted keys of any type, arrays included, are stepped over.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when keys after the junk are still read.
    :rtype: None
    """
    junk: list[Entry] = [
        ("a.u8", TYPE_U8, 1),
        ("a.f32", TYPE_F32, 1.5),
        ("a.bool", TYPE_BOOL, True),
        ("a.str", TYPE_STRING, "hello"),
        ("a.nums", TYPE_ARRAY, (TYPE_U32, list(range(1000)))),
        ("a.words", TYPE_ARRAY, (TYPE_STRING, ["x", "yy", ""] * 50)),
        ("a.nested", TYPE_ARRAY, (TYPE_ARRAY, [(TYPE_U8, [1, 2])])),
    ]
    path = write_gguf(tmp_path / "m.gguf", [ARCH, *junk, *FULL[1:]])
    assert read_gguf_header(path).block_count == 4


def test_never_reads_past_the_metadata(tmp_path: Path) -> None:
    """
    Bytes after the metadata (tensor info and data) are not parsed.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when garbage after the header is ignored.
    :rtype: None
    """
    path = write_gguf(tmp_path / "m.gguf", FULL)
    path.write_bytes(path.read_bytes() + b"\xff" * 4096)
    assert read_gguf_header(path).file_size_bytes == path.stat().st_size


@pytest.mark.parametrize(
    ("magic", "version"), [(b"GGUX", 3), (b"GGUF", 1), (b"GGUF", 4)]
)
def test_bad_magic_or_version_is_rejected(
    tmp_path: Path, magic: bytes, version: int
) -> None:
    """
    A wrong magic or an unsupported version names the file.

    :param Path tmp_path: Pytest temp dir.
    :param bytes magic: The magic bytes to write.
    :param int version: The version to write.
    :returns: Nothing. Passes when InvalidGguf names the path.
    :rtype: None
    """
    path = write_gguf(tmp_path / "bad.gguf", FULL, version, magic)
    with pytest.raises(InvalidGguf, match=r"bad.gguf"):
        read_gguf_header(path)


@pytest.mark.parametrize("keep", [0, 3, 10, 40, 100])
def test_truncated_file_is_rejected(tmp_path: Path, keep: int) -> None:
    """
    A file cut anywhere in the metadata fails clearly.

    :param Path tmp_path: Pytest temp dir.
    :param int keep: How many bytes to keep.
    :returns: Nothing. Passes when InvalidGguf names the path.
    :rtype: None
    """
    path = write_gguf(tmp_path / "cut.gguf", FULL)
    path.write_bytes(path.read_bytes()[:keep])
    with pytest.raises(InvalidGguf, match=r"cut.gguf"):
        read_gguf_header(path)


def test_truncation_inside_a_skipped_array_is_rejected(
    tmp_path: Path,
) -> None:
    """
    Seeking over a skipped array must not hide a short file.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf is raised.
    :rtype: None
    """
    big: Entry = ("t.ids", TYPE_ARRAY, (TYPE_U32, list(range(100))))
    path = write_gguf(tmp_path / "cut.gguf", [ARCH, big, *FULL[1:]])
    path.write_bytes(path.read_bytes()[:200])
    with pytest.raises(InvalidGguf, match=r"cut.gguf"):
        read_gguf_header(path)


def test_missing_required_key_is_rejected(tmp_path: Path) -> None:
    """
    A file without the layer count names the missing key.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the message names the key.
    :rtype: None
    """
    entries = [e for e in FULL if e is not LAYERS]
    path = write_gguf(tmp_path / "m.gguf", entries)
    with pytest.raises(InvalidGguf, match=r"qwen3.block_count"):
        read_gguf_header(path)


def test_missing_file_is_a_store_error(tmp_path: Path) -> None:
    """
    An unreadable path raises the same family of error.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when a ModelStoreError names the path.
    :rtype: None
    """
    with pytest.raises(ModelStoreError, match=r"nope.gguf"):
        read_gguf_header(tmp_path / "nope.gguf")
