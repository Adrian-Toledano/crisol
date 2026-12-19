"""Tests for the GGUF header reader.

Files are tiny synthetic headers written by `writer.py`. The reader must
return the attention geometry and never touch tensor data.

The file is ordered constants, functions, then tests.
"""

import struct
from pathlib import Path

import pytest

from crisol.domain.errors import InvalidGguf, ModelStoreError, TruncatedGguf
from crisol.domain.gguf import GgufHeader
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head,
    read_gguf_header,
)
from tests.unit.infrastructure.gguf.writer import (
    TYPE_ARRAY,
    TYPE_BOOL,
    TYPE_F32,
    TYPE_F64,
    TYPE_I8,
    TYPE_I16,
    TYPE_I32,
    TYPE_I64,
    TYPE_STRING,
    TYPE_U8,
    TYPE_U16,
    TYPE_U32,
    TYPE_U64,
    Entry,
    raw_string,
    write_gguf,
    write_raw_gguf,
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
HUGE = 2**64 - 1
TENSOR_BYTES = 1000
MAX_NESTING = 5000


def head_of(tmp_path: Path, entries: list[Entry]) -> tuple[bytes, int]:
    """
    Build the metadata bytes of a file and the size of the whole file.

    The whole file is the metadata plus bytes standing for the tensors.

    :param Path tmp_path: Pytest temp dir.
    :param list[Entry] entries: The metadata entries.
    :returns: The metadata bytes and the full file size.
    :rtype: tuple[bytes, int]
    """
    path = write_gguf(tmp_path / "m.gguf", entries)
    head = path.read_bytes()
    return head, len(head) + TENSOR_BYTES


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


def _with(entry: Entry, base: list[Entry] = FULL) -> list[Entry]:
    """
    Replace the entry of the same key in a list of entries.

    :param Entry entry: The replacement.
    :param list[Entry] base: The entries to start from.
    :returns: The new list.
    :rtype: list[Entry]
    """
    return [entry if e[0] == entry[0] else e for e in base]


def _raw_entry(key: str, kind: int, value: bytes) -> bytes:
    """
    Encode a key-value pair from raw value bytes.

    :param str key: The key.
    :param int kind: The value type code.
    :param bytes value: The encoded value.
    :returns: The encoded pair.
    :rtype: bytes
    """
    return raw_string(key) + struct.pack("<I", kind) + value


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (TYPE_U8, 200),
        (TYPE_I8, -1),
        (TYPE_U16, 60000),
        (TYPE_I16, -1),
        (TYPE_U32, 2**31 + 5),
        (TYPE_I32, -1),
        (TYPE_U64, 2**63),
        (TYPE_I64, -1),
    ],
)
def test_every_integer_type_keeps_its_sign(
    tmp_path: Path, kind: int, value: int
) -> None:
    """
    Each integer type decodes with its own width and signedness.

    :param Path tmp_path: Pytest temp dir.
    :param int kind: The GGUF integer type code.
    :param int value: A value past the sign boundary of that type.
    :returns: Nothing. Passes when the context length equals the value.
    :rtype: None
    """
    entries = _with(("qwen3.context_length", kind, value))
    header = read_gguf_header(write_gguf(tmp_path / "m.gguf", entries))
    assert header.context_length == value


def test_an_unwanted_f64_is_stepped_over(tmp_path: Path) -> None:
    """
    A skipped f64 advances eight bytes.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the key after it is read.
    :rtype: None
    """
    junk: Entry = ("a.f64", TYPE_F64, 1.5)
    path = write_gguf(tmp_path / "m.gguf", [ARCH, junk, *FULL[1:]])
    assert read_gguf_header(path).block_count == 4


def test_unwanted_floats_and_string_arrays_are_not_parsed(
    tmp_path: Path,
) -> None:
    """
    Only wanted keys are decoded; others are skipped by type.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when an f32 and a string array between wanted
        keys do not raise.
    :rtype: None
    """
    f32: Entry = ("a.f32", TYPE_F32, 0.5)
    words: Entry = ("a.words", TYPE_ARRAY, (TYPE_STRING, ["q", "rr"]))
    entries = [ARCH, f32, LAYERS, words, *FULL[2:]]
    path = write_gguf(tmp_path / "m.gguf", entries)
    assert read_gguf_header(path).head_count == 8


def test_a_value_ending_exactly_at_the_end_is_allowed(
    tmp_path: Path,
) -> None:
    """
    Skipping to the last byte of the file is not a truncation.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when a trailing skipped value parses.
    :rtype: None
    """
    last: Entry = ("a.last", TYPE_U32, 7)
    path = write_gguf(tmp_path / "m.gguf", [*FULL, last])
    assert read_gguf_header(path).block_count == 4


def test_a_skip_one_byte_past_the_end_is_rejected(tmp_path: Path) -> None:
    """
    A skipped value that needs one more byte than exists is truncated.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says the file is truncated.
    :rtype: None
    """
    last: Entry = ("a.last", TYPE_U32, 7)
    path = write_gguf(tmp_path / "m.gguf", [*FULL, last])
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(InvalidGguf, match=r"truncated"):
        read_gguf_header(path)


@pytest.mark.parametrize("length", [HUGE, 2**40])
def test_a_skipped_string_longer_than_the_file_is_rejected(
    tmp_path: Path, length: int
) -> None:
    """
    A huge skipped string length fails before any seek or big read.

    :param Path tmp_path: Pytest temp dir.
    :param int length: The declared string length.
    :returns: Nothing. Passes when InvalidGguf says truncated.
    :rtype: None
    """
    body = _raw_entry("a.s", TYPE_STRING, struct.pack("<Q", length))
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    with pytest.raises(InvalidGguf, match=r"truncated"):
        read_gguf_header(path)


def test_a_huge_key_length_is_rejected(tmp_path: Path) -> None:
    """
    A key whose length exceeds the file is truncated, with no big read.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says truncated.
    :rtype: None
    """
    body = struct.pack("<Q", 2**40) + b"abc"
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    with pytest.raises(InvalidGguf, match=r"truncated"):
        read_gguf_header(path)


def test_a_huge_skipped_array_is_rejected(tmp_path: Path) -> None:
    """
    A skipped fixed-size array longer than the file is truncated.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says truncated.
    :rtype: None
    """
    value = struct.pack("<IQ", TYPE_U32, HUGE)
    body = _raw_entry("a.arr", TYPE_ARRAY, value)
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    with pytest.raises(InvalidGguf, match=r"truncated"):
        read_gguf_header(path)


def test_a_huge_wanted_array_is_rejected(tmp_path: Path) -> None:
    """
    A wanted array with more elements than the file has bytes is truncated.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says truncated.
    :rtype: None
    """
    value = struct.pack("<IQ", TYPE_U32, 2**40)
    body = _raw_entry(HEADS[0], TYPE_ARRAY, value)
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    with pytest.raises(InvalidGguf, match=r"truncated"):
        read_gguf_header(path)


def test_deeply_nested_arrays_are_rejected(tmp_path: Path) -> None:
    """
    A crafted nested array raises InvalidGguf, not RecursionError.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf mentions nesting.
    :rtype: None
    """
    level = struct.pack("<IQ", TYPE_ARRAY, 1)
    body = _raw_entry("a.deep", TYPE_ARRAY, level * MAX_NESTING)
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    with pytest.raises(InvalidGguf, match=r"nest"):
        read_gguf_header(path)


def test_invalid_utf8_in_a_key_still_parses(tmp_path: Path) -> None:
    """
    Undecodable key bytes are replaced, not fatal.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when keys after the bad one are read.
    :rtype: None
    """
    junk: Entry = ("a.\udcff", TYPE_U32, 1)
    path = write_gguf(tmp_path / "m.gguf", [ARCH, junk, *FULL[1:]])
    assert read_gguf_header(path).block_count == 4


def test_an_unknown_type_for_an_unwanted_value_is_rejected(
    tmp_path: Path,
) -> None:
    """
    An unknown value type code cannot be stepped over.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf names the type.
    :rtype: None
    """
    body = _raw_entry("a.odd", 99, b"\x00" * 8)
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    with pytest.raises(InvalidGguf, match=r"unknown value type 99"):
        read_gguf_header(path)


def test_a_missing_architecture_names_the_key(tmp_path: Path) -> None:
    """
    Without general.architecture the message names that key.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the key is in the message.
    :rtype: None
    """
    path = write_gguf(tmp_path / "m.gguf", FULL[1:])
    with pytest.raises(InvalidGguf, match=r"general\.architecture"):
        read_gguf_header(path)


@pytest.mark.parametrize(
    "bad",
    [
        ("qwen3.block_count", TYPE_F32, 4.0),
        ("qwen3.block_count", TYPE_STRING, "4"),
        ("qwen3.block_count", TYPE_ARRAY, (TYPE_STRING, ["a"])),
        ("qwen3.attention.head_count", TYPE_STRING, "8"),
        ("qwen3.attention.head_count_kv", TYPE_STRING, "2"),
    ],
)
def test_a_wanted_key_of_the_wrong_type_is_rejected(
    tmp_path: Path, bad: Entry
) -> None:
    """
    A wanted key must be an integer (or an integer array where allowed).

    :param Path tmp_path: Pytest temp dir.
    :param Entry bad: A wanted key written with an unusable type.
    :returns: Nothing. Passes when InvalidGguf names the path.
    :rtype: None
    """
    path = write_gguf(tmp_path / "m.gguf", _with(bad))
    with pytest.raises(InvalidGguf, match=r"m.gguf"):
        read_gguf_header(path)


def test_head_count_array_uses_the_largest(tmp_path: Path) -> None:
    """
    A per-layer head_count collapses to its maximum, wherever it sits.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when head_count is 8 and the fallback
        dimension is 512 / 8.
    :rtype: None
    """
    heads: Entry = (HEADS[0], TYPE_ARRAY, (TYPE_U32, [2, 8, 4, 1]))
    entries = _with(heads, BASE)
    header = read_gguf_header(write_gguf(tmp_path / "m.gguf", entries))
    assert (header.head_count, header.key_length) == (8, 64)


def test_an_empty_head_count_array_is_rejected(tmp_path: Path) -> None:
    """
    A head_count array with no entries is invalid.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf is raised.
    :rtype: None
    """
    heads: Entry = (HEADS[0], TYPE_ARRAY, (TYPE_U32, []))
    path = write_gguf(tmp_path / "m.gguf", _with(heads))
    with pytest.raises(InvalidGguf, match=r"head_count"):
        read_gguf_header(path)


@pytest.mark.parametrize("heads", [0, -1])
def test_a_head_count_below_one_is_rejected(
    tmp_path: Path, heads: int
) -> None:
    """
    Zero or negative heads cannot divide the embedding.

    :param Path tmp_path: Pytest temp dir.
    :param int heads: The head count written (as i32).
    :returns: Nothing. Passes when InvalidGguf (not ZeroDivisionError).
    :rtype: None
    """
    entry: Entry = (HEADS[0], TYPE_I32, heads)
    path = write_gguf(tmp_path / "m.gguf", _with(entry, BASE))
    with pytest.raises(InvalidGguf, match=r"m.gguf"):
        read_gguf_header(path)


def test_a_negative_kv_head_count_is_rejected(tmp_path: Path) -> None:
    """
    KV heads cannot be negative.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf names the path.
    :rtype: None
    """
    entry: Entry = (KV_HEADS[0], TYPE_I32, -2)
    path = write_gguf(tmp_path / "m.gguf", _with(entry))
    with pytest.raises(InvalidGguf, match=r"m.gguf"):
        read_gguf_header(path)


def test_a_header_the_domain_refuses_is_invalid_gguf(
    tmp_path: Path,
) -> None:
    """
    A zero layer count is reported as InvalidGguf naming the path.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf (not ValueError) is raised.
    :rtype: None
    """
    entry: Entry = (LAYERS[0], TYPE_U32, 0)
    path = write_gguf(tmp_path / "m.gguf", _with(entry))
    with pytest.raises(InvalidGguf, match=r"m.gguf"):
        read_gguf_header(path)


def test_a_split_gguf_is_rejected(tmp_path: Path) -> None:
    """
    A shard of a split model would underestimate the size, so it fails.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says splits are unsupported.
    :rtype: None
    """
    path = write_gguf(tmp_path / "m-00001-of-00003.gguf", FULL)
    with pytest.raises(InvalidGguf, match=r"split GGUF files are not"):
        read_gguf_header(path)


def test_a_partial_head_with_complete_metadata_is_read(
    tmp_path: Path,
) -> None:
    """
    The metadata alone is enough, the tensors need not be present.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the header equals the one of the whole
        file and carries the size of the whole file.
    :rtype: None
    """
    head, size = head_of(tmp_path, FULL)
    header = parse_gguf_head(head, size, "m.gguf")
    assert header.block_count == 4
    assert header.kv_heads_per_layer == (2, 2, 2, 2)
    assert header.file_size_bytes == size


def test_a_head_cut_inside_the_metadata_asks_for_more_bytes(
    tmp_path: Path,
) -> None:
    """
    A head that ends before the metadata does is not invalid, just short.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when TruncatedGguf is raised.
    :rtype: None
    """
    head, size = head_of(tmp_path, FULL)
    with pytest.raises(TruncatedGguf):
        parse_gguf_head(head[:-3], size, "m.gguf")


def test_a_head_cut_inside_a_skipped_array_asks_for_more_bytes(
    tmp_path: Path,
) -> None:
    """
    Stepping over a long array past the end of the head needs more bytes.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when TruncatedGguf is raised.
    :rtype: None
    """
    scores = (TYPE_F32, [0.5] * 50)
    tokens: Entry = ("tokenizer.ggml.scores", TYPE_ARRAY, scores)
    head, size = head_of(tmp_path, [ARCH, tokens, LAYERS])
    with pytest.raises(TruncatedGguf):
        parse_gguf_head(head[:100], size + 10_000, "m.gguf")


def test_a_head_that_is_the_whole_file_cut_short_is_invalid(
    tmp_path: Path,
) -> None:
    """
    When there is nothing more to fetch, a short file is plainly invalid.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf is raised and it is not the
        "need more bytes" subclass.
    :rtype: None
    """
    head, _ = head_of(tmp_path, FULL)
    cut = head[:-3]
    with pytest.raises(InvalidGguf) as raised:
        parse_gguf_head(cut, len(cut), "m.gguf")
    assert not isinstance(raised.value, TruncatedGguf)


def test_a_bad_magic_in_a_head_is_invalid_not_short(tmp_path: Path) -> None:
    """
    Malformed input is never confused with a short head.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf (not TruncatedGguf) names
        the file.
    :rtype: None
    """
    head, size = head_of(tmp_path, FULL)
    with pytest.raises(InvalidGguf, match=r"m.gguf") as raised:
        parse_gguf_head(b"NOPE" + head[4:], size, "m.gguf")
    assert not isinstance(raised.value, TruncatedGguf)


def test_a_string_longer_than_the_file_is_invalid_not_short(
    tmp_path: Path,
) -> None:
    """
    A length that no file could hold is malformed, whatever the head size.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf (not TruncatedGguf) is
        raised.
    :rtype: None
    """
    body = struct.pack("<Q", HUGE)
    path = write_raw_gguf(tmp_path / "m.gguf", body, 1)
    head = path.read_bytes()
    with pytest.raises(InvalidGguf) as raised:
        parse_gguf_head(head, len(head) + TENSOR_BYTES, "m.gguf")
    assert not isinstance(raised.value, TruncatedGguf)


def test_a_split_name_is_rejected_for_a_head(tmp_path: Path) -> None:
    """
    A shard name fails before any byte is parsed.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says splits are unsupported.
    :rtype: None
    """
    head, size = head_of(tmp_path, FULL)
    with pytest.raises(InvalidGguf, match=r"split GGUF files are not"):
        parse_gguf_head(head, size, "m-00001-of-00003.gguf")


def nested_array(depth: int) -> tuple[int, list[object]]:
    """
    Build an array value with `depth` arrays inside each other.

    :param int depth: How many arrays enclose the innermost one, itself
        included; at least 1.
    :returns: `(element type, items)` for the writer; the innermost array
        is empty.
    :rtype: tuple[int, list[object]]
    """
    if depth == 1:
        return (TYPE_U8, [])
    return (TYPE_ARRAY, [nested_array(depth - 1)])


def head_with(tmp_path: Path, body: bytes, count: int) -> tuple[bytes, int]:
    """
    Build a head from raw metadata bytes and a file size above it.

    :param Path tmp_path: Pytest temp dir.
    :param bytes body: The encoded key-value pairs.
    :param int count: The entry count to declare.
    :returns: The head and a total size that leaves room for tensors.
    :rtype: tuple[bytes, int]
    """
    head = write_raw_gguf(tmp_path / "m.gguf", body, count).read_bytes()
    return head, len(head) + TENSOR_BYTES


def test_arrays_nested_to_the_limit_parse_and_one_more_is_rejected(
    tmp_path: Path,
) -> None:
    """
    Eight nested arrays are allowed; nine are not.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when depth 8 reads and depth 9 raises
        InvalidGguf about nesting.
    :rtype: None
    """
    deep: Entry = ("a.deep", TYPE_ARRAY, nested_array(8))
    path = write_gguf(tmp_path / "ok.gguf", [*FULL, deep])
    assert read_gguf_header(path).block_count == 4
    too_deep: Entry = ("a.deep", TYPE_ARRAY, nested_array(9))
    bad = write_gguf(tmp_path / "bad.gguf", [*FULL, too_deep])
    with pytest.raises(InvalidGguf, match=r"nest"):
        read_gguf_header(bad)


@pytest.mark.parametrize("name", ["x-1-of-2.gguf.bak", "model1-of-2.gguf"])
def test_names_that_only_look_like_shards_are_read(
    tmp_path: Path, name: str
) -> None:
    """
    A shard needs `-<n>-of-<m>.gguf` at the end, with the leading dash.

    :param Path tmp_path: Pytest temp dir.
    :param str name: A file name, from the table.
    :returns: Nothing. Passes when the file reads like any other.
    :rtype: None
    """
    path = write_gguf(tmp_path / name, FULL)
    assert read_gguf_header(path).block_count == 4


def test_a_float_under_a_wanted_key_is_invalid(tmp_path: Path) -> None:
    """
    A wanted key holds an integer, a string or an array of integers.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf is raised.
    :rtype: None
    """
    entry: Entry = (LAYERS[0], TYPE_F32, 4.0)
    path = write_gguf(tmp_path / "m.gguf", _with(entry))
    with pytest.raises(InvalidGguf, match=r"unexpected value type"):
        read_gguf_header(path)


def test_an_array_under_block_count_is_invalid(tmp_path: Path) -> None:
    """
    The layer count is one integer, never a list.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf says it is not an int.
    :rtype: None
    """
    entry: Entry = (LAYERS[0], TYPE_ARRAY, (TYPE_U32, [4]))
    path = write_gguf(tmp_path / "m.gguf", _with(entry))
    with pytest.raises(InvalidGguf, match=r"not an int"):
        read_gguf_header(path)


def test_an_embedding_that_heads_do_not_divide_is_rounded_down(
    tmp_path: Path,
) -> None:
    """
    Without explicit lengths the head size is `embedding // heads`.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when 100 over 8 heads is 12.
    :rtype: None
    """
    entry: Entry = (EMBEDDING[0], TYPE_U32, 100)
    header = read_gguf_header(
        write_gguf(tmp_path / "m.gguf", _with(entry, BASE))
    )
    assert (header.key_length, header.value_length) == (12, 12)


def test_a_head_cut_inside_a_string_value_asks_for_more_bytes(
    tmp_path: Path,
) -> None:
    """
    A string that continues past the head is short, not malformed.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when TruncatedGguf is raised.
    :rtype: None
    """
    name: Entry = ("general.architecture", TYPE_STRING, "q" * 40)
    head, size = head_of(tmp_path, [name])
    with pytest.raises(TruncatedGguf):
        parse_gguf_head(head[:-10], size, "m.gguf")


def test_a_head_cut_inside_a_wanted_array_asks_for_more_bytes(
    tmp_path: Path,
) -> None:
    """
    A per-layer array that continues past the head is short.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when TruncatedGguf is raised.
    :rtype: None
    """
    array: Entry = (KV_HEADS[0], TYPE_ARRAY, (TYPE_U32, [2] * 40))
    head, size = head_of(tmp_path, [ARCH, LAYERS, array])
    with pytest.raises(TruncatedGguf):
        parse_gguf_head(head[:-20], size, "m.gguf")


def test_a_head_cut_inside_the_last_skipped_array_asks_for_more_bytes(
    tmp_path: Path,
) -> None:
    """
    The tokenizer array is often last; a head inside it is short.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when TruncatedGguf is raised.
    :rtype: None
    """
    scores: Entry = (
        "tokenizer.ggml.scores",
        TYPE_ARRAY,
        (TYPE_F32, [0.5] * 50),
    )
    head, size = head_of(tmp_path, [*BASE, scores])
    with pytest.raises(TruncatedGguf):
        parse_gguf_head(head[:-5], size, "m.gguf")


def test_a_string_longer_than_the_file_is_invalid_in_a_head(
    tmp_path: Path,
) -> None:
    """
    A wanted string longer than the whole file is malformed, not short,
    even when the head ends before the string does.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf (not TruncatedGguf) is
        raised.
    :rtype: None
    """
    body = _raw_entry(ARCH[0], TYPE_STRING, struct.pack("<Q", 5000) + b"q")
    head, size = head_with(tmp_path, body, 1)
    with pytest.raises(InvalidGguf) as raised:
        parse_gguf_head(head, size, "m.gguf")
    assert not isinstance(raised.value, TruncatedGguf)


def test_a_wanted_array_longer_than_the_file_is_invalid_in_a_head(
    tmp_path: Path,
) -> None:
    """
    An integer array with more elements than the file has bytes is
    malformed, not short.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf (not TruncatedGguf) is
        raised.
    :rtype: None
    """
    value = struct.pack("<IQ", TYPE_U32, 5000)
    body = _raw_entry(HEADS[0], TYPE_ARRAY, value)
    head, size = head_with(tmp_path, body, 1)
    with pytest.raises(InvalidGguf) as raised:
        parse_gguf_head(head, size, "m.gguf")
    assert not isinstance(raised.value, TruncatedGguf)


def test_a_skipped_value_longer_than_the_file_is_invalid_in_a_head(
    tmp_path: Path,
) -> None:
    """
    A skipped string that the whole file could not hold is malformed; one
    that the file could hold but the head does not is short.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the first is InvalidGguf (not
        TruncatedGguf) and the second TruncatedGguf.
    :rtype: None
    """
    huge = _raw_entry("a.s", TYPE_STRING, struct.pack("<Q", 5000) + b"q")
    head, size = head_with(tmp_path, huge, 1)
    with pytest.raises(InvalidGguf) as raised:
        parse_gguf_head(head, size, "m.gguf")
    assert not isinstance(raised.value, TruncatedGguf)
    fits = _raw_entry("a.s", TYPE_STRING, struct.pack("<Q", 500) + b"q")
    head, size = head_with(tmp_path, fits, 1)
    with pytest.raises(TruncatedGguf):
        parse_gguf_head(head, size, "m.gguf")
