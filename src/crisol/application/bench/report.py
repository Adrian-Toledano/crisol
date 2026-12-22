"""Rows of the bench report: one per model, preset, fingerprint, think and
case, with the change against the base model.

Pure functions over `BenchResult`, so the numbers can be tested without
rich or files. The CSV has no prompt token counts, so whether a prompt
speed is meaningful is decided by the case name: only the cases in
`LONG_PROMPT_CASES` (the bench file's `long`, about 2000 tokens) keep it.
A prompt of a few tokens makes the speed meaningless (spike S3).

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from crisol.domain.bench import BenchResult
from crisol.domain.model_ids import full_id
from crisol.domain.model_ids import split_id as split_model_id

LONG_PROMPT_CASES = ("long",)
NOISY_SPREAD_PCT = 10.0

GroupKey = tuple[str, str, str, bool | None, str]
BaseKey = tuple[str, bool | None, str]


@dataclass(frozen=True, slots=True)
class ReportRow:
    """
    One line of the report.

    :ivar str model: The base model id.
    :ivar str preset: The preset name, empty for the base model.
    :ivar str case: The case name.
    :ivar str fingerprint: The flags fingerprint.
    :ivar bool | None think: The thinking switch, None when unknown.
    :ivar float | None gen_tps: Median generation speed.
    :ivar float | None gen_spread_pct: Its spread in percent.
    :ivar float | None prompt_tps: Median prompt speed, None unless the
        case has a long prompt.
    :ivar float | None prompt_eval_s: The server's prompt processing time.
    :ivar float | None wall_ttft_s: Wall time to the first token.
    :ivar float | None load_s: Approximate model load time.
    :ivar int | None vram_mb: VRAM in use after the case.
    :ivar int | None vram_baseline_mb: VRAM in use before the run.
    :ivar int repeats: Measured requests behind the medians.
    :ivar str server_build: The llama.cpp build, empty when unknown.
    :ivar datetime at: When the case finished.
    :ivar float | None gen_delta_pct: Generation speed change against the
        base row, None for a base row or when either side is unknown.
    :ivar int | None vram_delta_mb: VRAM change in MiB against the base
        row, None under the same conditions.
    :ivar bool noisy: One repeat, or a spread above `NOISY_SPREAD_PCT`.
    """

    model: str
    preset: str
    case: str
    fingerprint: str
    think: bool | None
    gen_tps: float | None
    gen_spread_pct: float | None
    prompt_tps: float | None
    prompt_eval_s: float | None
    wall_ttft_s: float | None
    load_s: float | None
    vram_mb: int | None
    vram_baseline_mb: int | None
    repeats: int
    server_build: str
    at: datetime
    gen_delta_pct: float | None
    vram_delta_mb: int | None
    noisy: bool


def build_report(
    results: Sequence[BenchResult],
    models: Sequence[str] = (),
    show_all: bool = False,
) -> tuple[ReportRow, ...]:
    """
    Build the report rows.

    The base row of a preset row is the newest run of the base model, for
    the same case and think switch, that is not later than the preset run
    (the fingerprint is not compared: a preset changes the flags).

    :param Sequence[BenchResult] results: Every CSV row, in any order.
    :param Sequence[str] models: Keep only these base ids (or full ids);
        empty keeps all. Differences use the unfiltered rows.
    :param bool show_all: List every run, not only the latest of each
        combination.
    :returns: The rows ordered by base model, preset (base first), case,
        think, fingerprint and time.
    :rtype: tuple[ReportRow, ...]
    """
    ordered = sorted(results, key=lambda result: result.at)
    bases = base_runs(ordered)
    picked = ordered if show_all else latest_runs(ordered)
    rows = [make_row(result, bases) for result in picked]
    wanted = [row for row in rows if keeps(row, models)]
    return tuple(sorted(wanted, key=sort_key))


def split_id(result: BenchResult) -> tuple[str, str]:
    """
    Split a result into its base id and its preset.

    Old rows may hold `base:preset` as the model with no preset cell.

    :param BenchResult result: The result.
    :returns: The base id and the preset name (empty for a base).
    :rtype: tuple[str, str]
    """
    base, rest = split_model_id(result.model)
    return base, result.preset or rest


def group_key(result: BenchResult) -> GroupKey:
    """
    Name the combination a result belongs to.

    :param BenchResult result: The result.
    :returns: Base id, preset, fingerprint, think switch and case.
    :rtype: GroupKey
    """
    base, preset = split_id(result)
    return base, preset, result.flags_fingerprint, result.think, result.case


def latest_runs(ordered: Sequence[BenchResult]) -> list[BenchResult]:
    """
    Keep the newest run of each combination.

    :param Sequence[BenchResult] ordered: Results, oldest first.
    :returns: One result per combination.
    :rtype: list[BenchResult]
    """
    newest = {group_key(result): result for result in ordered}
    return list(newest.values())


def base_runs(
    ordered: Sequence[BenchResult],
) -> dict[BaseKey, list[BenchResult]]:
    """
    Collect the base-model runs by model, think switch and case.

    :param Sequence[BenchResult] ordered: Results, oldest first.
    :returns: The runs of each key, oldest first.
    :rtype: dict[BaseKey, list[BenchResult]]
    """
    found: dict[BaseKey, list[BenchResult]] = {}
    for result in ordered:
        base, preset = split_id(result)
        if not preset:
            key = (base, result.think, result.case)
            found.setdefault(key, []).append(result)
    return found


def make_row(
    result: BenchResult, bases: dict[BaseKey, list[BenchResult]]
) -> ReportRow:
    """
    Turn a result into a report row, with its difference to the base.

    :param BenchResult result: The result.
    :param dict[BaseKey, list[BenchResult]] bases: Base runs by key.
    :returns: The row.
    :rtype: ReportRow
    """
    model, preset = split_id(result)
    reference = find_base(result, model, preset, bases)
    timings = result.timings
    ttft = timings.ttft
    long_prompt = result.case in LONG_PROMPT_CASES
    return ReportRow(
        model=model,
        preset=preset,
        case=result.case,
        fingerprint=result.flags_fingerprint,
        think=result.think,
        gen_tps=timings.gen_tps,
        gen_spread_pct=result.gen_spread_pct,
        prompt_tps=timings.prompt_tps if long_prompt else None,
        prompt_eval_s=None if ttft is None else ttft.total_seconds(),
        wall_ttft_s=result.wall_ttft_s,
        load_s=result.load_s,
        vram_mb=result.vram_after_case_mb,
        vram_baseline_mb=result.vram_baseline_mb,
        repeats=result.repeats,
        server_build=result.server_build,
        at=result.at,
        gen_delta_pct=percent_change(timings.gen_tps, reference),
        vram_delta_mb=vram_change(result.vram_after_case_mb, reference),
        noisy=is_noisy(result),
    )


def find_base(
    result: BenchResult,
    model: str,
    preset: str,
    bases: dict[BaseKey, list[BenchResult]],
) -> BenchResult | None:
    """
    Find the base run a preset run is compared with.

    :param BenchResult result: The preset result.
    :param str model: Its base id.
    :param str preset: Its preset; empty means no comparison.
    :param dict[BaseKey, list[BenchResult]] bases: Base runs by key.
    :returns: The newest base run not later than `result`, or None.
    :rtype: BenchResult | None
    """
    if not preset:
        return None
    runs = bases.get((model, result.think, result.case), [])
    earlier = [run for run in runs if run.at <= result.at]
    return earlier[-1] if earlier else None


def percent_change(
    value: float | None, reference: BenchResult | None
) -> float | None:
    """
    Compute the change of the generation speed against the reference.

    :param float | None value: The speed of the row.
    :param BenchResult | None reference: The base run, or None.
    :returns: The change in percent, or None when it cannot be told.
    :rtype: float | None
    """
    if value is None or reference is None:
        return None
    before = reference.timings.gen_tps
    if before is None or before <= 0:
        return None
    return (value - before) / before * 100


def vram_change(
    value: int | None, reference: BenchResult | None
) -> int | None:
    """
    Compute the VRAM change in MiB against the reference.

    :param int | None value: The VRAM of the row.
    :param BenchResult | None reference: The base run, or None.
    :returns: The change, or None when either side is unknown.
    :rtype: int | None
    """
    if value is None or reference is None:
        return None
    before = reference.vram_after_case_mb
    return None if before is None else value - before


def is_noisy(result: BenchResult) -> bool:
    """
    Say whether the numbers are too thin to trust.

    :param BenchResult result: The result.
    :returns: True for one repeat or a spread above the limit.
    :rtype: bool
    """
    spread = result.gen_spread_pct
    return result.repeats == 1 or (
        spread is not None and spread > NOISY_SPREAD_PCT
    )


def keeps(row: ReportRow, models: Sequence[str]) -> bool:
    """
    Say whether the row passes the model filter.

    :param ReportRow row: The row.
    :param Sequence[str] models: Base ids or full ids; empty keeps all.
    :returns: True when kept.
    :rtype: bool
    """
    if not models:
        return True
    full = full_id(row.model, row.preset)
    return row.model in models or full in models


def sort_key(row: ReportRow) -> tuple[str, str, str, str, str, datetime]:
    """
    Order rows by model, base first, case, think, fingerprint, time.

    :param ReportRow row: The row.
    :returns: The sort key.
    :rtype: tuple[str, str, str, str, str, datetime]
    """
    think = {None: "", False: "0", True: "1"}[row.think]
    return (
        row.model,
        row.preset,
        row.case,
        think,
        row.fingerprint,
        row.at,
    )
