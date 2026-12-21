"""Tests for the slowest-tests probe and the durations parser.

The runner is scripted, so no test starts pytest.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Sequence

import pytest

from crisol.application.perf.profile import (
    OutputResult,
    parse_durations,
    probe_durations,
)

SAMPLE = """\
....                                                                     [100%]
============================ slowest 3 durations ============================
2.50s call     tests/unit/test_a.py::test_slow
0.75s setup    tests/unit/test_b.py::TestB::test_param[x, y]
0.10s teardown tests/unit/test_c.py::test_c

(5 durations < 0.005s hidden.  Use -vv to show these durations.)
================= 4552 passed, 55 deselected in 32.78s =====================
"""
COMMAND = ("uv", "run", "pytest", "--durations=20")


class ScriptedRunner:
    """
    A runner that returns one fixed result and records the command.

    :ivar OutputResult result: What every run returns.
    :ivar list[tuple[str, ...]] commands: The commands run.
    """

    def __init__(self, result: OutputResult) -> None:
        """
        Store the result.

        :param OutputResult result: What every run returns.
        :returns: Nothing.
        :rtype: None
        """
        self.result = result
        self.commands: list[tuple[str, ...]] = []

    def run(self, command: Sequence[str]) -> OutputResult:
        """
        Record the command and return the scripted result.

        :param Sequence[str] command: The command line.
        :returns: The scripted result.
        :rtype: OutputResult
        """
        self.commands.append(tuple(command))
        return self.result


def test_parse_reads_each_slow_test() -> None:
    """
    Every durations line becomes a record, in file order.

    :returns: None. A pass means three records with seconds, phase and id.
    :rtype: None
    """
    report = parse_durations(SAMPLE)
    assert [(t.seconds, t.phase) for t in report.tests] == [
        (2.5, "call"),
        (0.75, "setup"),
        (0.1, "teardown"),
    ]
    assert report.tests[1].test_id.endswith("test_param[x, y]")


def test_parse_reads_the_suite_total_and_the_pass_count() -> None:
    """
    The last summary line gives the suite time and the number passed.

    :returns: None. A pass means 32.78 seconds and 4552 passed.
    :rtype: None
    """
    report = parse_durations(SAMPLE)
    assert report.total_s == 32.78
    assert report.passed == 4552


def test_parse_reads_a_quiet_summary_without_equals() -> None:
    """
    The `-q` summary has no decoration and still parses.

    :returns: None. A pass means 0.02 seconds and 1 passed.
    :rtype: None
    """
    report = parse_durations("0.02s call     t.py::t\n\n1 passed in 0.02s\n")
    assert (report.total_s, report.passed) == (0.02, 1)


def test_parse_without_a_summary_is_an_error() -> None:
    """
    Text with no summary line cannot give a suite total.

    :returns: None. A pass means a ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="summary"):
        parse_durations("0.50s call     t.py::t\n")


def test_probe_gives_a_suite_row_and_one_row_per_slow_test() -> None:
    """
    The suite total and each slow test become tooling summaries.

    :returns: None. A pass means 1 + 3 rows, all in group tooling.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(0, SAMPLE))
    rows = probe_durations(runner, COMMAND, "fast")
    assert len(rows) == 4
    assert {row.group for row in rows} == {"tooling"}
    assert rows[0].probe == "tooling.suite.fast"
    assert rows[0].median_s == 32.78


def test_probe_names_slow_tests_by_phase_and_id() -> None:
    """
    A slow test row is named so setup and call time are told apart.

    :returns: None. A pass means the first test row name and its time.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(0, SAMPLE))
    rows = probe_durations(runner, COMMAND, "fast")
    assert rows[1].probe == "tooling.test.call.tests/unit/test_a.py::test_slow"
    assert rows[1].median_s == 2.5


def test_probe_runs_the_given_command_once() -> None:
    """
    The command is run exactly as given, once.

    :returns: None. A pass means one command equal to the input.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(0, SAMPLE))
    probe_durations(runner, COMMAND, "fast")
    assert runner.commands == [COMMAND]


def test_probe_marks_a_failing_suite_partial() -> None:
    """
    A non-zero exit still reports what was measured, flagged partial.

    :returns: None. A pass means every row is partial with a note.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(1, SAMPLE))
    rows = probe_durations(runner, COMMAND, "fast")
    assert {row.status for row in rows} == {"partial"}
    assert "exit code 1" in rows[0].note


def test_probe_with_unreadable_output_is_one_failed_row() -> None:
    """
    Output that cannot be parsed gives one failed suite row.

    :returns: None. A pass means one failed row with zero times.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(2, "boom"))
    rows = probe_durations(runner, COMMAND, "fast")
    assert [r.status for r in rows] == ["failed"]
    assert rows[0].probe == "tooling.suite.fast"
    assert rows[0].median_s == 0.0


@pytest.mark.parametrize("code", [1, 2, 124])
def test_probe_marks_any_non_zero_exit_partial(code: int) -> None:
    """
    Every non-zero exit code, such as 2 (interrupted) or 124 (timeout),
    is partial and names the code.

    :param int code: The exit code of the scripted pytest.
    :returns: None. A pass means status partial and the code in the note.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(code, SAMPLE))
    rows = probe_durations(runner, COMMAND, "fast")
    assert {row.status for row in rows} == {"partial"}
    assert rows[0].note == f"exit code {code}"


def test_a_clean_run_is_ok_with_the_pass_count() -> None:
    """
    A zero exit is ok and the note counts the passed tests.

    :returns: None. A pass means every row is ok and the note says 4552.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(0, SAMPLE))
    rows = probe_durations(runner, COMMAND, "fast")
    assert {row.status for row in rows} == {"ok"}
    assert rows[0].note == "4552 passed"


def test_the_last_summary_line_is_the_one_read() -> None:
    """
    Two summary lines (a rerun) give the last one.

    :returns: None. A pass means 2.00 s and 2 passed, not the first.
    :rtype: None
    """
    text = "= 1 passed in 1.00s =\n= 2 passed in 2.00s =\n"
    report = parse_durations(text)
    assert (report.total_s, report.passed) == (2.0, 2)


def test_a_duration_line_is_not_taken_for_a_summary() -> None:
    """
    A duration line that ends like a summary is skipped when searching.

    :returns: None. A pass means the summary above it is read.
    :rtype: None
    """
    text = "= 3 passed in 4.00s =\n9.00s call     tests/a.py::t in 5s\n"
    report = parse_durations(text)
    assert (report.total_s, report.passed) == (4.0, 3)
    assert [t.seconds for t in report.tests] == [9.0]


def test_a_duration_line_alone_is_not_a_summary() -> None:
    """
    Output with only a summary-like duration line has no summary.

    :returns: None. A pass means ValueError about the summary line.
    :rtype: None
    """
    with pytest.raises(ValueError, match="summary"):
        parse_durations("9.00s call     tests/a.py::t in 5s\n")


def test_duration_lines_are_stripped_of_the_space_around_them() -> None:
    """
    An indented or padded duration line still parses.

    :returns: None. A pass means the test id has no outer space and keeps
        the space inside it.
    :rtype: None
    """
    text = "   1.50s call     tests/a.py::t[x, y]   \n= 1 passed in 2s =\n"
    report = parse_durations(text)
    assert [t.test_id for t in report.tests] == ["tests/a.py::t[x, y]"]


def test_every_probe_row_is_one_measured_run() -> None:
    """
    Each row counts one run with no warmup, and slow tests carry no note.

    :returns: None. A pass means n 1, warmup 0 on every row and an empty
        note on the slow test rows.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(0, SAMPLE))
    rows = probe_durations(runner, COMMAND, "fast")
    assert {(row.n, row.warmup) for row in rows} == {(1, 0)}
    assert {row.note for row in rows[1:]} == {""}


def test_unreadable_output_gives_the_parse_error_as_the_note() -> None:
    """
    The failed row says why the output could not be read.

    :returns: None. A pass means the note is the parser's error text.
    :rtype: None
    """
    runner = ScriptedRunner(OutputResult(2, "boom"))
    (row,) = probe_durations(runner, COMMAND, "fast")
    assert row.note == "no pytest summary line found"


def test_a_summary_without_passed_tests_counts_zero() -> None:
    """
    A run where nothing passed has a pass count of zero.

    :returns: None. A pass means the count is 0 and the seconds are read.
    :rtype: None
    """
    report = parse_durations("= 2 failed in 3.00s =\n")
    assert (report.total_s, report.passed) == (3.0, 0)
