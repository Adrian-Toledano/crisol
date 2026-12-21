"""The performance report: one table per group.

Pure functions over `PerfRow` tuples: no file, no clock. A table lists
the median, the range and n of each probe, and the ratio to a baseline
when one is given. The report gives numbers and never judges them.

The swap probe is written as two rows, `<name>.first` and
`<name>.second` (the first call after a swap differs from the second,
spike P1), and the report shows them in their own table, never pooled.

The file is ordered constants, then functions.
"""

from collections.abc import Iterable, Sequence

from crisol.application.perf.commit_rows import rows_of_commit
from crisol.application.perf.perf_csv import PerfRow
from crisol.application.perf.stack_probes import SPEED_PROBE
from crisol.domain.perf import PROBE_GROUPS, ProbeStatus

NO_ROWS = "No measurements.\n"
UNKNOWN = "unknown"
SWAP_MARK = ".swap."
SWAP_SUFFIXES = (".first", ".second")
SWAP_TITLE = "stack, swap first and second call"
HEADER = (
    "| probe | n | median (s) | range (s) | ratio to baseline | status |\n"
    "|---|---|---|---|---|---|\n"
)

ProbeKey = tuple[str, str]

SECONDS_PER_TOKEN = "s per token"


def render_report(
    rows: Sequence[PerfRow],
    baseline: Sequence[PerfRow] = (),
) -> str:
    """
    Print one table per group, largest median first.

    A probe that appears more than once is shown by its last ok row.

    :param Sequence[PerfRow] rows: The measurements to show.
    :param Sequence[PerfRow] baseline: The measurements to compare with,
        empty for none.
    :returns: Markdown text; a one-line message when there are no rows.
    :rtype: str
    """
    latest = latest_rows(rows)
    if not latest:
        return NO_ROWS
    reference = latest_rows(baseline)
    tables = [
        render_table(title, section, reference)
        for title, section in sections(latest)
    ]
    return "\n".join(tables)


def render_baseline_doc(rows: Sequence[PerfRow], git_sha: str) -> str:
    """
    Print the content of `docs/perf-baseline.md` for one commit.

    The text records the commit, the machine, the llama-swap build, the
    date of the latest run and the range of n, then the report tables.
    It only builds the text; the command writes it, and only on request.

    :param Sequence[PerfRow] rows: Rows of any commits.
    :param str git_sha: The commit, the whole sha or its leading part.
    :returns: Markdown text; the plain message when the commit has no
        rows.
    :rtype: str
    """
    chosen = rows_of_commit(rows, git_sha)
    body = render_report(chosen)
    if not chosen:
        return body
    facts = baseline_facts(chosen)
    return f"# Performance baseline\n\n{facts}\n{body}"


def baseline_facts(rows: Sequence[PerfRow]) -> str:
    """
    List where and when the rows were measured.

    :param Sequence[PerfRow] rows: The rows of the commit, not empty.
    :returns: Markdown bullet lines.
    :rtype: str
    """
    counts = [r.summary.n for r in rows]
    stamps = [r.timestamp for r in rows if r.timestamp is not None]
    date = max(stamps).date().isoformat() if stamps else UNKNOWN
    facts = (
        ("Commit", distinct(r.git_sha for r in rows)),
        ("Machine", distinct(r.machine for r in rows)),
        ("llama-swap build", distinct(r.llama_swap_build for r in rows)),
        ("Version", distinct(r.crisol_version for r in rows)),
        ("Date", date),
        ("N", f"{min(counts)} to {max(counts)}"),
    )
    return "".join(f"- {name}: {value}\n" for name, value in facts)


def distinct(values: Iterable[str]) -> str:
    """
    Join the different non-empty values, in order of first appearance.

    :param Iterable[str] values: The values.
    :returns: The values joined by `; `, or `unknown` when none.
    :rtype: str
    """
    found = list(dict.fromkeys(v for v in values if v))
    return "; ".join(found) if found else UNKNOWN


def latest_rows(rows: Sequence[PerfRow]) -> dict[ProbeKey, PerfRow]:
    """
    Keep the last ok row of each probe, in file order.

    A later row that is refused, failed or partial does not replace an ok
    one, so a refusal never hides a good measurement. A probe with no ok
    row shows its last row, which says why.

    :param Sequence[PerfRow] rows: The rows.
    :returns: The rows by (group, probe).
    :rtype: dict[tuple[str, str], PerfRow]
    """
    latest: dict[ProbeKey, PerfRow] = {}
    for item in rows:
        summary = item.summary
        key = (summary.group, summary.probe)
        kept = latest.get(key)
        if kept is None or summary.status == ProbeStatus.OK or not is_ok(kept):
            latest[key] = item
    return latest


def is_ok(row: PerfRow) -> bool:
    """
    Say whether a row measured what it should.

    :param PerfRow row: The row.
    :returns: True when its status is ok.
    :rtype: bool
    """
    return row.summary.status == ProbeStatus.OK


def sections(
    latest: dict[ProbeKey, PerfRow],
) -> list[tuple[str, list[PerfRow]]]:
    """
    Split the rows into tables: one per group, the swap rows apart.

    :param dict[tuple[str, str], PerfRow] latest: The rows by probe.
    :returns: Each table's title and rows, groups in `PROBE_GROUPS`
        order, the swap table after the stack table.
    :rtype: list[tuple[str, list[PerfRow]]]
    """
    found: list[tuple[str, list[PerfRow]]] = []
    for group in PROBE_GROUPS:
        members = [r for r in latest.values() if r.summary.group == group]
        plain = [r for r in members if not is_swap_call(r)]
        swap = [r for r in members if is_swap_call(r)]
        if plain:
            found.append((group, sort_by_median(plain)))
        if swap:
            found.append((SWAP_TITLE, sort_by_name(swap)))
    return found


def is_swap_call(row: PerfRow) -> bool:
    """
    Say whether the row is the first or second call of a swap probe.

    :param PerfRow row: The row.
    :returns: True for a name such as `stack.swap.first`.
    :rtype: bool
    """
    name = row.summary.probe
    return SWAP_MARK in name and name.endswith(SWAP_SUFFIXES)


def sort_by_median(rows: list[PerfRow]) -> list[PerfRow]:
    """
    Order rows by median, largest first, ties by name.

    :param list[PerfRow] rows: The rows.
    :returns: The ordered rows.
    :rtype: list[PerfRow]
    """
    return sorted(rows, key=lambda r: (-r.summary.median_s, r.summary.probe))


def sort_by_name(rows: list[PerfRow]) -> list[PerfRow]:
    """
    Order rows by name, so a swap's first call comes before its second.

    :param list[PerfRow] rows: The rows.
    :returns: The ordered rows.
    :rtype: list[PerfRow]
    """
    return sorted(rows, key=lambda r: r.summary.probe)


def render_table(
    title: str,
    section: Sequence[PerfRow],
    reference: dict[ProbeKey, PerfRow],
) -> str:
    """
    Print one table with its heading.

    :param str title: The heading text.
    :param Sequence[PerfRow] section: The rows, already ordered.
    :param dict[tuple[str, str], PerfRow] reference: The baseline rows.
    :returns: Markdown with a heading and one line per row.
    :rtype: str
    """
    lines = [render_line(item, reference) for item in section]
    return f"## {title}\n\n{HEADER}" + "\n".join(lines) + "\n"


def render_line(item: PerfRow, reference: dict[ProbeKey, PerfRow]) -> str:
    """
    Print one table line.

    :param PerfRow item: The row.
    :param dict[tuple[str, str], PerfRow] reference: The baseline rows.
    :returns: The line, without a newline.
    :rtype: str
    """
    s = item.summary
    span = f"{s.min_s:.3f} to {s.max_s:.3f}"
    ratio = ratio_text(item, reference)
    label = probe_label(s.probe, s.median_s)
    return (
        f"| {label} | {s.n} | {s.median_s:.3f} | {span} "
        f"| {ratio} | {s.status} |"
    )


def probe_label(probe: str, median_s: float | None = None) -> str:
    """
    Name a probe with the unit of its figure when it is not plain seconds.

    The speed probe stores seconds per generated token, so a smaller
    figure is a faster model and ratios and ranges read like every other
    probe. The label says so and, given the median, adds the tokens per
    second that people expect.

    :param str probe: The probe name.
    :param float | None median_s: The median of the probe, or None.
    :returns: The name, followed for the speed probe by its unit, such as
        `stack.tokens_per_s (s per token, 40.0 tokens/s)`.
    :rtype: str
    """
    if probe != SPEED_PROBE.name:
        return probe
    if not median_s:
        return f"{probe} ({SECONDS_PER_TOKEN})"
    speed = f"{1 / median_s:.1f} tokens/s"
    return f"{probe} ({SECONDS_PER_TOKEN}, {speed})"


def ratio_text(item: PerfRow, reference: dict[ProbeKey, PerfRow]) -> str:
    """
    Write the median over the baseline median, or a dash.

    :param PerfRow item: The row.
    :param dict[tuple[str, str], PerfRow] reference: The baseline rows.
    :returns: Such as `1.50x`; `-` with no baseline or a zero baseline.
    :rtype: str
    """
    summary = item.summary
    base = reference.get((summary.group, summary.probe))
    if base is None or base.summary.median_s <= 0:
        return "-"
    return f"{summary.median_s / base.summary.median_s:.2f}x"
