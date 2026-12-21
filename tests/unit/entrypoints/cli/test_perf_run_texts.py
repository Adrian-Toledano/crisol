"""Tests for the exact words `crisol perf run` shows.

The tools are the hand-made fakes of `test_perf_run`; no test times a real
probe or touches a GPU. The file is ordered constants, then tests.
"""

from dataclasses import replace
from io import StringIO

import pytest
import typer
from rich.console import Console

from crisol.domain.perf import PROBE_GROUPS, PerfProbe
from crisol.entrypoints.cli import perf_run, tune_run
from tests.unit.entrypoints.cli.test_perf_run import (
    APPLY,
    DEEP,
    HELP,
    LOAD,
    UI,
    Calls,
    make_tools,
)

CPU_ONLY = "It does not use the GPU."
GPU_NEEDED = (
    "The GPU must be free: close games, video and other programs that "
    "use it, or the measurements are not valid."
)


def test_the_notice_of_a_plain_run_is_one_sentence_each() -> None:
    """
    :returns: None. A pass means the count, the length and the GPU line
        are written in that order, with and without a repeat count.
    :rtype: None
    """
    plain = perf_run.run_notice((HELP,), 4.0, None)
    assert plain == f"This will time 1 probes, about 4 minutes. {CPU_ONLY}"
    counted = perf_run.run_notice((HELP,), 4.0, 7)
    assert counted == (
        f"This will time 1 probes, 7 runs each, about 4 minutes. {CPU_ONLY}"
    )


def test_the_notice_of_a_gpu_run_says_the_gpu_must_be_free() -> None:
    """
    :returns: None. A pass means the whole warning follows the stack
        sentence of the stack group.
    :rtype: None
    """
    text = perf_run.run_notice((LOAD,), 1.0, None)
    assert text == (
        "This will time 1 probes, about 1 minute. "
        "The stack probes unload the loaded models first. "
        f"{GPU_NEEDED}"
    )


def test_the_stack_notice_lists_what_each_probe_does() -> None:
    """
    :returns: None. A pass means each sentence is written whole, in the
        order of the probes' effects, each followed by one space.
    :rtype: None
    """
    text = perf_run.stack_notice((DEEP, UI, APPLY, LOAD))
    assert text == (
        "The Crisol stack must be up (llama-swap running). "
        "`doctor --deep` loads a model (it uses the GPU). "
        "`ui start` starts and stops Crisol's own Open WebUI. "
        "`model apply` rewrites the config and restores it. "
        "The stack probes unload the loaded models first. "
    )
    assert perf_run.stack_notice((HELP,)) == ""


def test_a_short_estimate_says_less_than_a_minute() -> None:
    """
    :returns: None. A pass means the text is exactly that, with no number.
    :rtype: None
    """
    assert perf_run.length_text(0.2) == "less than a minute"


def test_the_error_texts_say_what_to_change(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means each refusal prints its whole sentence.
    :rtype: None
    """
    console = Console(file=StringIO())
    tools = make_tools(Calls())
    expected = {
        "tooling": (
            "error: the tooling group is timed by `make perf-tooling`, "
            "not by this command\n"
        ),
        "nope": (f"error: unknown group nope; use {PROBE_GROUPS}\n"),
    }
    for group, text in expected.items():
        with pytest.raises(typer.Exit):
            perf_run.run_command(console, tools, (group,), yes=True)
        assert capsys.readouterr().err == text
    with pytest.raises(typer.Exit):
        perf_run.run_command(console, tools, ("cli",), yes=True, repeats=0)
    assert capsys.readouterr().err == "error: --repeats must be 1 or greater\n"


def test_a_busy_gpu_error_names_the_reason_and_the_way_out(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means the whole sentence is printed.
    :rtype: None
    """
    tools = make_tools(Calls(), blocker="firefox holds it")
    console = Console(file=StringIO())
    with pytest.raises(typer.Exit):
        perf_run.run_command(console, tools, ("stack",), yes=True)
    assert capsys.readouterr().err == (
        "error: the GPU is not free (firefox holds it); close the "
        "programs that use it and run again, or run another group\n"
    )


def test_the_count_of_refused_probes_is_printed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means two refused probes are counted as 2.
    :rtype: None
    """
    tools = make_tools(
        Calls(), statuses={"cli.help": "refused", "stack.load": "refused"}
    )
    console = Console(file=StringIO())
    with pytest.raises(typer.Exit):
        perf_run.run_command(console, tools, ("cli", "stack"), yes=True)
    assert capsys.readouterr().err == (
        "error: 2 probes were refused, see above\n"
    )


def test_a_tool_error_is_printed_as_it_was_written(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    :param pytest.CaptureFixture[str] capsys: Captures standard error.
    :returns: None. A pass means the message of the error, nothing else.
    :rtype: None
    """

    def broken(groups: tuple[str, ...]) -> tuple[PerfProbe, ...]:
        del groups
        raise perf_run.PerfToolError("perf.csv is not readable")

    tools = replace(make_tools(Calls()), select=broken)
    with pytest.raises(typer.Exit):
        perf_run.run_command(Console(file=StringIO()), tools, ("cli",))
    assert capsys.readouterr().err == "error: perf.csv is not readable\n"


def test_nothing_selected_says_so_in_one_sentence() -> None:
    """
    :returns: None. A pass means the line is exactly that sentence.
    :rtype: None
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_run.run_command(console, make_tools(Calls()), ("memory",), yes=True)
    assert buffer.getvalue().strip() == (
        "no probe in these groups, nothing to run"
    )


def test_the_question_is_asked_unless_yes_is_given(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None. A pass means a call without `yes` asks, and a "no"
        runs nothing.
    :rtype: None
    """
    asked: list[str] = []

    def refuse(text: str, default: bool = False) -> bool:
        del default
        asked.append(text)
        return False

    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)
    monkeypatch.setattr(typer, "confirm", refuse)
    calls = Calls()
    console = Console(file=StringIO())
    perf_run.run_command(console, make_tools(calls), ("cli",))
    assert len(asked) == 1
    assert calls.runs == []


def test_the_repeat_count_is_in_the_notice_the_user_sees() -> None:
    """
    :returns: None. A pass means a run with `--repeats 7` says so before
        it starts.
    :rtype: None
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_run.run_command(
        console, make_tools(Calls()), ("cli",), yes=True, repeats=7
    )
    assert "1 probes, 7 runs each, about 4 minutes." in buffer.getvalue()
