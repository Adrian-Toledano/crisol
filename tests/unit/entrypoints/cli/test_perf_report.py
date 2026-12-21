"""Tests for `crisol perf report`, driven with hand-made fake tools.

No file is read and no time is measured: the tools return canned
summaries.

The file is ordered constants, classes, functions, then tests.
"""

from io import StringIO
from pathlib import Path

import pytest
import typer
from rich.console import Console

from crisol.domain.perf import PerfSummary
from crisol.entrypoints.cli import perf_report
from crisol.entrypoints.cli.perf_report import PerfReportTools
from crisol.entrypoints.cli.perf_run import PerfToolError

DOC = Path("docs/perf-baseline.md")


class Calls:
    """
    What the fake tools were asked.

    :ivar list[str | None] reads: The git shas asked for.
    :ivar int docs: How many times the baseline file was written.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.reads: list[str | None] = []
        self.docs = 0


def make_summary(
    probe: str,
    group: str,
    median: float,
    status: str = "ok",
    rss: float | None = None,
    vram: int | None = None,
) -> PerfSummary:
    """
    Build the summary of one probe.

    :param str probe: The probe name.
    :param str group: The group.
    :param float median: The median in seconds; the range is half to
        double of it.
    :param str status: How the probe ended.
    :param float | None rss: Peak memory in MiB.
    :param int | None vram: VRAM in MiB.
    :returns: The summary, n 5.
    :rtype: PerfSummary
    """
    return PerfSummary(
        probe,
        group,
        5,
        1,
        median / 2,
        median,
        median * 2,
        rss,
        vram,
        status,
    )


ROWS = (
    make_summary("cli.help", "cli", 0.5, rss=60.0),
    make_summary("cli.doctor", "cli", 2.0),
    make_summary("stack.load", "stack", 8.0, vram=4096),
)
BASELINE = (make_summary("cli.help", "cli", 0.25),)


def make_tools(
    calls: Calls,
    rows: tuple[PerfSummary, ...] = ROWS,
    baseline: tuple[PerfSummary, ...] = BASELINE,
) -> PerfReportTools:
    """
    Build tools that return canned rows.

    :param Calls calls: Collects what was asked.
    :param tuple[PerfSummary, ...] rows: What the plain read returns.
    :param tuple[PerfSummary, ...] baseline: What a read of "base"
        returns.
    :returns: The tools.
    :rtype: PerfReportTools
    """

    def read(sha: str | None) -> tuple[PerfSummary, ...]:
        calls.reads.append(sha)
        return baseline if sha == "base" else rows

    def write_doc() -> Path:
        calls.docs += 1
        return DOC

    return PerfReportTools(read, write_doc)


def report_it(
    tools: PerfReportTools,
    groups: tuple[str, ...] = (),
    sha: str | None = None,
    baseline: str | None = None,
    write_doc: bool = False,
) -> list[str]:
    """
    Run the command and return the lines it printed.

    :param PerfReportTools tools: The tools.
    :param tuple[str, ...] groups: The groups asked for.
    :param str | None sha: The `--sha` option.
    :param str | None baseline: The `--baseline` option.
    :param bool write_doc: The `--write-doc` switch.
    :returns: The console lines.
    :rtype: list[str]
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_report.report_command(
        console,
        tools,
        groups,
        sha=sha,
        baseline=baseline,
        write_doc=write_doc,
    )
    return buffer.getvalue().splitlines()


def test_one_table_per_group_sorted_by_median() -> None:
    """
    Check the layout of the report.

    :returns: None; a pass means each group has a heading, and inside a
        group the larger median comes first.
    :rtype: None
    """
    lines = report_it(make_tools(Calls()))
    heads = [i for i, line in enumerate(lines) if line in ("cli", "stack")]
    assert [lines[i] for i in heads] == ["cli", "stack"]
    doctor = next(i for i, line in enumerate(lines) if "cli.doctor" in line)
    helped = next(i for i, line in enumerate(lines) if "cli.help" in line)
    assert heads[0] < doctor < helped < heads[1]


def test_a_row_shows_the_range_and_the_memory() -> None:
    """
    Check the figures of one row.

    :returns: None; a pass means the row has n, min, median, max, memory
        and status, and a missing figure is a dash.
    :rtype: None
    """
    lines = report_it(make_tools(Calls()))
    help_row = next(line for line in lines if "cli.help" in line).split()
    assert help_row[:6] == ["cli.help", "5", "0.25", "0.5", "1", "60"]
    assert help_row[-3:] == ["-", "ok", "-"]
    load_row = next(line for line in lines if "stack.load" in line).split()
    assert "4096" in load_row


def test_the_groups_option_limits_the_report() -> None:
    """
    Check that `--group` hides the other groups.

    :returns: None; a pass means only the stack group is printed.
    :rtype: None
    """
    text = "\n".join(report_it(make_tools(Calls()), groups=("stack",)))
    assert "stack.load" in text
    assert "cli.help" not in text


def test_a_baseline_adds_the_ratio() -> None:
    """
    Check the ratio of the median to the baseline median.

    :returns: None; a pass means a probe in both runs shows its ratio and
        a probe only in the new run shows a dash.
    :rtype: None
    """
    calls = Calls()
    lines = report_it(make_tools(calls), baseline="base")
    assert next(line for line in lines if "cli.help" in line).endswith("x2.00")
    assert next(line for line in lines if "cli.doctor" in line).endswith("-")
    assert calls.reads == [None, "base"]


def test_the_sha_option_reaches_the_tools() -> None:
    """
    Check that `--sha` selects the run to print.

    :returns: None; a pass means the tools were asked for that sha.
    :rtype: None
    """
    calls = Calls()
    report_it(make_tools(calls), sha="abc1234")
    assert calls.reads == ["abc1234"]


def test_a_partial_probe_shows_its_status_and_n() -> None:
    """
    Check that a stopped run is not hidden.

    :returns: None; a pass means the row says partial and gives n.
    :rtype: None
    """
    rows = (make_summary("cli.help", "cli", 1.0, status="partial"),)
    lines = report_it(make_tools(Calls(), rows=rows))
    row = next(line for line in lines if "cli.help" in line).split()
    assert row[1] == "5"
    assert "partial" in row


def test_no_rows_says_how_to_make_some() -> None:
    """
    Check an empty perf.csv.

    :returns: None; a pass means a line names `crisol perf run`.
    :rtype: None
    """
    lines = report_it(make_tools(Calls(), rows=()))
    assert any("crisol perf run" in line for line in lines)


def test_the_report_never_judges() -> None:
    """
    Check the rule that reports give numbers, not verdicts.

    :returns: None; a pass means "slow" and "fast" are not in the text.
    :rtype: None
    """
    text = "\n".join(report_it(make_tools(Calls()), baseline="base"))
    assert "slow" not in text.lower()
    assert "fast" not in text.lower()


def test_the_doc_is_written_only_when_asked() -> None:
    """
    Check `--write-doc`.

    :returns: None; a pass means no file without the switch, one write
        with it, and the path is named.
    :rtype: None
    """
    calls = Calls()
    report_it(make_tools(calls))
    assert calls.docs == 0
    lines = report_it(make_tools(calls), write_doc=True)
    assert calls.docs == 1
    assert f"wrote {DOC}" in lines[-1]


def test_an_unknown_group_is_an_error() -> None:
    """
    Check that a name that is not a group stops the command.

    :returns: None; a pass means exit code 1 and nothing was read.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        report_it(make_tools(calls), groups=("nope",))
    assert raised.value.exit_code == 1
    assert calls.reads == []


def test_a_tool_error_is_a_short_message() -> None:
    """
    Check that a failing read ends with exit code 1.

    :returns: None; a pass means `PerfToolError` became `typer.Exit(1)`.
    :rtype: None
    """

    def broken(sha: str | None) -> tuple[PerfSummary, ...]:
        del sha
        raise PerfToolError("perf.csv is not readable")

    with pytest.raises(typer.Exit) as raised:
        report_it(PerfReportTools(broken, lambda: DOC))
    assert raised.value.exit_code == 1


def test_the_speed_row_shows_tokens_per_second() -> None:
    """
    :returns: None. A pass means a speed row stored as seconds per token
        also shows the tokens per second.
    :rtype: None
    """
    rows = (make_summary("stack.tokens_per_s", "stack", 0.025),)
    lines = report_it(make_tools(Calls(), rows=rows))
    assert any("40.0 tokens/s" in line for line in lines)


def test_the_table_has_exact_columns_and_a_blank_line_before_a_group() -> None:
    """
    :returns: None. A pass means the output is a blank line, the group
        name, then a header and a row padded one cell right and two
        left of each column, with the probe and status columns
        left-aligned and the figures right-aligned.
    :rtype: None
    """
    rows = (make_summary("cli.help", "cli", 0.5, rss=60.0),)
    lines = report_it(make_tools(Calls(), rows=rows))
    assert lines == [
        "",
        "cli",
        "probe      n   min s   median s   max s   rss MiB   vram MiB"
        "   status   vs baseline",
        "cli.help   5    0.25        0.5       1        60          -"
        "   ok                 -",
    ]


def test_no_rows_message_is_exact() -> None:
    """
    :returns: None. A pass means the empty report is one fixed line.
    :rtype: None
    """
    lines = report_it(make_tools(Calls(), rows=()))
    assert lines == ["no rows to show; run `crisol perf run` first"]


def test_the_doc_is_not_written_by_default() -> None:
    """
    :returns: None. A pass means calling the command with no `write_doc`
        argument never writes the baseline file.
    :rtype: None
    """
    calls = Calls()
    console = Console(file=StringIO(), width=200, highlight=False)
    perf_report.report_command(console, make_tools(calls))
    assert calls.docs == 0


def test_an_unknown_group_error_names_the_group_and_the_choices(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means the message names the bad group and
        the valid ones.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        report_it(make_tools(Calls()), groups=("nope",))
    error = capsys.readouterr().err
    assert error.startswith("error: unknown group nope; use ('cli'")


def test_a_tool_error_message_is_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means the tool's own message reaches stderr.
    :rtype: None
    """

    def broken(sha: str | None) -> tuple[PerfSummary, ...]:
        del sha
        raise PerfToolError("perf.csv is not readable")

    with pytest.raises(typer.Exit):
        report_it(PerfReportTools(broken, lambda: DOC))
    assert capsys.readouterr().err == "error: perf.csv is not readable\n"
