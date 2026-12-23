"""The use case behind `crisol model pull`: check the fit, then download.

The GGUF header is inside the file, so the check reads only the start of
the file: a head of 4 MiB, doubled while the metadata is not complete, up
to 64 MiB. The header parser is passed in as a function, because the
application layer cannot import the GGUF reader of the infrastructure.

The file is ordered constants, classes, then functions.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from crisol.application.fit_check import (
    CacheType,
    FitResult,
    cache_type_from_flags,
    check_fit,
    uses_cpu_moe,
)
from crisol.application.model_list import format_size
from crisol.domain.errors import (
    InvalidGguf,
    ModelStoreError,
    TruncatedGguf,
)
from crisol.domain.gguf import GgufHeader
from crisol.domain.model_files import (
    HUGGING_FACE,
    ModelSource,
    Progress,
    RemoteFile,
    require_pinned,
)
from crisol.domain.models import ModelSpec, SharedSettings
from crisol.domain.ports import ModelStore
from crisol.domain.sizes import GIB, MIB

SIZE_PATTERN = re.compile(r"\s*(\d+(?:\.\d+)?)\s*([a-z]+)\s*")
SIZE_UNITS = {
    "m": MIB,
    "mib": MIB,
    "g": GIB,
    "gib": GIB,
}
CHECKED_LICENCES = frozenset({"apache-2.0", "mit"})
UNCHECKED_WARNING = (
    "warning: this licence has not been checked by Crisol; "
    "reading and following it is your own responsibility"
)
HeaderParser = Callable[[bytes, int, str], GgufHeader]


class PullError(Exception):
    """
    A pull cannot start for a reason of the request, not of the store.

    The message says what to change.
    """


@dataclass(frozen=True, slots=True)
class HeadWindow:
    """
    How much of the file start to ask for when reading its header.

    :ivar int start_bytes: The first request, at least 1.
    :ivar int limit_bytes: The largest request; each retry doubles the
        last one, and the last is cut to this. At least `start_bytes`.
    """

    start_bytes: int
    limit_bytes: int

    def __post_init__(self) -> None:
        """
        Validate the window.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If start_bytes is below 1 or above the limit.
        """
        if not 1 <= self.start_bytes <= self.limit_bytes:
            raise ValueError("start_bytes must be between 1 and the limit")


DEFAULT_WINDOW = HeadWindow(start_bytes=4 * MIB, limit_bytes=64 * MIB)


@dataclass(frozen=True, slots=True)
class PullPlan:
    """
    What a pull would do, known before any byte of the model is saved.

    :ivar RemoteFile remote: The file's size and SHA-256.
    :ivar GgufHeader header: The attention geometry read from its start.
    :ivar FitResult fit: Whether it fits the VRAM offered.
    :ivar str cache_type: The KV cache type the check assumed.
    :ivar int context_length: The context the check assumed.
    """

    remote: RemoteFile
    header: GgufHeader
    fit: FitResult
    cache_type: str
    context_length: int


def plan_pull(
    store: ModelStore,
    parse: HeaderParser,
    spec: ModelSpec,
    shared: SharedSettings,
    available_bytes: int,
    window: HeadWindow = DEFAULT_WINDOW,
    on_cpu: bool = False,
) -> PullPlan:
    """
    Read the remote header and check the model against the VRAM.

    The KV cache type and the `--n-cpu-moe` flag come from the shared base
    text plus the model's flags. The context is the spec's, else the one
    the file was trained with.

    :param ModelStore store: Where the source is read.
    :param HeaderParser parse: Reads a header from the start of a file.
    :param ModelSpec spec: The model, with a source.
    :param SharedSettings shared: The file's shared block.
    :param int available_bytes: The VRAM offered, at least 1.
    :param HeadWindow window: How much of the file start to ask for.
    :param bool on_cpu: True for the CPU backend: `available_bytes` is
        system RAM (see `check_fit`).
    :returns: The plan.
    :rtype: PullPlan
    :raises PullError: If the model has no source, or the source file is
        not the model's file.
    :raises ValueError: If the cache types differ or are not supported.
    :raises InvalidGguf: If the header is unreadable or longer than the
        window.
    :raises SourceUnavailable: If the source cannot be reached.
    :raises ChecksumMismatch: If the source pins a sha256 the server does
        not declare.
    """
    source = pullable_source(spec)
    remote = store.inspect(source)
    require_pinned(remote)
    header = read_remote_header(store, remote, parse, window)
    text = flag_text(spec, shared)
    cache_type = pull_cache_type(text, on_cpu)
    context = spec.context_length or header.context_length
    fit = check_fit(
        weights_bytes=remote.size_bytes,
        kv_elements_per_token=header.kv_elements_per_token,
        context_length=context,
        cache_type=cache_type,
        available_bytes=available_bytes,
        cpu_moe=uses_cpu_moe(text),
        on_cpu=on_cpu,
    )
    return PullPlan(remote, header, fit, cache_type.value, context)


def pullable_source(spec: ModelSpec) -> ModelSource:
    """
    Give the source of a model, if a pull would put the file where it runs.

    The download is saved under the source file name, and llama-swap loads
    the model's `file`, so the two names must be the same.

    :param ModelSpec spec: The model.
    :returns: Its source.
    :rtype: ModelSource
    :raises PullError: If there is no source, or `spec.file` is not the
        source file; the message names both and the fix.
    """
    source = spec.source
    if source is None:
        raise PullError(f"{spec.runtime_id} has no source to pull from")
    if spec.file != source.file:
        raise PullError(
            f"{spec.runtime_id}: the file is {spec.file!r} but the source "
            f"file is {source.file!r}, so the download would not be the "
            "file llama-swap loads. Fix it with 'crisol model set "
            f"{spec.runtime_id} --file ... --source-file ...'"
        )
    return source


def provider_spec(spec: ModelSpec, provider: str) -> ModelSpec:
    """
    Give the spec with its source as one provider knows it.

    :param ModelSpec spec: The model.
    :param str provider: "huggingface" or "modelscope".
    :returns: The spec itself for Hugging Face, else a copy whose source
        is the provider's view (the mirror entry, else the default
        branch). The pin is kept.
    :rtype: ModelSpec
    :raises PullError: If the model has no source.
    :raises ValueError: If the provider is unknown.
    """
    source = spec.source
    if source is None:
        raise PullError(f"{spec.runtime_id} has no source to pull from")
    if provider == HUGGING_FACE:
        return spec
    return replace(spec, source=source.for_provider(provider))


def unpinned_warning(provider: str, spec: ModelSpec) -> str | None:
    """
    Warn when a mirror pull rests on a guessed repo and no pinned digest.

    :param str provider: The provider of the pull.
    :param ModelSpec spec: The model with its Hugging Face source.
    :returns: A warning for a provider other than Hugging Face when the
        source has no `mirrors:` entry for it and no sha256 pin, else
        None (also None for a model without a source).
    :rtype: str | None
    """
    source = spec.source
    if source is None or provider == HUGGING_FACE or source.sha256:
        return None
    if any(mirror.provider == provider for mirror in source.mirrors):
        return None
    return (
        f"warning: unpinned, the mirror repo is guessed from the repo "
        f"name; run `crisol model pin {spec.runtime_id}` after comparing "
        "the digest with the model card"
    )


def read_remote_header(
    store: ModelStore,
    remote: RemoteFile,
    parse: HeaderParser,
    window: HeadWindow,
) -> GgufHeader:
    """
    Read a header from the start of a remote file, doubling the head.

    :param ModelStore store: Where the source is read.
    :param RemoteFile remote: The file; its size is passed to the parser.
    :param HeaderParser parse: Reads a header from the start of a file.
    :param HeadWindow window: The first head size and the largest.
    :returns: The header.
    :rtype: GgufHeader
    :raises InvalidGguf: If the bytes are not a GGUF, or the metadata is
        not complete in `window.limit_bytes`; that message names --force.
    :raises SourceUnavailable: If the source cannot be reached.
    """
    length = window.start_bytes
    while True:
        head = store.read_head(remote.source, length)
        try:
            return parse(head, remote.size_bytes, remote.source.file)
        except TruncatedGguf:
            if length >= window.limit_bytes:
                raise too_large(remote, window) from None
            length = min(length * 2, window.limit_bytes)


def too_large(remote: RemoteFile, window: HeadWindow) -> InvalidGguf:
    """
    Build the error for metadata that does not end within the window.

    :param RemoteFile remote: The file.
    :param HeadWindow window: The window that was tried.
    :returns: The error to raise.
    :rtype: InvalidGguf
    """
    return InvalidGguf(
        f"{remote.source.file}: the GGUF metadata is not complete in the "
        f"first {format_size(window.limit_bytes)}, so the fit cannot be "
        "checked; use --force to download without the check"
    )


def flag_text(spec: ModelSpec, shared: SharedSettings) -> str:
    """
    Join the shared base text and the model's flags.

    :param ModelSpec spec: The model.
    :param SharedSettings shared: The file's shared block.
    :returns: The text the fit-check flag readers look at.
    :rtype: str
    """
    return " ".join([shared.base or "", *spec.flags])


def pull_cache_type(text: str, on_cpu: bool) -> CacheType:
    """
    Pick the KV cache type the model will really run with.

    The CPU flags drop the cache type flags (ADR-0039), so the cache is
    f16 there whatever the CUDA flag text says.

    :param str text: The shared base text plus the model's flags.
    :param bool on_cpu: True for the CPU backend.
    :returns: `f16` on the CPU, else the type the flags name.
    :rtype: CacheType
    :raises ValueError: If the cache types differ or are not supported.
    """
    if on_cpu:
        return CacheType.F16
    return cache_type_from_flags(text)


def refusal(plan: PullPlan, force: bool) -> str | None:
    """
    Say why a pull must not go on, or None when it may.

    :param PullPlan plan: The plan.
    :param bool force: True when the user passed --force.
    :returns: A sentence naming --force when the model does not fit and
        force is off, else None. A model that was not estimated fits.
    :rtype: str | None
    """
    if plan.fit.fits or force:
        return None
    return (
        f"{plan.remote.source.file} does not fit; use --force to download "
        "anyway, or --vram to check against other hardware"
    )


def render_plan(plan: PullPlan) -> str:
    """
    Describe what was checked and the verdict, for the CLI.

    :param PullPlan plan: The plan.
    :returns: Two lines: the file and the assumptions, then the verdict.
    :rtype: str
    """
    size = format_size(plan.remote.size_bytes)
    assumed = f"{plan.cache_type} KV cache, context {plan.context_length}"
    return f"{plan.remote.source.file}: {size} ({assumed})\n{plan.fit.message}"


def read_licence(store: ModelStore, source: ModelSource) -> str | None:
    """
    Read the licence tag of the source's card; None when it is unknown.

    :param ModelStore store: Where the card is read.
    :param ModelSource source: The source to be pulled.
    :returns: The tag, or None for a card without one or one that cannot
        be reached or read (any ModelStoreError): the pull goes on and the
        notice says "unknown".
    :rtype: str | None
    """
    try:
        return store.licence(source)
    except ModelStoreError:
        return None


def render_licence_notice(licence: str | None) -> str:
    """
    Say which licence the model has and, unless it was checked, warn.

    A licence of `CHECKED_LICENCES` (the ones `docs/licenses.md` lists) is
    printed alone. Any other licence, and an unknown one, is followed by a
    warning that it is the user's own responsibility.

    :param str | None licence: The card's licence tag, or None.
    :returns: One line, or two when there is a warning.
    :rtype: str
    """
    if licence in CHECKED_LICENCES:
        return f"licence: {licence}"
    name = "licence unknown" if licence is None else f"licence: {licence}"
    return f"{name}\n{UNCHECKED_WARNING}"


def render_licences(
    provider: str, shown: str | None, original: str | None
) -> str:
    """
    Describe the licence of a pull from one provider.

    From Hugging Face it is the single notice of `render_licence_notice`.
    From a mirror both cards are printed: the mirror's and the original's
    (read from Hugging Face). A warning follows when they differ, and the
    usual one when a licence is unchecked or unknown.

    :param str provider: The provider the file comes from.
    :param str | None shown: The licence of that provider's card.
    :param str | None original: The licence of the original card on
        Hugging Face, or None when unknown.
    :returns: The text to print.
    :rtype: str
    """
    if provider == HUGGING_FACE:
        return render_licence_notice(shown)
    lines = [
        f"licence at {provider}: {shown or 'unknown'}",
        f"licence at {HUGGING_FACE}: {original or 'unknown'}",
    ]
    if shown is not None and original is not None and shown != original:
        lines.append(
            f"warning: the licences differ ({provider}: {shown}, "
            f"{HUGGING_FACE}: {original}); read both before you continue"
        )
    if not {shown, original} <= CHECKED_LICENCES:
        lines.append(UNCHECKED_WARNING)
    return "\n".join(lines)


def parse_size(text: str) -> int:
    """
    Read a size such as `8GiB` or `8192MiB` into bytes.

    `G` and `M` mean GiB and MiB, as VRAM is sold. The unit is required.

    :param str text: A number (decimals allowed) and a unit, any case.
    :returns: The size in bytes, rounded down.
    :rtype: int
    :raises ValueError: If the text is not a positive size with a known
        unit; the message names the text.
    """
    match = SIZE_PATTERN.fullmatch(text.lower())
    if match is None or match.group(2) not in SIZE_UNITS:
        raise ValueError(f"bad size {text!r}: write it like 8GiB or 8192MiB")
    size = int(float(match.group(1)) * SIZE_UNITS[match.group(2)])
    if size < 1:
        raise ValueError(f"bad size {text!r}: it must be above zero")
    return size


def format_progress(progress: Progress) -> str:
    """
    Write one progress line.

    :param Progress progress: The update.
    :returns: Text such as "a.gguf: 50% (512.0 MiB of 1.0 GiB)".
    :rtype: str
    """
    percent = percent_of(progress)
    done = format_size(progress.downloaded_bytes)
    total = format_size(progress.total_bytes)
    return f"{progress.name}: {percent}% ({done} of {total})"


def percent_of(progress: Progress) -> int:
    """
    Give how much of the file has arrived, in whole percent.

    :param Progress progress: The update.
    :returns: 0 to 100, rounded down.
    :rtype: int
    """
    return progress.downloaded_bytes * 100 // progress.total_bytes
