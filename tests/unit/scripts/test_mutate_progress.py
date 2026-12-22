"""Tests for `scripts/mutate_progress.py`.

No test starts `make` or mutmut and none reads real time: the runner, the
clock and the output are scripted. The script is loaded by path because
`scripts/` is not a package.

The file is ordered constants, functions, then tests.
"""

import csv
import importlib.util
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "mutate_progress.py"
FILES = ("src/a.py", "src/b.py")
SPINNER = "\u280b"


def load_script() -> ModuleType:
    """
    Load `scripts/mutate_progress.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    spec = importlib.util.spec_from_file_location("mutate_progress", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutate_progress"] = module
    spec.loader.exec_module(module)
    return module


script = load_script()


def progress_text(done: int, total: int) -> str:
    """
    Build a mutmut progress segment.

    :param int done: Mutants tested.
    :param int total: Mutants to test.
    :returns: Text such as the spinner, `3/10` and the emoji counters.
    :rtype: str
    """
    return f"{SPINNER} {done}/{total}  \U0001f389 {done} \U0001f641 0"


class Scripted:
    """
    A runner and a clock that follow one script.

    :ivar dict[str, list[str]] outputs: The segments each file prints.
    :ivar dict[str, int] codes: The exit code of each file, default 0.
    :ivar list[tuple[str, ...]] commands: The commands run.
    :ivar float now: The clock value.
    :ivar float step: Seconds added to the clock after each segment.
    :ivar list[str] said: The lines said.
    """

    def __init__(
        self,
        outputs: dict[str, list[str]],
        codes: dict[str, int] | None = None,
        step: float = 10.0,
    ) -> None:
        """
        Store the script.

        :param dict[str, list[str]] outputs: Segments by file.
        :param dict[str, int] | None codes: Exit codes by file.
        :param float step: Seconds per segment.
        :returns: Nothing.
        :rtype: None
        """
        self.outputs = outputs
        self.codes = codes or {}
        self.commands: list[tuple[str, ...]] = []
        self.now = 0.0
        self.step = step
        self.said: list[str] = []

    def runner(
        self, command: Sequence[str], on_text: Callable[[str], None]
    ) -> int:
        """
        Print the scripted segments of the file in the command.

        :param Sequence[str] command: The command line.
        :param Callable[[str], None] on_text: Receives each segment.
        :returns: The scripted exit code.
        :rtype: int
        """
        self.commands.append(tuple(command))
        file = command[-1].removeprefix("FILES=")
        for segment in self.outputs.get(file, []):
            self.now += self.step
            on_text(segment)
        return self.codes.get(file, 0)

    def clock(self) -> float:
        """
        Return the scripted time.

        :returns: Seconds.
        :rtype: float
        """
        return self.now

    def environment(self) -> object:
        """
        Build the script's environment from this scripted world.

        :returns: An `Environment`.
        :rtype: object
        """
        return script.Environment(
            runner=self.runner,
            clock=self.clock,
            say=self.said.append,
            now=lambda: "2026-12-20T12:00:00",
        )


def read_log(path: Path) -> list[dict[str, str]]:
    """
    Read the timing log.

    :param Path path: The CSV file.
    :returns: One dict per line.
    :rtype: list[dict[str, str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (progress_text(3, 10), (3, 10)),
        ("12/345  done", (12, 345)),
        ("0/7", (0, 7)),
        ("no numbers here", None),
        ("11/5", None),
        ("3/0", None),
        ("0/0", None),
        ("0/1", (0, 1)),
        ("5/5", (5, 5)),
        ("see src/a/1.py", None),
        ("2026-12-20", None),
        ("1.5/3", None),
    ],
)
def test_parse_progress_reads_done_over_total(
    text: str, expected: tuple[int, int] | None
) -> None:
    """
    Only a clean `<done>/<total>` with done not above total is progress.

    :param str text: A segment of mutmut output.
    :param tuple[int, int] | None expected: The parse, or None.
    :returns: None. A pass means the parse equals the expected value.
    :rtype: None
    """
    found = script.parse_progress(text)
    assert (None if found is None else (found.done, found.total)) == expected


def test_split_segments_cuts_at_carriage_returns_and_newlines() -> None:
    """
    Output is cut into whole segments and the unfinished tail is kept.

    :returns: None. A pass means two segments and the tail `3/`.
    :rtype: None
    """
    segments, rest = script.split_segments("", "1/9\r2/9\nabc\r3/")
    assert segments == ["1/9", "2/9", "abc"]
    assert rest == "3/"
    segments, rest = script.split_segments(rest, "9\r")
    assert (segments, rest) == (["3/9"], "")


def test_format_duration_is_short_and_readable() -> None:
    """
    Durations print as seconds, minutes or hours.

    :returns: None. A pass means the three forms.
    :rtype: None
    """
    assert script.format_duration(45) == "45s"
    assert script.format_duration(130) == "2m10s"
    assert script.format_duration(3700) == "1h01m"


def test_each_file_is_run_once_through_make_mutate(tmp_path: Path) -> None:
    """
    One `make mutate` per file, so modules are counted exactly.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means two commands, one per file, in order.
    :rtype: None
    """
    world = Scripted({})
    script.run(FILES, tmp_path / "log.csv", world.environment())
    assert world.commands == [
        ("make", "mutate", "FILES=src/a.py"),
        ("make", "mutate", "FILES=src/b.py"),
    ]


def test_progress_line_counts_modules_and_mutants(tmp_path: Path) -> None:
    """
    The line names modules done of total and mutants tested of known.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the first module's line shows 0 of 2
        modules and 5 of 10 mutants.
    :rtype: None
    """
    world = Scripted({"src/a.py": [progress_text(5, 10)]})
    script.run(FILES, tmp_path / "log.csv", world.environment())
    assert "modules 0/2" in world.said[0]
    assert "mutants 5/10" in world.said[0]
    assert "elapsed 10s" in world.said[0]


def test_second_module_adds_to_the_first(tmp_path: Path) -> None:
    """
    A finished module counts as fully tested in the next lines.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the line before the summary shows 1 of 2
        modules and 10 + 4 of 10 + 8 mutants, and the summary all of them.
    :rtype: None
    """
    world = Scripted(
        {
            "src/a.py": [progress_text(10, 10)],
            "src/b.py": [progress_text(4, 8)],
        }
    )
    script.run(FILES, tmp_path / "log.csv", world.environment())
    assert "modules 1/2" in world.said[-2]
    assert "mutants 14/18" in world.said[-2]
    assert "modules 2/2, mutants 18/18" in world.said[-1]


def test_remaining_time_follows_the_rate_so_far(tmp_path: Path) -> None:
    """
    Half the modules done in 20 s leaves about 20 s.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the line after the second reading says
        "left about 20s".
    :rtype: None
    """
    world = Scripted({"src/a.py": [progress_text(1, 2), progress_text(2, 2)]})
    script.run(FILES, tmp_path / "log.csv", world.environment())
    assert "left about 20s" in world.said[1]


def test_time_left_is_unknown_before_any_work_is_done() -> None:
    """
    With no share done there is no rate, so no estimate.

    :returns: None. A pass means None at zero and a scaled value after.
    :rtype: None
    """
    assert script.time_left(30.0, 0.0) is None
    assert script.time_left(30.0, 0.25) == pytest.approx(90.0)


def test_unparsed_text_prints_nothing(tmp_path: Path) -> None:
    """
    Only progress changes print a line; other text is ignored.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means one progress line then the summary.
    :rtype: None
    """
    world = Scripted(
        {"src/a.py": ["noise", progress_text(1, 4), progress_text(1, 4)]}
    )
    script.run(FILES[:1], tmp_path / "log.csv", world.environment())
    progress = [line for line in world.said if "mutants" in line]
    assert len(progress) == 2  # one change, plus the final summary


def test_log_has_one_line_per_module(tmp_path: Path) -> None:
    """
    The timing log gets the module, its mutants, seconds and exit code.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means two lines with the scripted numbers.
    :rtype: None
    """
    log = tmp_path / "sub" / "log.csv"
    world = Scripted(
        {
            "src/a.py": [progress_text(10, 10)],
            "src/b.py": [progress_text(8, 8), progress_text(8, 8)],
        },
        codes={"src/b.py": 3},
    )
    script.run(FILES, log, world.environment())
    lines = read_log(log)
    assert [line["module"] for line in lines] == list(FILES)
    assert [line["mutants"] for line in lines] == ["10", "8"]
    assert [line["seconds"] for line in lines] == ["10.0", "20.0"]
    assert [line["exit_code"] for line in lines] == ["0", "3"]
    assert lines[0]["timestamp"] == "2026-12-20T12:00:00"


def test_log_header_is_written_once(tmp_path: Path) -> None:
    """
    A second run appends lines and no second header.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means four lines of data.
    :rtype: None
    """
    log = tmp_path / "log.csv"
    for _ in range(2):
        world = Scripted({})
        script.run(FILES, log, world.environment())
    assert len(read_log(log)) == 4


def test_exit_code_is_nonzero_when_any_module_fails(tmp_path: Path) -> None:
    """
    A failing `make mutate` makes the script fail, after running the rest.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means code 1 and both modules were run.
    :rtype: None
    """
    world = Scripted({}, codes={"src/a.py": 2})
    code = script.run(FILES, tmp_path / "log.csv", world.environment())
    assert code == 1
    assert len(world.commands) == 2


def test_main_without_files_is_a_usage_error() -> None:
    """
    No files means nothing to run: exit code 2 and a message.

    :returns: None. A pass means code 2 and no command run.
    :rtype: None
    """
    world = Scripted({})
    code = script.main([], world.environment())
    assert code == 2
    assert world.commands == []
    assert "FILES" in world.said[0]


def test_main_reads_files_and_the_log_option(tmp_path: Path) -> None:
    """
    Positional files and `--log` reach the run.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the log exists and both files ran.
    :rtype: None
    """
    world = Scripted({})
    log = tmp_path / "x.csv"
    code = script.main([*FILES, "--log", str(log)], world.environment())
    assert code == 0
    assert log.exists()
    assert len(world.commands) == 2


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "0s"),
        (59, "59s"),
        (60, "1m00s"),
        (125, "2m05s"),
        (3599, "59m59s"),
        (3600, "1h00m"),
        (3725, "1h02m"),
    ],
)
def test_format_duration_at_the_unit_boundaries(
    seconds: float, expected: str
) -> None:
    """
    Check the switch from seconds to minutes and to hours.

    :param float seconds: The duration.
    :param str expected: The text.
    :returns: None. A pass means the text equals the expected one.
    :rtype: None
    """
    assert script.format_duration(seconds) == expected


def test_the_progress_line_says_about_zero_when_nothing_is_left() -> None:
    """
    Check the whole line for a run that has just finished.

    :returns: None. A pass means "left about 0s", not "unknown", when
        every module is done, and the exact line text.
    :rtype: None
    """
    state = script.State(modules_total=2, started=0.0, modules_done=2)
    state.mutants_done = 7
    line = script.progress_line(state, 45.0)
    assert line == "modules 2/2, mutants 7/7, elapsed 45s, left about 0s"


def test_the_progress_line_is_unknown_before_any_work_is_done() -> None:
    """
    Check the whole line at the start of a run.

    :returns: None. A pass means "left unknown" and the exact text.
    :rtype: None
    """
    state = script.State(modules_total=3, started=0.0)
    line = script.progress_line(state, 5.0)
    assert line == "modules 0/3, mutants 0/0, elapsed 5s, left unknown"


def test_default_log_follows_the_perf_dir_variable(tmp_path: Path) -> None:
    """
    The log is `mutate_progress.csv` in `CRISOL_PERF_DIR`, else the
    default perf folder.

    :param Path tmp_path: A scratch folder.
    :returns: None; a pass means both names are as documented.
    :rtype: None
    """
    given = {"CRISOL_PERF_DIR": str(tmp_path)}
    assert script.default_log(given) == tmp_path / "mutate_progress.csv"
    home = Path("~/.local/share/crisol/perf/mutate_progress.csv")
    assert script.default_log({}) == home.expanduser()


def test_main_logs_in_the_perf_dir_when_no_log_option_is_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Without `--log` the run writes into `CRISOL_PERF_DIR`.

    :param Path tmp_path: A scratch folder.
    :param pytest.MonkeyPatch monkeypatch: Sets the variable.
    :returns: None; a pass means the log file is in that folder.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PERF_DIR", str(tmp_path))
    world = Scripted({})
    script.main(["src/a.py"], world.environment())
    assert (tmp_path / "mutate_progress.csv").exists()


def test_main_notes_that_mutants_keeps_only_the_last_module(
    tmp_path: Path,
) -> None:
    """
    Several modules end with a note about where survivors can be shown.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the last line names `make mutate` and
        `mutants/` for two modules.
    :rtype: None
    """
    world = Scripted({})
    log = tmp_path / "x.csv"
    script.main([*FILES, "--log", str(log)], world.environment())
    assert "make mutate FILES=" in world.said[-1]
    assert "mutants/" in world.said[-1]


def test_main_with_one_module_adds_no_note(tmp_path: Path) -> None:
    """
    One module leaves `mutants/` complete, so there is nothing to note.

    :param Path tmp_path: A temporary folder.
    :returns: None. A pass means the last line is the progress summary.
    :rtype: None
    """
    world = Scripted({})
    log = tmp_path / "x.csv"
    script.main([FILES[0], "--log", str(log)], world.environment())
    assert world.said[-1].startswith("modules 1/1")
