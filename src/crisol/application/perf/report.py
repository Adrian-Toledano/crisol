"""The performance report: one table per group.

Pure functions over `PerfRow` tuples: no file, no clock. A table lists
the median, the range and n of each probe, and the ratio to a baseline
when one is given. The report gives numbers and never judges them.

The swap probe is written as two rows, `<name>.first` and
`<name>.second` (the first call after a swap differs from the second,
spike P1), and the report shows them in their own table, never pooled.

The file is ordered constants, then functions.
"""

from collections.abc import Sequence

from crisol.application.perf.perf_csv import PerfRow
from crisol.domain.perf import PROBE_GROUPS

NO_ROWS = "No measurements.\n"
SWAP_MARK = ".swap."
SWAP_SUFFIXES = (".first", ".second")
SWAP_TITLE = "stack, swap first and second call"
HEADER = (
    "| probe | n | median (s) | range (s) | ratio to baseline | status |\n"
    "|---|---|---|---|---|---|\n"
)

ProbeKey = tuple[str, str]


def render_report(
    rows: Sequence[PerfRow],
    baseline: Sequence[PerfRow] = (),
) -> str:
    """
    Print one table per group, largest median first.

    A probe that appears more than once is shown by its last row.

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


def latest_rows(rows: Sequence[PerfRow]) -> dict[ProbeKey, PerfRow]:
    """
    Keep the last row of each probe, in file order.

    :param Sequence[PerfRow] rows: The rows.
    :returns: The rows by (group, probe).
    :rtype: dict[tuple[str, str], PerfRow]
    """
    latest: dict[ProbeKey, PerfRow] = {}
    for item in rows:
        summary = item.summary
        latest[(summary.group, summary.probe)] = item
    return latest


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
    return (
        f"| {s.probe} | {s.n} | {s.median_s:.3f} | {span} "
        f"| {ratio} | {s.status} |"
    )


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
