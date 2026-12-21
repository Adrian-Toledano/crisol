"""Tests for `crisol perf run`, driven with hand-made fake perf tools.

No test measures real time or touches a GPU: the tools are plain
functions that return canned probes and summaries.

The file is ordered constants, classes, functions, then tests.
"""

from collections.abc import Sequence
from dataclasses import replace
from io import StringIO

import pytest
import typer
from rich.console import Console

from crisol.domain.perf import PerfProbe, PerfSummary
from crisol.entrypoints.cli import perf_run, tune_run
from crisol.entrypoints.cli.perf_run import PerfRunTools, PerfToolError

HELP = PerfProbe("cli.help", "cli", needs_gpu=False)
DEEP = PerfProbe("cli.doctor_deep", "cli", True, needs_stack=True)
UI = PerfProbe("cli.ui_start", "cli", False, needs_stack=True)
APPLY = PerfProbe("cli.model_apply", "cli", False, needs_stack=True)
LOAD = PerfProbe("stack.load", "stack", needs_gpu=True)
PROBES = {"cli": (HELP,), "memory": (), "stack": (LOAD,)}
MIXED = ("cli", "stack")


class Calls:
    """
    What the fake tools were asked.

    :ivar list[tuple[str, ...]] selections: The group selections.
    :ivar list[tuple[str, int | None]] runs: The probes run, with repeats.
    :ivar list[str] saved: The probe names appended to the CSV.
    :ivar list[str] questions: The questions asked of the user.
    :ivar list[int | None] estimates: The repeats given to the estimate.
    """

    def __init__(self) -> None:
        """
        Start with nothing asked.

        :returns: Nothing.
        :rtype: None
        """
        self.selections: list[tuple[str, ...]] = []
        self.runs: list[tuple[str, int | None]] = []
        self.saved: list[str] = []
        self.questions: list[str] = []
        self.estimates: list[int | None] = []


def make_summary(probe: PerfProbe, status: str = "ok") -> PerfSummary:
    """
    Build the summary of one probe.

    :param PerfProbe probe: The probe.
    :param str status: How the probe ended.
    :returns: A summary of 3 runs, 1 to 3 seconds.
    :rtype: PerfSummary
    """
    note = "other programs hold GPU memory" if status == "refused" else ""
    return PerfSummary(
        probe.name, probe.group, 3, 1, 1.0, 2.0, 3.0, None, None, status, note
    )


def make_tools(
    calls: Calls,
    blocker: str | None = None,
    statuses: dict[str, str] | None = None,
) -> PerfRunTools:
    """
    Build tools whose answers are scripted.

    :param Calls calls: Collects what was asked.
    :param str | None blocker: The reason the GPU is not free, or None.
    :param dict[str, str] | None statuses: Status per probe name; the
        default is "ok".
    :returns: The tools.
    :rtype: PerfRunTools
    """
    scripted = statuses or {}

    def select(groups: tuple[str, ...]) -> tuple[PerfProbe, ...]:
        calls.selections.append(groups)
        return tuple(p for group in groups or ("cli",) for p in PROBES[group])

    def estimate(probes: Sequence[PerfProbe], repeats: int | None) -> float:
        calls.estimates.append(repeats)
        return 4.0 * len(probes)

    def run(probe: PerfProbe, repeats: int | None) -> PerfSummary:
        calls.runs.append((probe.name, repeats))
        return make_summary(probe, scripted.get(probe.name, "ok"))

    def save(summary: PerfSummary) -> None:
        calls.saved.append(summary.probe)

    return PerfRunTools(select, estimate, lambda: blocker, run, save)


def say_no(text: str, default: bool = False) -> bool:
    """
    Answer "no" to every question.

    :param str text: The question.
    :param bool default: The default answer.
    :returns: False.
    :rtype: bool
    """
    del text, default
    return False


def run_it(
    tools: PerfRunTools,
    groups: tuple[str, ...] = ("cli",),
    yes: bool = False,
    repeats: int | None = None,
) -> str:
    """
    Run the command and return what it printed.

    :param PerfRunTools tools: The tools.
    :param tuple[str, ...] groups: The groups asked for.
    :param bool yes: The `--yes` switch.
    :param int | None repeats: The `--repeats` option.
    :returns: The console text.
    :rtype: str
    """
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    perf_run.run_command(console, tools, groups, yes=yes, repeats=repeats)
    return buffer.getvalue()


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> Calls:
    """
    Make standard input a terminal whose user answers yes.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: Where the questions are recorded.
    :rtype: Calls
    """
    calls = Calls()
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)

    def answer(text: str, default: bool = False) -> bool:
        del default
        calls.questions.append(text)
        return True

    monkeypatch.setattr(typer, "confirm", answer)
    return calls


def test_asks_first_with_length(terminal: Calls) -> None:
    """
    Check the notice before the question.

    :param Calls terminal: The recorded questions.
    :returns: None; a pass means the text gives the probe count and the
        minutes, one question was asked and the probe ran after it.
    :rtype: None
    """
    calls = Calls()
    text = run_it(make_tools(calls))
    assert "1 probe," in text
    assert "about 4 minutes" in text
    assert len(terminal.questions) == 1
    assert calls.runs == [("cli.help", None)]


@pytest.mark.usefixtures("terminal")
def test_a_cpu_run_says_the_gpu_is_not_used() -> None:
    """
    Check the notice of a run without a GPU probe.

    :returns: None; a pass means it says the GPU is not used and does not
        say it must be free.
    :rtype: None
    """
    text = run_it(make_tools(Calls()))
    assert "does not use the GPU" in text
    assert "must be free" not in text


@pytest.mark.usefixtures("terminal")
def test_a_gpu_run_says_the_gpu_must_be_free() -> None:
    """
    Check the notice of a run with a GPU probe.

    :returns: None; a pass means it says the GPU must be free.
    :rtype: None
    """
    text = run_it(make_tools(Calls()), groups=("stack",))
    assert "GPU must be free" in text


@pytest.mark.usefixtures("terminal")
def test_a_stack_probe_notice_names_what_it_does_to_the_stack() -> None:
    """
    Check the notice of a run with probes that touch the stack.

    :returns: None; a pass means it says the stack must be up, that
        `doctor --deep` loads a model, that `ui start` starts and stops
        Crisol's own Open WebUI and that `model apply` rewrites the
        config and restores it.
    :rtype: None
    """
    PROBES["cli"] = (HELP, DEEP, UI, APPLY)
    try:
        text = run_it(make_tools(Calls()))
    finally:
        PROBES["cli"] = (HELP,)
    assert "stack must be up" in text
    assert "doctor --deep" in text
    assert "loads a model" in text
    assert "ui start" in text
    assert "model apply" in text
    assert "restores" in text
    assert "GPU must be free" in text


@pytest.mark.usefixtures("terminal")
def test_a_plain_run_does_not_mention_the_stack() -> None:
    """
    Check that the default notice has nothing about the stack.

    :returns: None; a pass means a run of probes that need nothing says
        nothing about the stack.
    :rtype: None
    """
    text = run_it(make_tools(Calls()))
    assert "stack" not in text


@pytest.mark.usefixtures("terminal")
def test_a_stack_group_notice_says_it_unloads_the_models() -> None:
    """
    Check that the stack group warns about the loaded models.

    :returns: None; a pass means the notice says the loaded models are
        unloaded.
    :rtype: None
    """
    text = run_it(make_tools(Calls()), groups=("stack",))
    assert "unload the loaded models" in text


@pytest.mark.parametrize(
    ("minutes", "expected"),
    [
        (0.2, "less than a minute"),
        (1.0, "about 1 minute."),
        (4.0, "about 4 minutes."),
    ],
)
def test_the_length_is_written_for_short_runs(
    minutes: float, expected: str
) -> None:
    """
    Check the wording of the estimate.

    :param float minutes: The estimate.
    :param str expected: What the notice says.
    :returns: None; a pass means no "about 0 minutes" and no "1 minutes".
    :rtype: None
    """
    text = perf_run.run_notice((HELP,), minutes, None)
    assert expected in text
    assert "0 minutes" not in text
    assert "1 minutes" not in text


def test_declining_runs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check that "no" stops before the first probe.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means no probe ran, nothing was saved and the
        text says so.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)
    monkeypatch.setattr(typer, "confirm", say_no)
    calls = Calls()
    text = run_it(make_tools(calls))
    assert "nothing was run" in text
    assert calls.runs == []
    assert calls.saved == []


def test_no_terminal_without_yes_refuses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that a question without a terminal is an error.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means exit code 1 and nothing ran.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls))
    assert raised.value.exit_code == 1
    assert calls.runs == []


def test_yes_skips_the_question_without_terminal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that `--yes` runs with no terminal and still shows the notice.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means the probe ran and the length was shown.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    text = run_it(make_tools(calls), yes=True)
    assert "about 4 minutes" in text
    assert len(calls.runs) == 1


def test_foreign_gpu_memory_refuses_before_asking(terminal: Calls) -> None:
    """
    Check that a GPU probe is refused when other programs hold the GPU.

    :param Calls terminal: The recorded questions.
    :returns: None; a pass means exit code 1, no question and no probe.
    :rtype: None
    """
    calls = Calls()
    tools = make_tools(calls, blocker="python holds 2048 MiB")
    with pytest.raises(typer.Exit) as raised:
        run_it(tools, groups=("stack",), yes=True)
    assert raised.value.exit_code == 1
    assert terminal.questions == []
    assert calls.runs == []


@pytest.mark.usefixtures("terminal")
def test_foreign_gpu_memory_does_not_stop_a_cpu_run() -> None:
    """
    Check that the GPU check applies only to a run with a GPU probe.

    :returns: None; a pass means a CPU-only run went on although the GPU
        is held.
    :rtype: None
    """
    calls = Calls()
    run_it(make_tools(calls, blocker="busy"))
    assert calls.runs == [("cli.help", None)]


@pytest.mark.usefixtures("terminal")
def test_each_summary_is_saved_as_it_finishes() -> None:
    """
    Check that rows are appended one probe at a time.

    :returns: None; a pass means both probes were saved in order and each
        has a line with its median and range.
    :rtype: None
    """
    calls = Calls()
    text = run_it(make_tools(calls), groups=("cli", "stack"))
    assert calls.saved == ["cli.help", "stack.load"]
    assert "cli.help ok: median 2 s, range 1 to 3 s, n 3" in text


@pytest.mark.usefixtures("terminal")
def test_a_refused_probe_is_named_and_the_exit_code_is_1() -> None:
    """
    Check a probe that refused itself during the run.

    :returns: None; a pass means the line shows its note, the other probe
        was still run and the command exits with code 1 at the end.
    :rtype: None
    """
    calls = Calls()
    tools = make_tools(calls, statuses={"cli.help": "refused"})
    buffer = StringIO()
    console = Console(file=buffer, width=200, highlight=False)
    with pytest.raises(typer.Exit) as raised:
        perf_run.run_command(console, tools, ("cli", "stack"), yes=True)
    assert raised.value.exit_code == 1
    assert "cli.help refused: other programs hold GPU memory" in (
        buffer.getvalue()
    )
    assert calls.runs == [("cli.help", None), ("stack.load", None)]


@pytest.mark.usefixtures("terminal")
def test_repeats_reach_the_estimate_and_the_probes() -> None:
    """
    Check that `--repeats` is passed on.

    :returns: None; a pass means the estimate and the run got 7.
    :rtype: None
    """
    calls = Calls()
    run_it(make_tools(calls), repeats=7)
    assert calls.estimates == [7]
    assert calls.runs == [("cli.help", 7)]


@pytest.mark.usefixtures("terminal")
def test_groups_reach_the_tools() -> None:
    """
    Check that the group selection is passed on in order.

    :returns: None; a pass means the tools were asked for those groups.
    :rtype: None
    """
    calls = Calls()
    run_it(make_tools(calls), groups=("stack", "cli"))
    assert calls.selections == [("stack", "cli")]


def test_an_unknown_group_is_an_error() -> None:
    """
    Check that a name that is not a group stops the command.

    :returns: None; a pass means exit code 1 and no selection was made.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls), groups=("nope",), yes=True)
    assert raised.value.exit_code == 1
    assert calls.selections == []


def test_the_tooling_group_points_to_make() -> None:
    """
    Check that `tooling` is not run by this command.

    :returns: None; a pass means exit code 1 and no selection was made.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls), groups=("tooling",), yes=True)
    assert raised.value.exit_code == 1
    assert calls.selections == []


def test_no_group_means_the_default_probes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the default selection.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means no group given asks the tools for their
        default probes (an empty selection), not for a whole group.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    run_it(make_tools(calls), groups=(), yes=True)
    assert calls.selections == [()]


def test_a_zero_repeat_count_is_an_error() -> None:
    """
    Check that repeats below 1 stop the command.

    :returns: None; a pass means exit code 1 and nothing ran.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls), yes=True, repeats=0)
    assert raised.value.exit_code == 1
    assert calls.runs == []


def test_a_tool_error_is_a_short_message() -> None:
    """
    Check that a failing tool ends with exit code 1.

    :returns: None; a pass means `PerfToolError` became `typer.Exit(1)`.
    :rtype: None
    """

    def broken(groups: tuple[str, ...]) -> tuple[PerfProbe, ...]:
        del groups
        raise PerfToolError("perf.csv is not readable")

    tools = replace(make_tools(Calls()), select=broken)
    with pytest.raises(typer.Exit) as raised:
        run_it(tools, yes=True)
    assert raised.value.exit_code == 1


def test_nothing_selected_runs_nothing(terminal: Calls) -> None:
    """
    Check a selection with no probe.

    :param Calls terminal: The recorded questions.
    :returns: None; a pass means no question, no run and a message.
    :rtype: None
    """
    calls = Calls()
    text = run_it(make_tools(calls), groups=("memory",))
    assert "no probe in these groups" in text
    assert terminal.questions == []
    assert calls.runs == []


def test_question_defaults_to_no(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Check that the safe answer is the default of the question.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means `typer.confirm` got `default=False`.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: True)
    seen: list[bool] = []

    def capture(text: str, default: bool = True) -> bool:
        del text
        seen.append(default)
        return False

    monkeypatch.setattr(typer, "confirm", capture)
    run_it(make_tools(Calls()))
    assert seen == [False]


def test_yes_does_not_skip_the_busy_gpu_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    Check that `--yes` only skips the question, never the GPU check.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :param pytest.CaptureFixture[str] capsys: The captured output.
    :returns: None; a pass means exit code 1 naming the reason, no
        question asked, no estimate made and no probe run.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    tools = make_tools(calls, blocker="python holds 2048 MiB")
    with pytest.raises(typer.Exit) as raised:
        run_it(tools, groups=("stack",), yes=True)
    assert raised.value.exit_code == 1
    assert "python holds 2048 MiB" in capsys.readouterr().err
    assert calls.runs == []
    assert calls.saved == []
    assert calls.estimates == []


def test_a_mixed_group_run_is_refused_while_the_gpu_is_busy(
    terminal: Calls,
) -> None:
    """
    Check that one GPU probe among CPU probes makes the run refuse.

    :param Calls terminal: The recorded questions.
    :returns: None; a pass means exit code 1, no question and not even
        the CPU probe was run.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls, blocker="busy"), groups=MIXED, yes=True)
    assert raised.value.exit_code == 1
    assert terminal.questions == []
    assert calls.runs == []


@pytest.mark.usefixtures("terminal")
def test_a_mixed_group_notice_says_the_gpu_must_be_free() -> None:
    """
    Check the notice of a run that holds a CPU and a GPU probe.

    :returns: None; a pass means it says the GPU must be free and does
        not say the GPU is unused.
    :rtype: None
    """
    text = run_it(make_tools(Calls()), groups=MIXED)
    assert "GPU must be free" in text
    assert "does not use the GPU" not in text


@pytest.mark.usefixtures("terminal")
def test_only_none_means_the_gpu_is_free() -> None:
    """
    Check that any reason, even an empty text, refuses a GPU probe.

    The tools document `None` as the one answer for "free", so an empty
    reason still counts as a refusal.

    :returns: None; a pass means exit code 1 and no probe run.
    :rtype: None
    """
    calls = Calls()
    with pytest.raises(typer.Exit) as raised:
        run_it(make_tools(calls, blocker=""), groups=("stack",), yes=True)
    assert raised.value.exit_code == 1
    assert calls.runs == []


def test_the_default_is_to_ask_and_a_notice_names_the_repeats(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check that `yes` is off by default and the notice shows the repeats.

    :param pytest.MonkeyPatch monkeypatch: The patcher.
    :returns: None; a pass means a call without `yes` and without a
        terminal exits with code 1 before any probe, and the notice of a
        run with a repeat count says it.
    :rtype: None
    """
    monkeypatch.setattr(tune_run, "stdin_is_tty", lambda: False)
    calls = Calls()
    console = Console(file=StringIO(), width=200, highlight=False)
    with pytest.raises(typer.Exit) as raised:
        perf_run.run_command(console, make_tools(calls), ("cli",))
    assert raised.value.exit_code == 1
    assert calls.runs == []
    assert ", 5 runs each," in perf_run.run_notice((HELP,), 4.0, 5)
    assert "runs each" not in perf_run.run_notice((HELP,), 4.0, None)


def test_the_notice_is_written_in_full() -> None:
    """
    Check the whole notice of a CPU run and of a GPU run.

    :returns: None; a pass means each notice is the exact sentence,
        ending with what the run does to the GPU.
    :rtype: None
    """
    cpu = perf_run.run_notice((HELP,), 0.2, None)
    assert cpu == (
        "This will time 1 probe, less than a minute. It does not use the GPU."
    )
    gpu = perf_run.run_notice((LOAD,), 4.0, 2)
    assert gpu == (
        "This will time 1 probe, 2 runs each, about 4 minutes. "
        "The stack probes unload the loaded models first. "
        "The GPU must be free: close games, video and other "
        "programs that use it, or the measurements are not valid."
    )


def test_the_notice_says_probes_for_more_than_one() -> None:
    """
    Check the plural of the probe count.

    :returns: None; a pass means two probes read "2 probes".
    :rtype: None
    """
    text = perf_run.run_notice((HELP, HELP), 0.2, None)
    assert text.startswith("This will time 2 probes, ")


def test_the_stack_notice_is_written_in_full() -> None:
    """
    Check the lines about what each stack probe does.

    :returns: None; a pass means the doctor, ui and model apply lines are
        the exact sentences, in call order.
    :rtype: None
    """
    text = perf_run.stack_notice((DEEP, UI, APPLY))
    assert text == (
        "The Crisol stack must be up (llama-swap running). "
        "`doctor --deep` loads a model (it uses the GPU). "
        "`ui start` starts and stops Crisol's own Open WebUI. "
        "`model apply` rewrites the config and restores it. "
    )


@pytest.mark.parametrize(
    ("groups", "repeats", "message"),
    [
        (("tooling",), None, "the tooling group is timed by `make perf-t"),
        (("nope",), None, "unknown group nope; use "),
        (("cli",), 0, "--repeats must be 1 or greater"),
    ],
)
def test_a_bad_option_says_why(
    capsys: pytest.CaptureFixture[str],
    groups: tuple[str, ...],
    repeats: int | None,
    message: str,
) -> None:
    """
    Check the message of each refused option.

    :param pytest.CaptureFixture[str] capsys: The captured output.
    :param tuple[str, ...] groups: The groups asked for.
    :param int | None repeats: The repeat count.
    :param str message: What the error must say.
    :returns: None; a pass means the error text holds the message.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        run_it(make_tools(Calls()), groups=groups, repeats=repeats)
    error = " ".join(capsys.readouterr().err.split())
    assert message in error


@pytest.mark.usefixtures("terminal")
def test_the_errors_of_a_run_are_shown(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Check the text of a tool error and of the refused count.

    :param pytest.CaptureFixture[str] capsys: The captured output.
    :returns: None; a pass means the tool message is shown as it is and
        two refused probes are counted as 2.
    :rtype: None
    """

    def broken(groups: tuple[str, ...]) -> tuple[PerfProbe, ...]:
        del groups
        raise PerfToolError("perf.csv is not readable")

    tools = replace(make_tools(Calls()), select=broken)
    with pytest.raises(typer.Exit):
        run_it(tools, yes=True)
    assert "perf.csv is not readable" in capsys.readouterr().err
    both = {"cli.help": "refused", "stack.load": "refused"}
    with pytest.raises(typer.Exit):
        run_it(make_tools(Calls(), statuses=both), groups=MIXED, yes=True)
    error = capsys.readouterr().err
    assert "error: 2 probes were refused, see above" in error


@pytest.mark.usefixtures("terminal")
def test_a_busy_gpu_error_says_what_to_do(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Check the advice in the busy GPU refusal.

    :param pytest.CaptureFixture[str] capsys: The captured output.
    :returns: None; a pass means the error tells to run again or choose
        another group.
    :rtype: None
    """
    with pytest.raises(typer.Exit):
        run_it(make_tools(Calls(), blocker="busy"), groups=("stack",))
    error = " ".join(capsys.readouterr().err.split())
    assert "use it and run again, or run another group" in error


@pytest.mark.usefixtures("terminal")
def test_the_run_notice_shows_the_repeats_asked() -> None:
    """
    Check that the repeat count of the command reaches the notice.

    :returns: None; a pass means the printed notice says 7 runs each.
    :rtype: None
    """
    text = run_it(make_tools(Calls()), repeats=7)
    assert "7 runs each" in text
