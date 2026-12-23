"""Tests for the use case behind `crisol model pull` (plan Phase 4, 66).

A `FakeModelStore` serves real GGUF headers written by the test writer, so
the head reading, the doubling window and the fit check run together
without a network.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.application.fit_check import (
    CacheType,
    EstimateKind,
    compute_kv_bytes,
)
from crisol.application.model_list import format_size
from crisol.application.model_pull import (
    DEFAULT_WINDOW,
    HeadWindow,
    PullError,
    PullPlan,
    format_progress,
    parse_size,
    percent_of,
    plan_pull,
    provider_spec,
    read_licence,
    read_remote_header,
    refusal,
    render_licence_notice,
    render_licences,
    render_plan,
    unpinned_warning,
)
from crisol.domain.errors import (
    ChecksumMismatch,
    InvalidGguf,
    ModelStoreError,
    SourceUnavailable,
    TruncatedGguf,
)
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_files import (
    HUGGING_FACE,
    MODELSCOPE,
    Mirror,
    ModelSource,
    Progress,
    RemoteFile,
)
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings
from crisol.domain.sizes import GIB, MIB
from crisol.infrastructure.fakes.model_store import FakeModelStore
from crisol.infrastructure.gguf.reader import parse_gguf_head
from tests.unit.infrastructure.gguf.writer import (
    TYPE_ARRAY,
    TYPE_F32,
    TYPE_STRING,
    TYPE_U32,
    Entry,
    write_gguf,
)

SOURCE = ModelSource("org/repo", "a.gguf")
ARCH: Entry = ("general.architecture", TYPE_STRING, "qwen3")
LAYERS: Entry = ("qwen3.block_count", TYPE_U32, 4)
CONTEXT: Entry = ("qwen3.context_length", TYPE_U32, 4096)
EMBEDDING: Entry = ("qwen3.embedding_length", TYPE_U32, 512)
HEADS: Entry = ("qwen3.attention.head_count", TYPE_U32, 8)
KV_HEADS: Entry = ("qwen3.attention.head_count_kv", TYPE_U32, 2)
SCORES: Entry = (
    "tokenizer.ggml.scores",
    TYPE_ARRAY,
    (TYPE_F32, [0.5] * 300),
)
SMALL = [ARCH, LAYERS, CONTEXT, EMBEDDING, HEADS, KV_HEADS]
PADDED = [ARCH, SCORES, LAYERS, CONTEXT, EMBEDDING, HEADS, KV_HEADS]
TENSOR_BYTES = 2000
SPEC_CONTEXT = 16384
ELEMENTS = 4 * 2 * (64 + 64)
Q8_FLAGS = "--cache-type-k q8_0 --cache-type-v q8_0"
BIG_VRAM = 64 * GIB


class SpyStore(FakeModelStore):
    """
    A fake store that remembers each head length it was asked for.

    :ivar list[int] head_lengths: The `length` of every `read_head` call.
    """

    def __init__(self) -> None:
        """
        Build an empty spy.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__()
        self.head_lengths: list[int] = []

    def read_head(self, source: ModelSource, length: int) -> bytes:
        """
        Record the length, then answer like the fake.

        :param ModelSource source: The source.
        :param int length: Bytes wanted.
        :returns: The first bytes.
        :rtype: bytes
        """
        self.head_lengths.append(length)
        return super().read_head(source, length)


def gguf_bytes(tmp_path: Path, entries: list[Entry]) -> bytes:
    """
    Build a GGUF file: the metadata, then bytes standing for the tensors.

    :param Path tmp_path: Pytest temp dir.
    :param list[Entry] entries: The metadata entries.
    :returns: The whole file.
    :rtype: bytes
    """
    path = write_gguf(tmp_path / "m.gguf", entries)
    return path.read_bytes() + b"\0" * TENSOR_BYTES


def seeded_store(tmp_path: Path, entries: list[Entry]) -> SpyStore:
    """
    Build a spy store serving one GGUF file at `SOURCE`.

    :param Path tmp_path: Pytest temp dir.
    :param list[Entry] entries: The metadata entries.
    :returns: The store.
    :rtype: SpyStore
    """
    store = SpyStore()
    store.seed_remote(SOURCE, gguf_bytes(tmp_path, entries))
    return store


def make_spec(
    flags: tuple[str, ...] = (),
    context_length: int | None = SPEC_CONTEXT,
    source: ModelSource | None = SOURCE,
) -> ModelSpec:
    """
    Build a model spec with a source.

    :param tuple[str, ...] flags: Extra llama-server flags.
    :param int | None context_length: The context, or None.
    :param ModelSource | None source: Where to pull from.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        alias="m",
        runtime_id="m",
        roles=frozenset({ModelRole.CHAT}),
        context_length=context_length,
        file="a.gguf",
        source=source,
        flags=flags,
    )


def plan_for(
    store: FakeModelStore,
    spec: ModelSpec,
    available: int = BIG_VRAM,
    shared: SharedSettings | None = None,
) -> PullPlan:
    """
    Plan a pull with the real GGUF parser.

    :param FakeModelStore store: The store.
    :param ModelSpec spec: The model.
    :param int available: The VRAM offered, in bytes.
    :param SharedSettings | None shared: The shared block.
    :returns: The plan.
    :rtype: PullPlan
    """
    shared = shared or SharedSettings()
    return plan_pull(store, parse_gguf_head, spec, shared, available)


def test_the_first_window_is_enough_for_a_small_header(
    tmp_path: Path,
) -> None:
    """
    A header inside the first window costs one request.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when one head of the start size was asked
        for and the layers were read.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    remote = store.inspect(SOURCE)
    header = read_remote_header(store, remote, parse_gguf_head, DEFAULT_WINDOW)
    assert store.head_lengths == [DEFAULT_WINDOW.start_bytes]
    assert header.block_count == 4
    assert header.file_size_bytes == remote.size_bytes


def test_the_window_doubles_until_the_metadata_is_complete(
    tmp_path: Path,
) -> None:
    """
    A header longer than the first window is fetched again, twice as long.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when each request asks for twice the one
        before, it stops at the first one that covers the metadata, and the
        header is read.
    :rtype: None
    """
    store = seeded_store(tmp_path, PADDED)
    metadata = len(gguf_bytes(tmp_path, PADDED)) - TENSOR_BYTES
    window = HeadWindow(start_bytes=256, limit_bytes=8192)
    header = read_remote_header(
        store, store.inspect(SOURCE), parse_gguf_head, window
    )
    lengths = store.head_lengths
    assert len(lengths) >= 3
    assert lengths == [256 * 2**i for i in range(len(lengths))]
    assert lengths[-1] >= metadata > lengths[-2]
    assert header.block_count == 4


def test_a_header_beyond_the_limit_fails_and_suggests_force(
    tmp_path: Path,
) -> None:
    """
    The window never grows past the limit; the error names --force.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf mentions --force, and the
        last request was exactly the limit.
    :rtype: None
    """
    store = seeded_store(tmp_path, PADDED)
    window = HeadWindow(start_bytes=64, limit_bytes=256)
    with pytest.raises(InvalidGguf, match="--force"):
        read_remote_header(
            store, store.inspect(SOURCE), parse_gguf_head, window
        )
    assert store.head_lengths == [64, 128, 256]


def test_the_last_request_is_cut_to_the_limit(tmp_path: Path) -> None:
    """
    Doubling never asks for more than the limit, even off a power of two.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the requests are 64, 128 and then 200.
    :rtype: None
    """
    store = seeded_store(tmp_path, PADDED)
    window = HeadWindow(start_bytes=64, limit_bytes=200)
    with pytest.raises(InvalidGguf):
        read_remote_header(
            store, store.inspect(SOURCE), parse_gguf_head, window
        )
    assert store.head_lengths == [64, 128, 200]


def test_a_malformed_header_is_not_retried(tmp_path: Path) -> None:
    """
    Bad magic is invalid at once; more bytes would not help.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when InvalidGguf is raised after one request.
    :rtype: None
    """
    store = SpyStore()
    store.seed_remote(SOURCE, b"NOPE" + gguf_bytes(tmp_path, SMALL)[4:])
    with pytest.raises(InvalidGguf):
        read_remote_header(
            store, store.inspect(SOURCE), parse_gguf_head, DEFAULT_WINDOW
        )
    assert len(store.head_lengths) == 1


def test_the_window_rejects_a_start_above_the_limit() -> None:
    """
    A window that starts past its limit is a programming error.

    :returns: Nothing. Passes when ValueError is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="start_bytes"):
        HeadWindow(start_bytes=512, limit_bytes=256)


class CountingStore(FakeModelStore):
    """
    A store that serves empty heads and fails the test when asked too often.

    :ivar list[int] lengths: The `length` of every `read_head` call.
    """

    MAX_CALLS = 10

    def __init__(self) -> None:
        """
        Build the store.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__()
        self.lengths: list[int] = []

    def read_head(self, _source: ModelSource, length: int) -> bytes:
        """
        Record the length; stop a loop that does not end.

        :param ModelSource _source: The source, ignored.
        :param int length: Bytes wanted.
        :returns: Empty bytes.
        :rtype: bytes
        """
        self.lengths.append(length)
        if len(self.lengths) > self.MAX_CALLS:
            pytest.fail("the head was asked for too many times")
        return b""


def always_truncated(_head: bytes, _size: int, name: str) -> GgufHeader:
    """
    Stand for a parser that never finds the end of the metadata.

    :param bytes _head: Ignored.
    :param int _size: Ignored.
    :param str name: The file name.
    :returns: Nothing.
    :rtype: GgufHeader
    :raises TruncatedGguf: Always.
    """
    raise TruncatedGguf(name)


def sizes_asked(start: int, limit: int) -> list[int]:
    """
    Read a header that never completes and list the head sizes asked for.

    :param int start: The window's first request.
    :param int limit: The window's limit.
    :returns: The `length` of each request, in order.
    :rtype: list[int]
    """
    store = CountingStore()
    remote = RemoteFile(SOURCE, 1000, "ab" * 32)
    with pytest.raises(InvalidGguf, match="--force"):
        read_remote_header(
            store, remote, always_truncated, HeadWindow(start, limit)
        )
    return store.lengths


def test_a_header_that_never_completes_is_asked_for_by_doubling() -> None:
    """
    The sizes asked for double from the start and end at the limit.

    :returns: Nothing. Passes when they are start, 2x, 4x and the limit,
        and the error names --force.
    :rtype: None
    """
    assert sizes_asked(100, 800) == [100, 200, 400, 800]
    assert sizes_asked(100, 700) == [100, 200, 400, 700]


def test_a_window_with_start_equal_to_the_limit_asks_once() -> None:
    """
    There is nothing to double when the first request is the limit.

    :returns: Nothing. Passes when one request was made.
    :rtype: None
    """
    assert sizes_asked(300, 300) == [300]


def test_the_window_rejects_a_start_below_one() -> None:
    """
    A request of no bytes is a programming error.

    :returns: Nothing. Passes when ValueError is raised for 0 and -1.
    :rtype: None
    """
    for start in (0, -1):
        with pytest.raises(ValueError, match="start_bytes"):
            HeadWindow(start_bytes=start, limit_bytes=10)


def test_the_context_of_the_file_is_used_when_the_spec_has_none(
    tmp_path: Path,
) -> None:
    """
    Without a `context_length` in the spec the trained context is checked.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the plan's context is the file's 8192.
    :rtype: None
    """
    wide: Entry = ("qwen3.context_length", TYPE_U32, 8192)
    store = seeded_store(
        tmp_path, [ARCH, LAYERS, wide, EMBEDDING, HEADS, KV_HEADS]
    )
    plan = plan_for(store, make_spec(context_length=None))
    assert plan.context_length == 8192
    assert plan.fit.kv_bytes == compute_kv_bytes(ELEMENTS, 8192, CacheType.F16)


def test_parse_size_rounds_down() -> None:
    """
    A fraction of a byte is dropped, never rounded up.

    :returns: Nothing. Passes when 1.1GiB is the floor of 1.1 * 2**30.
    :rtype: None
    """
    assert parse_size("1.1GiB") == 1181116006


def test_the_percent_is_rounded_down() -> None:
    """
    99.6 percent is shown as 99 until the file is complete.

    :returns: Nothing. Passes when 996 of 1000 bytes is 99 percent.
    :rtype: None
    """
    assert percent_of(Progress("a.gguf", 996, 1000)) == 99


def test_the_default_window_is_4_mib_up_to_64_mib() -> None:
    """
    The plan's numbers: ask for 4 MiB, double, stop at 64 MiB.

    :returns: Nothing. Passes when the default window has those sizes.
    :rtype: None
    """
    assert HeadWindow(4 * MIB, 64 * MIB) == DEFAULT_WINDOW


def test_plan_pull_checks_the_file_size_against_the_vram(
    tmp_path: Path,
) -> None:
    """
    The weights are the size of the file; the result is the fit check's.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when weights equal the remote size, and a
        card of 1 MiB does not fit while a big one does.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    big = plan_for(store, make_spec())
    small = plan_for(store, make_spec(), available=MIB)
    assert big.fit.weights_bytes == big.remote.size_bytes
    assert big.fit.fits
    assert not small.fit.fits


def test_plan_pull_uses_the_cache_type_of_the_base_and_the_flags(
    tmp_path: Path,
) -> None:
    """
    The KV cache type comes from the shared base text plus the flags.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when a type in the base and one in the extra
        flags both give the q8_0 KV size, and no flag gives the f16 size.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    from_base = plan_for(
        store, make_spec(), shared=SharedSettings(base=f"srv {Q8_FLAGS}")
    )
    from_flags = plan_for(store, make_spec(flags=tuple(Q8_FLAGS.split())))
    default = plan_for(store, make_spec())
    q8 = compute_kv_bytes(ELEMENTS, SPEC_CONTEXT, CacheType.Q8_0)
    f16 = compute_kv_bytes(ELEMENTS, SPEC_CONTEXT, CacheType.F16)
    assert from_base.fit.kv_bytes == q8
    assert from_flags.fit.kv_bytes == q8
    assert default.fit.kv_bytes == f16


def test_plan_pull_on_cpu_assumes_an_f16_cache(tmp_path: Path) -> None:
    """
    On the CPU the quantized-cache flags are stripped at runtime, so the
    plan estimates and prints an f16 cache whatever the CUDA text says.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the KV size is the f16 one and the
        plan text names f16, not q8_0.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    spec = make_spec(flags=tuple(Q8_FLAGS.split()), context_length=262144)
    plan = plan_pull(
        store, parse_gguf_head, spec, SharedSettings(), BIG_VRAM, on_cpu=True
    )
    f16 = compute_kv_bytes(ELEMENTS, 262144, CacheType.F16)
    assert plan.fit.kv_bytes == f16
    assert plan.cache_type == "f16"
    assert "f16 KV cache" in render_plan(plan)


def test_plan_pull_carries_the_header_it_read(tmp_path: Path) -> None:
    """
    The plan holds the geometry parsed from the remote file.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the plan header is the file's header
        (a GgufHeader with the file's trained context).
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    plan = plan_for(store, make_spec())
    assert isinstance(plan.header, GgufHeader)
    assert plan.header.context_length == 4096


def test_plan_pull_uses_the_context_of_the_spec_else_the_files(
    tmp_path: Path,
) -> None:
    """
    Without a context in the spec the trained context of the file is used.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the KV size follows 16384 for the spec
        and 4096 (from the header) when the spec has none.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    own = plan_for(store, make_spec(context_length=SPEC_CONTEXT))
    fallback = plan_for(store, make_spec(context_length=None))
    f16_own = compute_kv_bytes(ELEMENTS, SPEC_CONTEXT, CacheType.F16)
    f16_file = compute_kv_bytes(ELEMENTS, 4096, CacheType.F16)
    assert own.fit.kv_bytes == f16_own
    assert fallback.fit.kv_bytes == f16_file


def test_a_cpu_moe_model_is_not_estimated(tmp_path: Path) -> None:
    """
    `--n-cpu-moe` gives NOT_ESTIMATED, which blocks nothing.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the kind is NOT_ESTIMATED and the pull
        is not refused even on a 1 MiB card.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    spec = make_spec(flags=("--n-cpu-moe", "28"))
    plan = plan_for(store, spec, available=MIB)
    assert plan.fit.estimate_kind is EstimateKind.NOT_ESTIMATED
    assert refusal(plan, force=False) is None


def test_plan_pull_without_a_source_is_an_error(tmp_path: Path) -> None:
    """
    A model with no `source` cannot be pulled; the message says so.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when PullError names the model.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    with pytest.raises(PullError, match="no source"):
        plan_for(store, make_spec(source=None))


def test_plan_pull_refuses_a_pin_the_server_does_not_declare(
    tmp_path: Path,
) -> None:
    """
    The plan stops before the question when the pin differs from the server.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when ChecksumMismatch is raised and no head
        bytes were read.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    pin = ModelSource(SOURCE.repo, SOURCE.file, sha256="0" * 64)
    with pytest.raises(ChecksumMismatch):
        plan_for(store, make_spec(source=pin))
    assert store.head_lengths == []


def test_plan_pull_refuses_a_source_file_that_is_not_the_model_file(
    tmp_path: Path,
) -> None:
    """
    The file is saved under the source name, but llama-swap loads `file`.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when PullError names both files and
        `model set`, and the store was not asked for anything.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    spec = replace(make_spec(), file="other.gguf")
    with pytest.raises(PullError, match=r"other\.gguf") as caught:
        plan_for(store, spec)
    assert "a.gguf" in str(caught.value)
    assert "model set" in str(caught.value)
    assert store.head_lengths == []


def test_plan_pull_with_an_unreachable_source_raises_unavailable() -> None:
    """
    A source that cannot be reached is the store's own error.

    :returns: Nothing. Passes when SourceUnavailable is raised.
    :rtype: None
    """
    with pytest.raises(SourceUnavailable):
        plan_for(FakeModelStore(), make_spec())


def test_a_pull_that_does_not_fit_is_refused_unless_forced(
    tmp_path: Path,
) -> None:
    """
    No fit means a refusal naming --force; --force lets it through.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the refusal mentions --force, force
        clears it, and a fitting plan is never refused.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    short = plan_for(store, make_spec(), available=MIB)
    roomy = plan_for(store, make_spec())
    message = refusal(short, force=False)
    assert message is not None
    assert "--force" in message
    assert refusal(short, force=True) is None
    assert refusal(roomy, force=False) is None


def test_the_plan_text_has_the_fit_message_and_the_sizes(
    tmp_path: Path,
) -> None:
    """
    The printed plan says what is checked: file, cache, context, verdict.

    :param Path tmp_path: Pytest temp dir.
    :returns: Nothing. Passes when the text holds the fit message, the
        file name, the cache type and the context.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    plan = plan_for(store, make_spec(flags=tuple(Q8_FLAGS.split())))
    text = render_plan(plan)
    assert plan.fit.message in text
    assert "a.gguf" in text
    assert "q8_0" in text
    assert str(SPEC_CONTEXT) in text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("8GiB", 8 * GIB),
        ("8gib", 8 * GIB),
        ("8 GiB", 8 * GIB),
        ("8G", 8 * GIB),
        ("8192MiB", 8192 * MIB),
        ("8192M", 8192 * MIB),
        ("7.5GiB", 7680 * MIB),
    ],
)
def test_parse_size_reads_a_number_with_a_binary_unit(
    text: str, expected: int
) -> None:
    """
    `--vram` accepts MiB and GiB, short or long, in any case.

    :param str text: The size text, from the table.
    :param int expected: The bytes it means.
    :returns: Nothing. Passes when the parsed bytes equal `expected`.
    :rtype: None
    """
    assert parse_size(text) == expected


@pytest.mark.parametrize("text", ["8", "GiB", "abc", "-1GiB", "0GiB", "8TB"])
def test_parse_size_rejects_a_bad_size(text: str) -> None:
    """
    No unit, no number, zero, negative or an unknown unit is an error.

    :param str text: A bad size, from the table.
    :returns: Nothing. Passes when ValueError names the text.
    :rtype: None
    """
    with pytest.raises(ValueError, match="size"):
        parse_size(text)


def test_format_progress_gives_percent_and_sizes() -> None:
    """
    A progress line names the file, the percent and the bytes.

    :returns: Nothing. Passes when the line is exactly the expected one.
    :rtype: None
    """
    line = format_progress(Progress("a.gguf", 512 * MIB, GIB))
    assert line == "a.gguf: 50% (512.0 MiB of 1.0 GiB)"


LICENCE_SOURCE = ModelSource("org/repo", "a.gguf")
CHECKED_LICENCES = ["apache-2.0", "mit"]
UNCHECKED_LICENCES = ["gemma", "llama3.1", "cc-by-nc-4.0", "other"]


def test_read_licence_gives_the_tag_of_the_card() -> None:
    """
    The licence read is the one the store reports for the source.

    :returns: Nothing. Passes when the seeded tag comes back.
    :rtype: None
    """
    store = FakeModelStore()
    store.seed_licence(LICENCE_SOURCE, "mit")
    assert read_licence(store, LICENCE_SOURCE) == "mit"


def test_read_licence_is_none_when_the_card_is_unreachable() -> None:
    """
    An unreachable card is an unknown licence, not a failed pull.

    :returns: Nothing. Passes when None is returned and nothing is raised.
    :rtype: None
    """
    assert read_licence(FakeModelStore(), LICENCE_SOURCE) is None


class UnreadableCardStore(FakeModelStore):
    """
    A store whose card is a reply that is not a model description.
    """

    def licence(self, _source: ModelSource) -> str | None:
        """
        Fail as the HTTP store does for a reply that is not JSON.

        :param ModelSource _source: The source.
        :returns: Never.
        :rtype: str | None
        :raises ModelStoreError: Always.
        """
        raise ModelStoreError("the hub gave an unreadable model description")


def test_read_licence_is_none_when_the_card_is_unreadable() -> None:
    """
    A card that cannot be read is an unknown licence, not a failed pull.

    :returns: Nothing. Passes when None is returned and nothing is raised.
    :rtype: None
    """
    store = UnreadableCardStore()
    assert read_licence(store, LICENCE_SOURCE) is None


@pytest.mark.parametrize("licence", CHECKED_LICENCES)
def test_a_checked_licence_is_shown_without_a_warning(licence: str) -> None:
    """
    Apache-2.0 and MIT are printed as they are, with no warning.

    :param str licence: A licence of the checked list, from the table.
    :returns: Nothing. Passes when the notice names the licence and has no
        warning line.
    :rtype: None
    """
    notice = render_licence_notice(licence)
    assert licence in notice
    assert "warning" not in notice


@pytest.mark.parametrize("licence", UNCHECKED_LICENCES)
def test_an_unchecked_licence_is_shown_with_a_warning(licence: str) -> None:
    """
    Any other licence is printed with a warning that it is the user's own
    responsibility.

    :param str licence: A licence outside the checked list, from the table.
    :returns: Nothing. Passes when the notice names the licence and warns.
    :rtype: None
    """
    notice = render_licence_notice(licence)
    assert licence in notice
    assert "warning" in notice
    assert "responsibility" in notice


def test_an_unknown_licence_is_said_to_be_unknown_with_a_warning() -> None:
    """
    No licence tag, or no card, is "licence unknown" plus the warning.

    :returns: Nothing. Passes when the notice says unknown and warns.
    :rtype: None
    """
    notice = render_licence_notice(None)
    assert "licence unknown" in notice
    assert "responsibility" in notice


def test_provider_spec_gives_the_spec_with_the_providers_source() -> None:
    """
    The spec of a ModelScope pull carries the mirror's repo and revision.

    :returns: Nothing. Passes when the source follows the provider and the
        Hugging Face view is the spec itself.
    :rtype: None
    """
    source = ModelSource(
        "org/repo",
        "a.gguf",
        mirrors=(Mirror(MODELSCOPE, "other/repo", "abc"),),
    )
    spec = make_spec(source=source)
    assert provider_spec(spec, HUGGING_FACE) is spec
    scoped = provider_spec(spec, MODELSCOPE)
    assert scoped.source is not None
    assert (scoped.source.repo, scoped.source.revision) == (
        "other/repo",
        "abc",
    )
    assert scoped.file == spec.file


def test_provider_spec_without_a_source_is_an_error() -> None:
    """
    A model with no source cannot be pulled from any provider.

    :returns: Nothing. Passes when PullError names the model.
    :rtype: None
    """
    with pytest.raises(PullError, match="no source"):
        provider_spec(make_spec(source=None), MODELSCOPE)


def test_the_default_provider_shows_the_one_licence_line() -> None:
    """
    For Hugging Face nothing changes: one licence, the usual warning rules.

    :returns: Nothing. Passes when the text equals the single notice.
    :rtype: None
    """
    assert render_licences(HUGGING_FACE, "mit", None) == "licence: mit"


def test_a_mirror_shows_both_licences_without_a_warning_when_they_agree() -> (
    None
):
    """
    The same checked licence on both cards is printed twice, no warning.

    :returns: Nothing. Passes when both providers are named and nothing
        warns.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, "apache-2.0", "apache-2.0")
    assert "modelscope: apache-2.0" in text
    assert "huggingface: apache-2.0" in text
    assert "warning" not in text


def test_a_mirror_warns_when_the_licences_differ() -> None:
    """
    Two different licences are a warning that names both.

    :returns: Nothing. Passes when the warning says they differ.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, "apache-2.0", "mit")
    assert "differ" in text
    assert "apache-2.0" in text
    assert "mit" in text


def test_a_mirror_with_an_unknown_original_licence_warns() -> None:
    """
    When the original card cannot be read the licence is unverified.

    :returns: Nothing. Passes when the original is called unknown and the
        text warns.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, "apache-2.0", None)
    assert "huggingface: unknown" in text
    assert "warning" in text
    assert "differ" not in text


@pytest.mark.parametrize("licence", ["gpl-3.0", "llama3"])
def test_an_unchecked_licence_at_a_mirror_gets_the_usual_warning(
    licence: str,
) -> None:
    """
    Both cards agree on a licence Crisol has not checked: the usual warning.

    :param str licence: A licence outside the checked list.
    :returns: Nothing. Passes when the responsibility warning is present
        and the "differ" one is not.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, licence, licence)
    assert "responsibility" in text
    assert "differ" not in text


@pytest.mark.parametrize(
    ("shown", "original"), [("mit", "gpl-3.0"), ("gpl-3.0", "mit")]
)
def test_one_unchecked_card_at_a_mirror_still_warns(
    shown: str, original: str
) -> None:
    """
    The responsibility warning appears when only one of the cards is
    unchecked, whichever one it is.

    :param str shown: The mirror's licence.
    :param str original: The Hugging Face licence.
    :returns: Nothing. Passes when both licences are named, the licences
        warning and the responsibility warning are present.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, shown, original)
    assert f"licence at {MODELSCOPE}: {shown}" in text
    assert f"licence at {HUGGING_FACE}: {original}" in text
    assert "differ" in text
    assert "responsibility" in text


PIN = "a" * 64


@pytest.mark.parametrize(
    ("source", "provider", "expected"),
    [
        (SOURCE, MODELSCOPE, True),
        (SOURCE, HUGGING_FACE, False),
        (replace(SOURCE, sha256=PIN), MODELSCOPE, False),
        (
            replace(SOURCE, mirrors=(Mirror(HUGGING_FACE, "o/r", "main"),)),
            MODELSCOPE,
            True,
        ),
        (
            replace(SOURCE, mirrors=(Mirror(MODELSCOPE, "o/r", "master"),)),
            MODELSCOPE,
            False,
        ),
    ],
)
def test_the_unpinned_warning_is_for_a_guessed_mirror_without_a_pin(
    source: ModelSource, provider: str, expected: bool
) -> None:
    """
    Only a non-default provider with no mirror entry and no pin warns.

    :param ModelSource source: The model's Hugging Face source.
    :param str provider: The provider of the pull.
    :param bool expected: Whether a warning is wanted.
    :returns: None; a pass means the warning is present exactly when
        expected, and then says what to run.
    :rtype: None
    """
    warning = unpinned_warning(provider, make_spec(source=source))
    assert (warning is not None) is expected
    if warning is not None:
        assert "unpinned" in warning
        assert "guessed from the repo name" in warning
        assert "crisol model pin m" in warning
        assert "model card" in warning


def test_a_model_without_a_source_has_no_unpinned_warning() -> None:
    """
    There is nothing to warn about without a source.

    :returns: None; a pass means the answer is None.
    :rtype: None
    """
    assert unpinned_warning(MODELSCOPE, make_spec(source=None)) is None


def test_the_unpinned_warning_text_is_complete() -> None:
    """
    The warning is the sentence the user is told to act on.

    :returns: None; a pass means the exact text.
    :rtype: None
    """
    assert unpinned_warning(MODELSCOPE, make_spec()) == (
        "warning: unpinned, the mirror repo is guessed from the repo "
        "name; run `crisol model pin m` after comparing the digest with "
        "the model card"
    )


def test_a_head_window_of_one_byte_is_valid() -> None:
    """
    The smallest window starts and ends at one byte.

    :returns: None; a pass means HeadWindow(1, 1) is built.
    :rtype: None
    """
    assert HeadWindow(1, 1).start_bytes == 1


def test_a_size_that_rounds_to_one_byte_is_valid() -> None:
    """
    A size is refused only when it rounds down to zero.

    :returns: None; a pass means 0.00000096m gives one byte.
    :rtype: None
    """
    assert parse_size("0.00000096m") == 1


def test_an_unknown_mirror_licence_is_written_unknown() -> None:
    """
    A mirror card without a licence reads `unknown`.

    :returns: None; a pass means the mirror line says unknown.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, None, "mit")
    assert f"licence at {MODELSCOPE}: unknown" in text


def test_two_checked_licences_that_differ_get_one_warning_only() -> None:
    """
    Two checked licences that differ warn about the difference but not about
    responsibility, and the lines are separated by newlines.

    :returns: None; a pass means three lines and no responsibility warning.
    :rtype: None
    """
    text = render_licences(MODELSCOPE, "mit", "apache-2.0")
    assert "differ" in text
    assert "responsibility" not in text
    assert len(text.splitlines()) == 3


def test_the_plan_shows_the_size_of_the_file(tmp_path: Path) -> None:
    """
    The first line of a plan gives the size in readable units.

    :param Path tmp_path: An empty directory for the GGUF header.
    :returns: None; a pass means the size text is in the plan.
    :rtype: None
    """
    store = seeded_store(tmp_path, SMALL)
    plan = plan_for(store, make_spec())
    assert format_size(plan.remote.size_bytes) in render_plan(plan)
