"""Tests for `crisol bench eval`.

They run the command through Typer's `CliRunner`, on the all-fake defaults
or on a container that the tests put in place of `build_container`. The
items are the shipped public ones, cut with `--limit`; the CSV points into
a temporary directory. Replies are scripted by the fake provider, so no
test reads model output.

The file is ordered constants, classes, functions, then tests.
"""

import csv
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import COLUMNS
from crisol.application.evals.runner import TRUNCATED_PREFIX, ItemProgress
from crisol.bootstrap import Container
from crisol.config.settings import Settings
from crisol.domain.chat import ChatChunk, ChatRequest
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.evals import EvalResult
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    Preset,
    RunningModel,
)
from crisol.entrypoints.cli import bench_eval as eval_module
from crisol.entrypoints.cli import eval_progress
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from tests.unit.entrypoints.cli.cli_support import plain

RUNNER = CliRunner()
REPO_ROOT = Path(__file__).resolve().parents[4]
SHIPPED_PROMPTS = REPO_ROOT / "config" / "bench" / "prompts.yaml"
SUITES = ("ifeval", "gsm8k", "bfcl")
ITEMS_PER_SUITE = 2
IDS = ["id-a", "id-a:long", "id-b", "id-c"]


class FailsOn(FakeLLMProvider):
    """
    A fake provider that knows `IDS` and goes down for one model.

    :ivar list[str] models: The model of every streamed request.
    """

    def __init__(self, fail_on: str | None = None) -> None:
        """
        Build the provider.

        :param str | None fail_on: The model whose requests raise
            ProviderUnavailable, or None for none.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(known_models=IDS)
        self._fail_on = fail_on

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Stream the scripted reply, or raise for the failing model.

        :param ChatRequest request: The request.
        :returns: The chunks.
        :rtype: Iterator[ChatChunk]
        :raises ProviderUnavailable: If the model is the failing one.
        """
        if request.model == self._fail_on:
            self.requests.append(request)
            raise ProviderUnavailable("down")
        return super().stream_chat(request)


def read_csv(path: Path) -> list[dict[str, str]]:
    """
    Read the CSV back as dictionaries.

    :param Path path: The file.
    :returns: One dictionary per data row.
    :rtype: list[dict[str, str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def make_container(
    provider: FakeLLMProvider, runtime: FakeRuntime
) -> Container:
    """
    Build a container whose registry knows `alpha` (preset `long`).

    :param FakeLLMProvider provider: The provider to wire in.
    :param FakeRuntime runtime: The runtime to wire in.
    :returns: The container.
    :rtype: Container
    """
    roles = frozenset(ModelRole)
    specs = [
        ModelSpec(
            "alpha", "id-a", roles, None, presets=(Preset("long", (), None),)
        ),
        ModelSpec("beta", "id-b", roles, None),
    ]
    models = [ConfiguredModel("id-a", timedelta(seconds=900), "srv -x")]
    return Container(
        provider=provider,
        registry=InMemoryRegistry(specs),
        runtime=runtime,
        hardware=FakeHardware(HardwareProfile((), 0)),
        model_config=FakeModelConfigSource(models),
    )


def install(
    monkeypatch: pytest.MonkeyPatch, container: Container
) -> list[Settings]:
    """
    Make the command use `container`, recording the settings it got.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Container container: The container to hand over.
    :returns: A list that receives each Settings object.
    :rtype: list[Settings]
    """
    seen: list[Settings] = []

    def build(settings: Settings) -> Container:
        seen.append(settings)
        return container

    monkeypatch.setattr(eval_module, "build_container", build)
    return seen


def run_eval(*args: str) -> Result:
    """
    Run `bench eval --limit 2` with extra arguments.

    :param str args: The extra arguments.
    :returns: The `CliRunner` result.
    :rtype: Result
    """
    return RUNNER.invoke(
        app, ["bench", "eval", "--limit", str(ITEMS_PER_SUITE), *args]
    )


def make_progress(passed: bool, detail: str) -> ItemProgress:
    """
    Build the report of one finished gsm8k item.

    :param bool passed: Whether the item passed.
    :param str detail: The reason of the result.
    :returns: The report, item 12 of 97.
    :rtype: ItemProgress
    """
    result = EvalResult(
        "gsm8k-7",
        "gsm8k",
        passed,
        detail,
        "m",
        datetime(2026, 12, 19, tzinfo=UTC),
    )
    return ItemProgress("gsm8k", 12, 97, result)


def as_terminal(monkeypatch: pytest.MonkeyPatch, is_terminal: bool) -> None:
    """
    Make the command believe standard input is, or is not, a terminal.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param bool is_terminal: What the check should answer.
    :returns: Nothing.
    :rtype: None
    """
    monkeypatch.setattr(eval_module, "stdin_is_tty", lambda: is_terminal)


def full_run(*args: str, answer: str | None = None) -> Result:
    """
    Run `bench eval` over every suite, with no limit, on the fakes.

    :param str args: Extra arguments.
    :param str | None answer: Text typed on standard input, if any.
    :returns: The `CliRunner` result.
    :rtype: Result
    """
    return RUNNER.invoke(app, ["bench", "eval", *args], input=answer)


@pytest.fixture(autouse=True)
def eval_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Isolate settings and point eval at a temporary CSV.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The CSV path eval will write to.
    :rtype: Path
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    for name in (
        "CRISOL_CONFIG",
        "CRISOL_PROVIDER",
        "CRISOL_RUNTIME",
        "CRISOL_HARDWARE",
        "CRISOL_DEFAULT_MODEL",
        "CRISOL_LLAMA_SWAP_CONFIG",
        "CRISOL_THINK",
    ):
        monkeypatch.delenv(name, raising=False)
    csv_path = tmp_path / "out" / "eval.csv"
    monkeypatch.setenv("CRISOL_EVAL_CSV", str(csv_path))
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(tmp_path / "out" / "b.csv"))
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(SHIPPED_PROMPTS))
    return csv_path


def test_fake_defaults_score_every_suite_into_the_eval_csv(
    eval_files: Path,
) -> None:
    """
    By default all three suites run, `--limit` items each, into the eval
    CSV with its own header, and the bench CSV is not created.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 0, the header is the schema,
        each suite has its rows and no bench file exists.
    :rtype: None
    """
    result = run_eval()
    assert result.exit_code == 0, result.output
    header = eval_files.read_text(encoding="utf-8").splitlines()[0]
    assert tuple(header.split(",")) == COLUMNS
    rows = read_csv(eval_files)
    for suite in SUITES:
        suite_rows = [r for r in rows if r["suite"] == suite]
        assert len(suite_rows) == ITEMS_PER_SUITE
    assert {row["model"] for row in rows} == {"fake-model"}
    assert not (eval_files.parent / "b.csv").exists()


def test_output_gives_counts_and_a_range_per_suite(
    eval_files: Path,
) -> None:
    """
    After each entry every suite prints its pass count out of the items
    and the Wilson range, then the rows saved are announced.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when each suite line has `x/2 passed` and a
        range, and the summary names the path and six rows.
    :rtype: None
    """
    result = run_eval()
    text = plain(result.stdout)
    for suite in SUITES:
        pattern = rf"{suite}: \d/{ITEMS_PER_SUITE} passed .*95% range"
        assert re.search(pattern, text), text
    assert "6 rows appended" in text
    assert eval_files.name in text


def test_suite_option_picks_suites_and_repeats(eval_files: Path) -> None:
    """
    `--suite` restricts the run; repeating it adds suites.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when only the named suites have rows.
    :rtype: None
    """
    assert run_eval("--suite", "gsm8k").exit_code == 0
    assert {r["suite"] for r in read_csv(eval_files)} == {"gsm8k"}
    run_eval("--suite", "bfcl", "--suite", "ifeval")
    suites = {r["suite"] for r in read_csv(eval_files)}
    assert suites == {"gsm8k", "bfcl", "ifeval"}


def test_an_unknown_suite_is_refused_before_any_request(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    A suite name that is not one of the three is a usage error.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 2 and no file was written.
    :rtype: None
    """
    provider = FailsOn()
    install(monkeypatch, make_container(provider, FakeRuntime(IDS)))
    result = run_eval("--suite", "mmlu")
    assert result.exit_code == 2
    assert provider.requests == []
    assert not eval_files.exists()


def test_limit_takes_the_first_items_in_file_order(eval_files: Path) -> None:
    """
    `--limit 1` scores only the first item of the suite.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when one row holds the id of the first item.
    :rtype: None
    """
    full = RUNNER.invoke(app, ["bench", "eval", "--suite", "gsm8k"])
    all_rows = read_csv(eval_files)
    assert full.exit_code == 0
    eval_files.unlink()
    RUNNER.invoke(app, ["bench", "eval", "--suite", "gsm8k", "--limit", "1"])
    rows = read_csv(eval_files)
    assert len(rows) == 1
    assert rows[0]["item_id"] == all_rows[0]["item_id"]
    assert len(all_rows) > len(rows)


def test_a_limit_below_one_is_refused() -> None:
    """
    `--limit 0` is a usage error.

    :returns: Nothing. Passes when exit is 2.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["bench", "eval", "--limit", "0"])
    assert result.exit_code == 2


def test_csv_option_overrides_the_setting(
    tmp_path: Path, eval_files: Path
) -> None:
    """
    `--csv` writes there and leaves the settings path alone.

    :param Path tmp_path: An empty directory.
    :param Path eval_files: The settings path, from the fixture.
    :returns: Nothing. Passes when only the given file exists.
    :rtype: None
    """
    other = tmp_path / "other" / "e.csv"
    result = run_eval("--csv", str(other))
    assert result.exit_code == 0
    assert other.exists()
    assert not eval_files.exists()


def test_a_second_run_appends(eval_files: Path) -> None:
    """
    Running twice keeps the earlier rows and one header.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when twelve rows are in the file.
    :rtype: None
    """
    run_eval()
    run_eval()
    assert len(read_csv(eval_files)) == 2 * len(SUITES) * ITEMS_PER_SUITE


def test_think_switch_is_recorded(eval_files: Path) -> None:
    """
    `--no-think` and `--think` are stored; the default setting (thinking
    left to the server) leaves the cell empty.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the cells are false, then empty.
    :rtype: None
    """
    run_eval("--suite", "gsm8k", "--no-think")
    run_eval("--suite", "gsm8k")
    thinks = [row["think"] for row in read_csv(eval_files)]
    assert thinks == ["false"] * ITEMS_PER_SUITE + [""] * ITEMS_PER_SUITE


def test_the_think_setting_is_used_when_no_switch_is_given(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    With `think` set to false in the settings and no switch on the
    command line, the items are sent with thinking off.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the cells are false.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_THINK", "false")
    run_eval("--suite", "gsm8k")
    thinks = {row["think"] for row in read_csv(eval_files)}
    assert thinks == {"false"}


def test_presets_and_aliases_resolve_like_bench(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    An alias becomes its runtime id and `--presets` adds `base:preset`
    after the base, split into model and preset cells.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the entries ran in order with their
        model and preset cells.
    :rtype: None
    """
    install(monkeypatch, make_container(FailsOn(), FakeRuntime(IDS)))
    result = run_eval("-m", "alpha", "--presets", "--suite", "gsm8k")
    assert result.exit_code == 0
    pairs = [(r["model"], r["preset"]) for r in read_csv(eval_files)]
    assert pairs == [("id-a", "")] * 2 + [("id-a", "long")] * 2
    text = plain(result.stdout)
    assert "id-a (1 of 2)" in text
    assert "id-a:long (2 of 2)" in text
    assert "\n4 rows appended to" in text


def test_a_name_outside_the_registry_warns_and_a_bad_preset_stops(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    An unknown plain name warns and runs as a llama-swap id; an unknown
    preset fails before any request.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the warning shows, and the bad preset
        gives exit 1 with one error line and no row.
    :rtype: None
    """
    provider = FailsOn()
    container = make_container(provider, FakeRuntime(IDS))
    install(monkeypatch, container)
    warned = run_eval("-m", "id-c", "--suite", "gsm8k")
    assert warned.exit_code == 0
    assert "using it as a llama-swap model id" in warned.stderr
    eval_files.unlink()
    bad = run_eval("-m", "alpha:nope")
    assert bad.exit_code == 1
    assert bad.stderr.startswith("error: ")
    assert not eval_files.exists()


def test_the_gpu_is_released_after_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No model is left running when the command ends.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the runtime has nothing running.
    :rtype: None
    """
    runtime = FakeRuntime(IDS, [RunningModel("id-a", "ready", None)])
    install(monkeypatch, make_container(FailsOn(), runtime))
    run_eval("-m", "alpha", "--suite", "gsm8k")
    assert runtime.running() == []


def test_a_failing_entry_keeps_earlier_rows_and_names_the_stop(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    When the second entry fails, the first one's rows stay, the failed
    entry saves nothing, the stop is named and the exit code is 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, stderr has the stop line and
        the hint, and only the first model has rows.
    :rtype: None
    """
    provider = FailsOn(fail_on="id-b")
    install(monkeypatch, make_container(provider, FakeRuntime(IDS)))
    result = run_eval("-m", "alpha", "-m", "beta", "--suite", "gsm8k")
    assert result.exit_code == 1
    stderr = result.stderr
    assert "eval stopped at id-b; " in stderr
    assert "crisol doctor" in stderr
    assert {r["model"] for r in read_csv(eval_files)} == {"id-a"}


def test_an_unknown_csv_header_stops_before_any_request(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    A CSV whose header is not a known one is refused up front, and left
    as it is.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, no request was sent and the
        file is unchanged.
    :rtype: None
    """
    provider = FailsOn()
    install(monkeypatch, make_container(provider, FakeRuntime(IDS)))
    eval_files.parent.mkdir(parents=True)
    eval_files.write_bytes(b"x,y\r\n")
    result = run_eval()
    assert result.exit_code == 1
    assert "unknown header" in result.stderr
    assert provider.requests == []
    assert eval_files.read_bytes() == b"x,y\r\n"


def test_bench_without_a_subcommand_still_runs_the_speed_bench(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `crisol bench -m ...` is not captured by the eval group.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when a bench row is written and no eval file.
    :rtype: None
    """
    prompts = tmp_path / "p.yaml"
    prompts.write_text(
        "cases:\n  - {name: short, prompt: Hi., max_tokens: 8}\n"
    )
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(prompts))
    result = RUNNER.invoke(app, ["bench", "--repeat", "1"])
    assert result.exit_code == 0
    assert (tmp_path / "out" / "b.csv").exists()
    assert not (tmp_path / "out" / "eval.csv").exists()


def test_help_lists_the_eval_command() -> None:
    """
    `bench --help` shows the `eval` subcommand next to `report`.

    :returns: Nothing. Passes when both names are in the help.
    :rtype: None
    """
    text = plain(RUNNER.invoke(app, ["bench", "--help"]).stdout)
    assert "eval" in text
    assert "report" in text


def test_the_bfcl_suite_prints_the_jinja_note_and_others_do_not() -> None:
    """
    Tool calls need `llama-server --jinja`, so a run that includes the
    BFCL suite says so before it starts; a run without it stays quiet.

    :returns: Nothing. Passes when only the BFCL run prints the note.
    :rtype: None
    """
    assert "--jinja" in plain(run_eval("--suite", "bfcl").stdout)
    assert "--jinja" not in plain(run_eval("--suite", "gsm8k").stdout)


def test_help_names_the_jinja_requirement_of_bfcl() -> None:
    """
    The `--suite` help tells that BFCL needs the server started with
    `--jinja`.

    :returns: Nothing. Passes when the help of `bench eval` names it.
    :rtype: None
    """
    result = RUNNER.invoke(
        app,
        ["bench", "eval", "--help"],
        env={"COLUMNS": "200", "NO_COLOR": "1"},
    )
    assert "--jinja" in plain(result.stdout)


def test_one_run_id_per_entry_is_shared_by_its_suites(
    eval_files: Path,
) -> None:
    """
    Every row of one model's entry carries the same run id, whatever the
    suite, and a second run of the same model gets another one.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when one id covers six rows and a rerun adds
        a second id.
    :rtype: None
    """
    run_eval()
    first = {r["run_id"] for r in read_csv(eval_files)}
    assert len(first) == 1
    assert "" not in first
    run_eval()
    assert len({r["run_id"] for r in read_csv(eval_files)}) == 2


def test_a_repeated_suite_runs_once(eval_files: Path) -> None:
    """
    `--suite gsm8k --suite gsm8k` scores the suite one time.

    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when only two rows (the limit) are saved.
    :rtype: None
    """
    result = run_eval("--suite", "gsm8k", "--suite", "gsm8k")
    assert result.exit_code == 0, result.output
    assert len(read_csv(eval_files)) == ITEMS_PER_SUITE


def test_the_range_text_of_a_suite_line_is_exact() -> None:
    """
    The fake replies fail every GSM8K item, so the line is fixed: 0 of 2,
    and the Wilson range of two misses in whole percent.

    :returns: Nothing. Passes when the line is exactly as written.
    :rtype: None
    """
    text = plain(run_eval("--suite", "gsm8k").stdout)
    assert "gsm8k: 0/2 passed (0%, 95% range 0% to 66%)\n" in text


def test_an_unknown_model_id_exits_with_a_message(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    A name the server does not know gets the warning and then a clean
    error from the provider, not a traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, the error line names the
        model and no row was saved.
    :rtype: None
    """
    container = make_container(FailsOn(), FakeRuntime(IDS))
    install(monkeypatch, container)
    result = run_eval("-m", "nope", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert "error: " in result.stderr
    assert "nope" in result.stderr
    assert result.exception is None or isinstance(result.exception, SystemExit)
    assert not eval_files.exists()


def test_a_corrupt_items_file_is_a_clean_error_naming_its_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, eval_files: Path
) -> None:
    """
    An items file that is not valid is a configuration error that names
    the file, raised before any request.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, stderr names the path and
        nothing was requested or saved.
    :rtype: None
    """
    folder = tmp_path / "bench"
    (folder / "gsm8k").mkdir(parents=True)
    broken = folder / "gsm8k" / "problems.jsonl"
    broken.write_text("{not json\n", encoding="utf-8")
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(folder / "prompts.yaml"))
    provider = FailsOn()
    install(monkeypatch, make_container(provider, FakeRuntime(IDS)))
    result = run_eval("-m", "alpha", "--suite", "gsm8k")
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert str(broken) in result.stderr
    assert provider.requests == []
    assert not eval_files.exists()


def test_a_real_provider_on_the_fake_runtime_prints_the_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The eval warns, like the speed bench, when the provider is real and
    the runtime is the fake one. The container is a fake one, so no
    request leaves the test.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the warning is on standard error.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_PROVIDER", "openai_compat")
    monkeypatch.setenv("CRISOL_RUNTIME", "fake")
    install(monkeypatch, make_container(FailsOn(), FakeRuntime(IDS)))
    result = run_eval("-m", "alpha", "--suite", "gsm8k")
    assert "the provider is real but the runtime is fake" in result.stderr


def test_a_progress_line_follows_each_finished_item() -> None:
    """
    While an entry runs, one line per item names its suite, its place in
    the suite, its id and the verdict, before the suite summaries.

    :returns: Nothing. Passes when every item has its numbered line and
        the lines come before the summary of their suite.
    :rtype: None
    """
    text = plain(run_eval("--suite", "gsm8k").stdout)
    lines = text.splitlines()
    pattern = r"^  gsm8k (\d)/2 gsm8k-\S+ (passed|failed)$"
    found = [m.group(1) for line in lines if (m := re.match(pattern, line))]
    assert found == ["1", "2"]
    first = next(
        i for i, line in enumerate(lines) if line.startswith("  gsm8k")
    )
    summary = next(i for i, line in enumerate(lines) if "95% range" in line)
    assert first < summary


def test_the_progress_line_wording_for_passed_failed_and_truncated() -> None:
    """
    The line says passed or failed, and marks a reply cut by the limit.

    :returns: Nothing. Passes when the three lines are exact.
    :rtype: None
    """
    line = eval_progress.progress_line
    assert line(make_progress(True, "ok")) == "  gsm8k 12/97 gsm8k-7 passed"
    assert line(make_progress(False, "no")) == "  gsm8k 12/97 gsm8k-7 failed"
    cut = make_progress(False, f"{TRUNCATED_PREFIX}no")
    assert line(cut) == "  gsm8k 12/97 gsm8k-7 failed (truncated)"


@pytest.mark.parametrize("answer", ["n\n", "\n"])
def test_declining_the_question_runs_nothing(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path, answer: str
) -> None:
    """
    A full run explains its cost and asks; "n" or just Enter (the default
    is No) ends the command with exit 0 and no request to the provider.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :param str answer: What is typed.
    :returns: Nothing. Passes when the text names the entries, the hours,
        `--limit` and `--no-think`, says nothing was run, and no request
        or file was made.
    :rtype: None
    """
    as_terminal(monkeypatch, True)
    provider = FailsOn()
    install(monkeypatch, make_container(provider, FakeRuntime(IDS)))
    result = full_run("-m", "alpha", "-m", "beta", answer=answer)
    text = plain(result.output)
    assert result.exit_code == 0, text
    assert "2 entries" in text
    assert "187 items" in text
    assert "hours" in text
    assert "--limit" in text
    assert "--no-think" in text
    assert "nothing was run" in text
    assert provider.requests == []
    assert not eval_files.exists()


def test_accepting_the_question_runs_the_entries(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    Answering "y" runs the whole set.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 0 and every item has a row.
    :rtype: None
    """
    as_terminal(monkeypatch, True)
    result = full_run(answer="y\n")
    assert result.exit_code == 0, result.output
    assert len(read_csv(eval_files)) == 187


def test_yes_skips_the_question(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    `--yes` runs a full set without asking, even without a terminal.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 0, nothing was asked and all
        items have a row.
    :rtype: None
    """
    as_terminal(monkeypatch, False)
    result = full_run("--yes")
    assert result.exit_code == 0, result.output
    assert "hours" not in plain(result.output)
    assert len(read_csv(eval_files)) == 187


def test_without_a_terminal_a_full_run_is_refused_not_awaited(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    With no terminal and no `--yes` there is nobody to ask, so the
    command stops at once instead of waiting.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, the message names `--yes`
        and no request or file was made.
    :rtype: None
    """
    as_terminal(monkeypatch, False)
    provider = FailsOn()
    install(monkeypatch, make_container(provider, FakeRuntime(IDS)))
    result = full_run()
    assert result.exit_code == 1
    assert "--yes" in plain(result.output)
    assert provider.requests == []
    assert not eval_files.exists()


def test_the_question_starts_above_sixty_items_per_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Three suites with `--limit 20` are 60 items per entry and run without
    a question; `--limit 21` is 63 and needs one.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when, with no terminal, 60 items run and 63
        are refused.
    :rtype: None
    """
    as_terminal(monkeypatch, False)
    assert full_run("--limit", "20").exit_code == 0
    assert full_run("--limit", "21").exit_code == 1


def test_help_names_the_yes_option() -> None:
    """
    `bench eval --help` lists `--yes`.

    :returns: Nothing. Passes when the help names it.
    :rtype: None
    """
    result = RUNNER.invoke(
        app,
        ["bench", "eval", "--help"],
        env={"COLUMNS": "200", "NO_COLOR": "1"},
    )
    assert "--yes" in plain(result.stdout)


def test_one_entry_is_said_in_the_singular_and_the_question_is_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The long-run notice counts one entry as "entry" and the question text
    is on screen.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means "1 entry of 187 items each" and the
        question are in the output.
    :rtype: None
    """
    as_terminal(monkeypatch, True)
    install(monkeypatch, make_container(FailsOn(), FakeRuntime(IDS)))
    result = full_run("-m", "alpha", answer="n\n")
    text = plain(result.output)
    assert "scores 1 entry of 187 items each" in text
    assert "Run it?" in text
