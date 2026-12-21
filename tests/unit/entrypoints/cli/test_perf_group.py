"""Tests for the `crisol perf` group: options reach the right command.

The tools are fakes that record what they were asked, so nothing is
measured and nothing touches a GPU, a port or the user's folders. The
file is ordered constants, classes, functions, then tests.
"""

import io
import os
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.perf.profile_csv import ProfileCsvRow
from crisol.config.settings import ConfigError
from crisol.domain.perf import FunctionProfile, PerfProbe, PerfSummary
from crisol.entrypoints.cli import main, perf
from crisol.entrypoints.cli.main import app
from crisol.entrypoints.cli.perf_compare import PerfCompareTools, ProbeChange
from crisol.entrypoints.cli.perf_profile import (
    PerfProfileReportTools,
    PerfProfileTools,
    ProfiledCommand,
)
from crisol.entrypoints.cli.perf_report import PerfReportTools
from crisol.entrypoints.cli.perf_run import PerfRunTools
from crisol.entrypoints.cli.perf_tools import PerfTools

RUNNER = CliRunner()
HELP = PerfProbe("cli.help", "cli", needs_gpu=False)
SUMMARY = PerfSummary("cli.help", "cli", 3, 1, 1.0, 2.0, 3.0)
FUNCTION = FunctionProfile("mod.py", "work", 1, 4, 0.5, 0.75)


class Calls:
    """
    What the fake tools were asked.

    :ivar list[tuple[str, ...]] selections: The group selections.
    :ivar list[int | None] repeats: The repeat count of each probe run.
    :ivar list[str | None] reads: The git shas asked for a report.
    :ivar list[tuple[str, str]] compares: The shas compared.
    :ivar list[str] profiled: The commands profiled.
    :ivar list[str | None] profile_reads: The shas of stored profiles.
    :ivar int docs: How often the baseline document was written.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.selections: list[tuple[str, ...]] = []
        self.repeats: list[int | None] = []
        self.reads: list[str | None] = []
        self.compares: list[tuple[str, str]] = []
        self.profiled: list[str] = []
        self.profile_reads: list[str | None] = []
        self.docs = 0


def make_tools(calls: Calls) -> PerfTools:
    """
    Build the bundle of recording tools.

    :param Calls calls: Collects what was asked.
    :returns: The tools.
    :rtype: PerfTools
    """
    return PerfTools(
        run=make_run_tools(calls),
        report=make_report_tools(calls),
        compare=make_compare_tools(calls),
        profile=make_profile_tools(calls),
        profile_report=make_profile_report_tools(calls),
    )


def make_run_tools(calls: Calls) -> PerfRunTools:
    """
    Build the `perf run` tools.

    :param Calls calls: Collects what was asked.
    :returns: The tools.
    :rtype: PerfRunTools
    """

    def select(groups: tuple[str, ...]) -> tuple[PerfProbe, ...]:
        calls.selections.append(groups)
        return (HELP,)

    def estimate(probes: Sequence[PerfProbe], repeats: int | None) -> float:
        del probes, repeats
        return 1.0

    def run_probe(probe: PerfProbe, repeats: int | None) -> PerfSummary:
        del probe
        calls.repeats.append(repeats)
        return SUMMARY

    def save(summary: PerfSummary) -> None:
        del summary

    return PerfRunTools(select, estimate, lambda: None, run_probe, save)


def make_report_tools(calls: Calls) -> PerfReportTools:
    """
    Build the `perf report` tools.

    :param Calls calls: Collects what was asked.
    :returns: The tools.
    :rtype: PerfReportTools
    """

    def read(sha: str | None) -> tuple[PerfSummary, ...]:
        calls.reads.append(sha)
        return (SUMMARY,)

    def write_doc() -> Path:
        calls.docs += 1
        return Path("docs/perf-baseline.md")

    return PerfReportTools(read, write_doc)


def make_compare_tools(calls: Calls) -> PerfCompareTools:
    """
    Build the `perf compare` tools.

    :param Calls calls: Collects what was asked.
    :returns: The tools.
    :rtype: PerfCompareTools
    """

    def compare(before: str, after: str) -> tuple[ProbeChange, ...]:
        calls.compares.append((before, after))
        return (ProbeChange("cli.help", "cli", SUMMARY, SUMMARY, False),)

    return PerfCompareTools(compare)


def make_profile_tools(calls: Calls) -> PerfProfileTools:
    """
    Build the `perf profile` tools.

    :param Calls calls: Collects what was asked.
    :returns: The tools.
    :rtype: PerfProfileTools
    """

    def run(command: ProfiledCommand) -> tuple[FunctionProfile, ...]:
        calls.profiled.append(command.name)
        return (FUNCTION,)

    def overhead(command: ProfiledCommand) -> float:
        del command
        return 1.5

    def save(*arguments: object) -> None:
        del arguments

    return PerfProfileTools(run, overhead, save)


def make_profile_report_tools(calls: Calls) -> PerfProfileReportTools:
    """
    Build the `perf report --profile` tools.

    :param Calls calls: Collects what was asked.
    :returns: The tools.
    :rtype: PerfProfileReportTools
    """

    def read(sha: str | None) -> tuple[ProfileCsvRow, ...]:
        calls.profile_reads.append(sha)
        return (ProfileCsvRow(FUNCTION, "help", overhead_factor=1.5),)

    return PerfProfileReportTools(read)


def invoke(
    monkeypatch: pytest.MonkeyPatch, calls: Calls, *arguments: str
) -> tuple[int, str]:
    """
    Run `crisol perf ...` against recording tools.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Calls calls: Collects what was asked.
    :param str arguments: The words after `crisol perf`.
    :returns: The exit code and the output.
    :rtype: tuple[int, str]
    """
    monkeypatch.setattr(perf, "load_tools", lambda: make_tools(calls))
    result = RUNNER.invoke(app, ["perf", *arguments])
    return result.exit_code, result.output


def test_the_group_is_registered_with_its_four_commands() -> None:
    """
    :returns: None. A pass means the root help lists `perf` and the group
        help lists run, report, compare and profile.
    :rtype: None
    """
    assert "perf" in RUNNER.invoke(app, ["--help"]).output
    output = RUNNER.invoke(app, ["perf", "--help"]).output
    for command in ("run", "report", "compare", "profile"):
        assert command in output


def test_run_passes_every_group_and_the_repeat_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means two `--group` options reach the tools as
        a tuple, and `--repeats` reaches each probe.
    :rtype: None
    """
    calls = Calls()
    code, _ = invoke(
        monkeypatch,
        calls,
        "run",
        "--group",
        "cli",
        "--group",
        "memory",
        "--repeats",
        "5",
        "--yes",
    )
    assert code == 0
    assert calls.selections == [("cli", "memory")]
    assert calls.repeats == [5]


def test_run_without_yes_and_without_a_terminal_asks_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means no `--yes` and no terminal is a refusal
        and nothing was timed.
    :rtype: None
    """
    calls = Calls()
    code, output = invoke(monkeypatch, calls, "run")
    assert code == 1
    assert "--yes" in output
    assert calls.repeats == []


def test_run_defaults_to_the_probes_that_need_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means no `--group` asks for the default probes.
    :rtype: None
    """
    calls = Calls()
    invoke(monkeypatch, calls, "run", "--yes")
    assert calls.selections == [()]


def test_report_options_reach_the_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `--sha`, `--baseline` and `--write-doc`
        reach the tools and the written path is printed.
    :rtype: None
    """
    calls = Calls()
    code, output = invoke(
        monkeypatch,
        calls,
        "report",
        "--sha",
        "abc",
        "--baseline",
        "def",
        "--write-doc",
    )
    assert code == 0
    assert calls.reads == ["abc", "def"]
    assert calls.docs == 1
    assert "perf-baseline.md" in output


def test_report_with_profile_shows_the_stored_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `--profile` reads the profile rows (with
        the sha) and not the timing rows.
    :rtype: None
    """
    calls = Calls()
    code, output = invoke(
        monkeypatch, calls, "report", "--profile", "--sha", "abc"
    )
    assert code == 0
    assert calls.profile_reads == ["abc"]
    assert calls.reads == []
    assert "work" in output


def test_compare_passes_the_two_shas(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the two arguments reach the tools in
        order.
    :rtype: None
    """
    calls = Calls()
    code, _ = invoke(monkeypatch, calls, "compare", "aaa", "bbb")
    assert code == 0
    assert calls.compares == [("aaa", "bbb")]


def test_profile_runs_the_named_commands(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the names given reach the tools, a name
        with a space as one word, and none means every command.
    :rtype: None
    """
    calls = Calls()
    invoke(monkeypatch, calls, "profile", "help", "tune plan")
    assert calls.profiled == ["help", "tune plan"]
    every = Calls()
    invoke(monkeypatch, every, "profile")
    assert len(every.profiled) > 2


def test_a_settings_problem_is_a_short_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means invalid settings end with exit code 1
        and the message, not a traceback.
    :rtype: None
    """

    def broken() -> object:
        raise ConfigError("bad settings file")

    monkeypatch.setattr(perf, "load_settings", broken)
    result = RUNNER.invoke(app, ["perf", "report"])
    assert result.exit_code == 1
    assert "bad settings file" in result.output


def test_the_in_process_entry_sets_the_environment_only_while_it_runs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: None. A pass means the command ran with the value set, it
        ended as the command line does (an exit), the value is gone
        after, and nothing was printed.
    :rtype: None
    """
    name = "CRISOL_PERF_ENTRY_TEST"
    assert name not in os.environ
    with pytest.raises(SystemExit):
        perf.run_in_process(["--help"], {name: "1"})
    assert name not in os.environ
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_the_in_process_entry_restores_a_value_it_replaced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means a variable that already had a value has
        it back after the run.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PERF_ENTRY_TEST", "before")
    with pytest.raises(SystemExit):
        perf.run_in_process(["--help"], {"CRISOL_PERF_ENTRY_TEST": "during"})
    assert os.environ["CRISOL_PERF_ENTRY_TEST"] == "before"


def test_the_in_process_entry_calls_the_app_by_name_with_the_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the app got the argument list and the
        program name `crisol`, and while it ran both output streams were
        one text buffer that keeps what was printed.
    :rtype: None
    """
    seen: list[tuple[object, object, object, object]] = []

    def fake_app(*, args: object = None, prog_name: object = None) -> None:
        print("noise")
        seen.append((args, prog_name, sys.stdout, sys.stderr))

    monkeypatch.setattr(main, "app", fake_app)
    perf.run_in_process(("tune", "plan"), {})
    ((args, prog_name, out, err),) = seen
    assert args == ["tune", "plan"]
    assert prog_name == "crisol"
    assert isinstance(out, io.StringIO)
    assert err is out
    assert out.getvalue() == "noise\n"
