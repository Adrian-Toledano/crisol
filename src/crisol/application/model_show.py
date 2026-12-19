"""The text of `crisol model show <id>`: parameters and bench numbers.

The file is ordered constants, then functions.
"""

from crisol.application.model_catalog import FileState
from crisol.application.model_list import (
    format_optional,
    format_size,
    format_ttl,
)
from crisol.domain.bench import BenchResult
from crisol.domain.models import ModelSpec, SharedSettings

NO_BENCH = "bench: no bench runs yet"
INDENT = "  "


def render_show(
    spec: ModelSpec,
    shared: SharedSettings,
    state: FileState,
    results: tuple[BenchResult, ...],
) -> str:
    """
    Describe one model: its effective parameters, then its bench numbers.

    :param ModelSpec spec: The effective (merged) spec of the id.
    :param SharedSettings shared: The file's shared block.
    :param FileState state: Whether the GGUF is on disk.
    :param tuple[BenchResult, ...] results: Every row of the bench CSV;
        only those of this id are used.
    :returns: The lines, joined by newlines.
    :rtype: str
    """
    lines = [
        *parameter_lines(spec, shared, state),
        *shared_lines(shared),
        *bench_lines(spec.runtime_id, results),
    ]
    return "\n".join(lines)


def parameter_lines(
    spec: ModelSpec, shared: SharedSettings, state: FileState
) -> list[str]:
    """
    Write the effective parameters of the spec.

    :param ModelSpec spec: The effective spec.
    :param SharedSettings shared: Supplies the ttl default.
    :param FileState state: Whether the GGUF is on disk.
    :returns: The lines.
    :rtype: list[str]
    """
    roles = ",".join(sorted(role.value for role in spec.roles))
    ttl = format_ttl(spec.effective_ttl(shared.ttl))
    return [
        f"id: {spec.runtime_id}",
        f"alias: {spec.alias}",
        f"roles: {roles}",
        f"file: {file_text(spec, state)}",
        f"context length: {format_optional(spec.context_length)}",
        f"ttl: {ttl}",
        f"source: {source_text(spec)}",
        *flag_lines(spec),
    ]


def file_text(spec: ModelSpec, state: FileState) -> str:
    """
    Write the file name with its state, or "-" when no file is named.

    :param ModelSpec spec: The spec.
    :param FileState state: Whether the GGUF is on disk.
    :returns: Text such as "m.gguf (present, 3.0 GiB)".
    :rtype: str
    """
    if spec.file is None:
        return "-"
    if state.size_bytes is None:
        return f"{spec.file} ({state.status})"
    return f"{spec.file} ({state.status}, {format_size(state.size_bytes)})"


def source_text(spec: ModelSpec) -> str:
    """
    Write where `pull` fetches the file from, or "-".

    :param ModelSpec spec: The spec.
    :returns: Text such as "org/repo m.gguf @ main".
    :rtype: str
    """
    source = spec.source
    if source is None:
        return "-"
    return f"{source.repo} {source.file} @ {source.revision}"


def flag_lines(spec: ModelSpec) -> list[str]:
    """
    Write the extra flags, one per line under a heading.

    :param ModelSpec spec: The spec.
    :returns: The lines; empty when the spec has no flags.
    :rtype: list[str]
    """
    if not spec.flags:
        return []
    return ["flags:", *(f"{INDENT}{flag}" for flag in spec.flags)]


def shared_lines(shared: SharedSettings) -> list[str]:
    """
    Summarise the shared block, the macro collapsed to one line.

    :param SharedSettings shared: The shared settings.
    :returns: Three lines.
    :rtype: list[str]
    """
    base = "-" if shared.base is None else " ".join(shared.base.split())
    timeout = format_optional(shared.health_check_timeout)
    return [
        f"shared base: {base}",
        f"shared health check timeout: {timeout}",
        f"shared ttl: {format_ttl(shared.ttl)}",
    ]


def bench_lines(
    runtime_id: str, results: tuple[BenchResult, ...]
) -> list[str]:
    """
    Write, per case, the latest row of this id and how many rows it has.

    :param str runtime_id: The id whose rows are used.
    :param tuple[BenchResult, ...] results: Every row of the bench CSV.
    :returns: The lines; one line saying there are none when no row has
        this id.
    :rtype: list[str]
    """
    own = [result for result in results if result.model == runtime_id]
    if not own:
        return [NO_BENCH]
    cases = sorted({result.case for result in own})
    return ["bench:", *(case_line(case, own) for case in cases)]


def case_line(case: str, own: list[BenchResult]) -> str:
    """
    Describe the latest row of one case and the count of its rows.

    :param str case: The case name.
    :param list[BenchResult] own: The rows of one id.
    :returns: Text such as "  short: 44.4 tok/s generation, ... (2 runs,
        latest 2026-12-01T00:00:00+00:00)".
    :rtype: str
    """
    rows = [result for result in own if result.case == case]
    latest = max(rows, key=lambda result: result.at)
    timings = latest.timings
    parts = [
        f"{show(timings.gen_tps, '.1f')} tok/s generation",
        f"{show(timings.prompt_tps, '.1f')} tok/s prompt",
        f"{show(timings.ttft_seconds, '.2f')} s to first token",
        f"{show(latest.vram_after_case_mb, 'd')} MiB VRAM",
    ]
    unit = "run" if len(rows) == 1 else "runs"
    tail = f"({len(rows)} {unit}, latest {latest.at.isoformat()})"
    return f"{INDENT}{case}: " + ", ".join(parts) + f" {tail}"


def show(value: float | int | None, spec: str) -> str:
    """
    Format a number, or "n/a" when it is unknown.

    :param float | int | None value: The number.
    :param str spec: A format specification such as ".1f".
    :returns: The text.
    :rtype: str
    """
    return "n/a" if value is None else format(value, spec)
