"""Tests for the perf tools bundle built from the parts.

The parts are fakes with every file under `tmp_path`. The file is
ordered constants, functions, then tests.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from crisol.domain.perf import PerfSummary
from crisol.entrypoints.cli.perf_profile import PROFILED_COMMANDS
from crisol.entrypoints.cli.perf_run import PerfToolError
from crisol.entrypoints.cli.perf_tools import (
    PerfTools,
    assemble_perf_tools,
    guarded,
)
from tests.unit.application.perf.perf_support import make_rig


def tools_for(folder: Path, sha: str = "abc1234") -> PerfTools:
    """
    Build the bundle over fakes that record the given commit.

    :param Path folder: Where the files live.
    :param str sha: The git sha written on the rows.
    :returns: The bundle.
    :rtype: PerfTools
    """
    parts = make_rig(folder).parts
    facts = replace(parts.facts, git_sha=lambda: sha)
    return assemble_perf_tools(replace(parts, facts=facts))


def spread(probe: str, median: float) -> PerfSummary:
    """
    Build a three-run cli summary with a narrow range.

    :param str probe: The probe name.
    :param float median: The time in seconds.
    :returns: The summary.
    :rtype: PerfSummary
    """
    return PerfSummary(probe, "cli", 3, 0, median * 0.9, median, median * 1.1)


def one(probe: str, median: float) -> PerfSummary:
    """
    Build a one-run cli summary.

    :param str probe: The probe name.
    :param float median: The time in seconds.
    :returns: The summary.
    :rtype: PerfSummary
    """
    return PerfSummary(probe, "cli", 1, 0, median, median, median)


def test_select_gives_the_probes_of_the_groups(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the cli group's probes come back, none
        of which needs the GPU.
    :rtype: None
    """
    probes = tools_for(tmp_path).run.select(())
    assert probes
    assert not any(p.needs_gpu for p in probes)


def test_run_probe_then_save_then_report_reads_it_back(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a probe that ran and was saved is the
        row the report tool reads for the latest run.
    :rtype: None
    """
    tools = tools_for(tmp_path)
    (probe,) = [p for p in tools.run.select(()) if p.name == "cli.help"]
    summary = tools.run.run_probe(probe, 2)
    tools.run.save(summary)
    assert [s.probe for s in tools.report.read(None)] == ["cli.help"]


def test_the_swap_second_row_comes_from_the_same_run(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means running the stack probes in order gives
        every row once, the second swap call after the first.
    :rtype: None
    """
    tools = tools_for(tmp_path)
    probes = tools.run.select(("stack",))
    names = [tools.run.run_probe(p, 1).probe for p in probes]
    assert names == [p.name for p in probes]


def test_compare_marks_a_change_the_way_the_cli_expects(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means non-overlapping ranges are `changed`,
        overlapping ones are not, and a probe in one run only keeps its
        other side empty.
    :rtype: None
    """
    folder = tmp_path
    for sha, slow in (("aaa1", 0.5), ("bbb2", 2.0)):
        tools = tools_for(folder, sha)
        tools.run.save(spread("cli.help", slow))
        tools.run.save(spread("cli.same", 1.0))
        tools.run.save(one("cli.once", slow))
    only_b = tools_for(folder, "bbb2")
    only_b.run.save(spread("cli.new", 1.0))
    changes = {c.probe: c for c in only_b.compare.compare("aaa", "bbb")}
    assert changes["cli.help"].changed
    assert not changes["cli.same"].changed
    assert changes["cli.once"].comparable is False
    assert not changes["cli.once"].changed
    assert changes["cli.help"].comparable
    assert changes["cli.new"].before is None
    assert changes["cli.help"].before is not None
    assert changes["cli.help"].before.median_s == 0.5
    assert changes["cli.help"].after is not None
    assert changes["cli.help"].after.median_s == 2.0
    assert changes["cli.new"].after is not None
    assert changes["cli.help"].group == "cli"


def test_write_doc_returns_the_path(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means the baseline file is written under the
        parts' docs folder.
    :rtype: None
    """
    tools = tools_for(tmp_path)
    tools.run.save(one("cli.help", 0.5))
    assert tools.report.write_doc() == tmp_path / "docs" / "perf-baseline.md"


def test_a_problem_becomes_a_perf_tool_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means a CSV with a header nobody knows, and a
        baseline with no rows, are `PerfToolError` with a message, so
        the command prints a line and not a traceback.
    :rtype: None
    """
    tools = tools_for(tmp_path)
    csv_path = tmp_path / "perf" / "perf.csv"
    csv_path.parent.mkdir()
    csv_path.write_text("not,a,perf,header\n1,2,3,4\n")
    with pytest.raises(PerfToolError, match=r"perf\.csv"):
        tools.report.read(None)
    empty = tools_for(tmp_path / "other")
    with pytest.raises(PerfToolError, match="perf run"):
        empty.report.write_doc()


def test_a_profile_is_saved_and_shown_by_the_report_tool(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means profiling the help command, saving it
        and reading it by commit gives its functions with the factor.
    :rtype: None
    """
    tools = tools_for(tmp_path)
    command = PROFILED_COMMANDS[0]
    functions = tools.profile.run(command)
    tools.profile.save(command.name, functions, 1.5)
    rows = tools.profile_report.read("abc1234")
    assert len(rows) == len(functions)
    assert {row.overhead_factor for row in rows} == {1.5}


def test_a_missing_fixture_is_a_perf_tool_error(tmp_path: Path) -> None:
    """
    :param Path tmp_path: A scratch folder.
    :returns: None. A pass means profiling a command whose recorded input
        is missing ends as a `PerfToolError`.
    :rtype: None
    """
    tools = tools_for(tmp_path)
    (command,) = [c for c in PROFILED_COMMANDS if c.name == "bench report"]
    with pytest.raises(PerfToolError, match="repository"):
        tools.profile.run(command)


def test_a_guarded_call_gets_its_positional_and_keyword_arguments() -> None:
    """
    :returns: None. A pass means the wrapper hands on every argument it
        was given, by position and by name, and returns the result.
    :rtype: None
    """

    def add(first: int, second: int, *, scale: int = 1) -> int:
        return (first + second) * scale

    assert guarded(add)(1, 2, scale=10) == 30
