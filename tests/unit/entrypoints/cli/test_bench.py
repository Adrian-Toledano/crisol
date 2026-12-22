"""Tests for `crisol bench`.

They run the command through Typer's `CliRunner`, on the all-fake defaults
or on a container that the tests put in place of `build_container`. Prompts
and CSV paths point into a temporary directory.

The file is ordered constants, functions, then tests.
"""

import csv
import os
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console
from typer.testing import CliRunner, Result

from crisol.bootstrap import Container
from crisol.config.settings import Settings
from crisol.domain.bench import BenchResult
from crisol.domain.chat import ChatChunk, ChatRequest, Timings
from crisol.domain.errors import ProviderUnavailable
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    Preset,
    RunningModel,
)
from crisol.entrypoints.cli import bench as bench_module
from crisol.entrypoints.cli.bench import format_result, report_and_save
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
PROMPTS = (
    "cases:\n"
    "  - {name: short, prompt: Hi there., max_tokens: 8}\n"
    "  - {name: long, prompt: Longer text here., max_tokens: 16}\n"
)
GPU = GpuInfo(0, "gpu", 8192, 4321, None, ())


def read_csv(path: Path) -> list[dict[str, str]]:
    """
    Read the CSV back as dictionaries.

    :param Path path: The file.
    :returns: One dictionary per data row.
    :rtype: list[dict[str, str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def make_container(runtime: FakeRuntime, provider_ids: list[str]) -> Container:
    """
    Build a container whose registry knows only `qwen3-1.7b-q8_0`.

    :param FakeRuntime runtime: The runtime to wire in.
    :param list[str] provider_ids: The model ids the provider answers for.
    :returns: The container, with one GPU and a cmd for `code-moe`.
    :rtype: Container
    """
    spec = ModelSpec("qwen3-1.7b-q8_0", "id-a", frozenset(ModelRole), None)
    models = [ConfiguredModel("code-moe", timedelta(seconds=900), "srv -x")]
    return Container(
        provider=FakeLLMProvider(known_models=provider_ids),
        registry=InMemoryRegistry([spec]),
        runtime=runtime,
        hardware=FakeHardware(HardwareProfile((GPU,), 0)),
        model_config=FakeModelConfigSource(models),
    )


class FailsOnSecondCase(FakeLLMProvider):
    """
    A fake provider that goes down after answering the warmup and the
    three repeats of the first case.
    """

    def __init__(self) -> None:
        """
        Build the provider, knowing `id-a`.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__(known_models=["id-a"])
        self._calls = 0

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Stream the first four requests; raise ProviderUnavailable after.

        :param ChatRequest request: The request.
        :returns: The chunks of the scripted reply.
        :rtype: Iterator[ChatChunk]
        :raises ProviderUnavailable: From the fifth call on.
        """
        self._calls += 1
        answered = 4
        if self._calls > answered:
            raise ProviderUnavailable("down")
        return super().stream_chat(request)


class RecordingProvider(FakeLLMProvider):
    """
    A fake provider that knows `id-a`; it keeps its requests in `requests`.
    """

    def __init__(self) -> None:
        """
        Build the provider, knowing `id-a`.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__(known_models=["id-a"])


def assert_short_failure(result: Result) -> None:
    """
    Check that a command failed cleanly: exit 1 by SystemExit, one
    "error:" line on standard error, no traceback.

    :param Result result: What `CliRunner.invoke` returned.
    :returns: Nothing. Raises AssertionError when the failure is not clean.
    :rtype: None
    """
    assert isinstance(result.exception, SystemExit)
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert len(result.stderr.strip().splitlines()) == 1
    assert "Traceback" not in result.output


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

    monkeypatch.setattr(bench_module, "build_container", build)
    return seen


@pytest.fixture(autouse=True)
def bench_files(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """
    Isolate settings and point bench at temporary files.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The CSV path bench will write to.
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
    ):
        monkeypatch.delenv(name, raising=False)
    prompts = tmp_path / "prompts.yaml"
    prompts.write_text(PROMPTS)
    csv_path = tmp_path / "out" / "bench.csv"
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(prompts))
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(csv_path))
    return csv_path


def fixed_time() -> datetime:
    """
    Return a fixed time.

    :returns: A UTC datetime.
    :rtype: datetime
    """
    return datetime(2026, 12, 13, tzinfo=UTC)


def test_fake_defaults_write_one_row_per_case(bench_files: Path) -> None:
    """
    On the all-fake setup the command succeeds and appends the rows.

    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 0 and the CSV has both cases.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 0
    rows = read_csv(bench_files)
    assert [row["case"] for row in rows] == ["short", "long"]
    assert {row["model"] for row in rows} == {"fake-model"}


def test_output_names_each_case_and_the_csv_path(bench_files: Path) -> None:
    """
    The report has a line per case and says where the rows went.

    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when both cases and the path show.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["bench"])
    text = plain(result.stdout)
    assert "short" in text
    assert "long" in text
    assert bench_files.name in text
    assert "2 rows" in text


def test_a_second_run_appends(bench_files: Path) -> None:
    """
    Running twice keeps the earlier rows.

    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when four rows are in the file.
    :rtype: None
    """
    RUNNER.invoke(app, ["bench"])
    RUNNER.invoke(app, ["bench"])
    assert len(read_csv(bench_files)) == 4


def test_a_model_the_registry_does_not_know_is_used_as_its_id(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    `--model code-moe` is a llama-swap id, so it need not be an alias. Its
    cmd gives the fingerprint, and the GPU reading lands in the row.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when the row has the id, a real fingerprint
        and the VRAM.
    :rtype: None
    """
    runtime = FakeRuntime(["code-moe"])
    install(monkeypatch, make_container(runtime, ["code-moe"]))
    result = RUNNER.invoke(app, ["bench", "--model", "code-moe"])
    assert result.exit_code == 0
    row = read_csv(bench_files)[0]
    assert row["model"] == "code-moe"
    assert row["flags_fingerprint"] != "unknown"
    assert row["vram_after_case_mb"] == "4321"


def test_a_name_outside_the_registry_warns_on_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An unknown plain name still runs, but a typo is not silent: a warning
    names it and says it is used as a llama-swap id. A known alias gives no
    warning.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when `code-moe` warns, the alias does not,
        and both runs exit 0.
    :rtype: None
    """
    runtime = FakeRuntime(["code-moe", "id-a"])
    install(monkeypatch, make_container(runtime, ["code-moe", "id-a"]))
    unknown = RUNNER.invoke(app, ["bench", "--model", "code-moe"])
    known = RUNNER.invoke(app, ["bench", "--model", "qwen3-1.7b-q8_0"])
    assert unknown.exit_code == 0
    assert known.exit_code == 0
    assert unknown.stderr.startswith("warning: ")
    assert "code-moe" in unknown.stderr
    assert "using it as a llama-swap model id" in unknown.stderr
    assert known.stderr == ""


def test_an_alias_is_resolved_to_its_runtime_id(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    The default model is an alias; the row holds the runtime id.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when the row model is `id-a`.
    :rtype: None
    """
    runtime = FakeRuntime(["id-a"])
    install(monkeypatch, make_container(runtime, ["id-a"]))
    RUNNER.invoke(app, ["bench"])
    assert read_csv(bench_files)[0]["model"] == "id-a"


def test_the_gpu_is_released_after_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    No model is left running when the command ends.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the runtime has nothing running.
    :rtype: None
    """
    loaded = RunningModel("code-moe", "ready", None)
    runtime = FakeRuntime(["code-moe"], [loaded])
    install(monkeypatch, make_container(runtime, ["code-moe"]))
    RUNNER.invoke(app, ["bench", "--model", "code-moe"])
    assert runtime.running() == []


def test_rows_of_finished_cases_are_kept_when_a_later_case_fails(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    A failure on the second prompt still leaves the first row in the CSV,
    and the error shows with its hint.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, the hint shows and the CSV
        holds only the first case.
    :rtype: None
    """
    container = make_container(FakeRuntime(["id-a"]), ["id-a"])
    flaky = Container(
        provider=FailsOnSecondCase(),
        registry=container.registry,
        runtime=container.runtime,
        hardware=container.hardware,
        model_config=container.model_config,
    )
    install(monkeypatch, flaky)
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 1
    assert "crisol doctor" in result.stderr
    assert [row["case"] for row in read_csv(bench_files)] == ["short"]


def test_provider_option_reaches_the_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `--provider` overrides the settings.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the container saw that provider.
    :rtype: None
    """
    seen = install(
        monkeypatch, make_container(FakeRuntime(["id-a"]), ["id-a"])
    )
    RUNNER.invoke(app, ["bench", "--provider", "openai_compat"])
    assert [settings.provider for settings in seen] == ["openai_compat"]


def test_a_real_provider_with_the_fake_runtime_warns_on_stderr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The fake runtime gives a fake VRAM reading and unloads nothing, so
    the command says so, without failing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 0 and stderr has a warning that
        names the `runtime` setting.
    :rtype: None
    """
    install(monkeypatch, make_container(FakeRuntime(["id-a"]), ["id-a"]))
    result = RUNNER.invoke(app, ["bench", "--provider", "openai_compat"])
    assert result.exit_code == 0
    assert result.stderr.startswith("warning:")
    assert "runtime" in result.stderr


@pytest.mark.parametrize(
    ("provider", "runtime"),
    [("fake", "fake"), ("fake", "llamaswap"), ("openai_compat", "llamaswap")],
)
def test_other_provider_runtime_pairs_do_not_warn(
    monkeypatch: pytest.MonkeyPatch, provider: str, runtime: str
) -> None:
    """
    Only a real provider on the fake runtime is warned about.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str provider: The provider setting, from the table.
    :param str runtime: The runtime setting, from the table.
    :returns: Nothing. Passes when stderr is empty.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_RUNTIME", runtime)
    install(monkeypatch, make_container(FakeRuntime(["id-a"]), ["id-a"]))
    result = RUNNER.invoke(app, ["bench", "--provider", provider])
    assert result.exit_code == 0
    assert result.stderr == ""


def test_an_unknown_model_exits_1_without_writing(
    bench_files: Path,
) -> None:
    """
    A model the server does not know is a short error, and no CSV.

    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, stderr has the id, stdout is
        empty, there is no traceback and no file.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["bench", "--model", "nope"])
    assert result.exit_code == 1
    assert "nope" in result.stderr
    assert result.stdout == ""
    assert "Traceback" not in result.output
    assert not bench_files.exists()


def test_a_missing_prompts_file_exits_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A prompts file that does not exist is a short error.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and stderr names the file.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(tmp_path / "gone.yaml"))
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 1
    assert "gone.yaml" in result.stderr


def test_an_unreadable_model_config_exits_1(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A missing llama-swap file is a short error, not a traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the command exits with code 1 through
        SystemExit (not the raw error), with a one-line message.
    :rtype: None
    """
    container = make_container(FakeRuntime(["id-a"]), ["id-a"])
    broken = Container(
        provider=container.provider,
        registry=container.registry,
        runtime=container.runtime,
        hardware=container.hardware,
        model_config=FakeModelConfigSource(readable=False),
    )
    install(monkeypatch, broken)
    result = RUNNER.invoke(app, ["bench"])
    assert_short_failure(result)


def test_an_unwritable_csv_exits_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A CSV path that is a directory is a short error, not an OSError trace.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory, used as the CSV path.
    :returns: Nothing. Passes when the command exits with code 1 through
        SystemExit (not the raw error), with a one-line message.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(tmp_path))
    result = RUNNER.invoke(app, ["bench"])
    assert_short_failure(result)


def test_a_server_that_is_down_exits_1_with_a_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An unavailable provider is a short error that points to the doctor.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 1 and the hint shows.
    :rtype: None
    """
    container = make_container(FakeRuntime(["id-a"]), ["id-a"])
    down = Container(
        provider=FakeLLMProvider(unavailable=True),
        registry=container.registry,
        runtime=container.runtime,
        hardware=container.hardware,
        model_config=container.model_config,
    )
    install(monkeypatch, down)
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 1
    assert "crisol doctor" in result.stderr


def test_help_lists_the_options() -> None:
    """
    `bench --help` documents --model and --provider.

    :returns: Nothing. Passes when both options show.
    :rtype: None
    """
    text = plain(RUNNER.invoke(app, ["bench", "--help"]).stdout)
    assert "--model" in text
    assert "--provider" in text


def test_format_result_shows_the_known_figures() -> None:
    """
    A result line has the case, speeds, prompt eval time, wall time to the
    first token and VRAM.

    :returns: Nothing. Passes when the line equals the expected text.
    :rtype: None
    """
    timings = Timings(100.0, 20.5, timedelta(milliseconds=250))
    result = BenchResult(
        "m", "short", timings, 4321, "abc", fixed_time(), wall_ttft_s=0.4
    )
    assert format_result(result) == (
        "short: 20.5 tok/s generation, 100.0 tok/s prompt, "
        "0.25 s prompt eval, 0.40 s to first token, 4321 MiB VRAM"
    )


def test_format_result_marks_unknown_figures() -> None:
    """
    Missing figures print as "n/a", never as "None".

    :returns: Nothing. Passes when the line equals the expected text.
    :rtype: None
    """
    empty = Timings(None, None, None)
    line = format_result(
        BenchResult("m", "c", empty, None, "abc", fixed_time())
    )
    assert line == (
        "c: n/a tok/s generation, n/a tok/s prompt, "
        "n/a s prompt eval, n/a s to first token, n/a MiB VRAM"
    )


def test_a_case_name_in_brackets_is_printed_verbatim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Rich markup is off, so `[x]` is not swallowed as a style tag.

    :param Path tmp_path: An empty directory for the prompts file.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output line starts with `[x]:`.
    :rtype: None
    """
    prompts = tmp_path / "bracket.yaml"
    prompts.write_text(
        "cases:\n  - {name: '[x]', prompt: Hi., max_tokens: 4}\n"
    )
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(prompts))
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 0
    assert plain(result.stdout).startswith("[x]: ")


def test_a_long_csv_path_is_printed_on_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The summary line is not wrapped at the terminal width, so the path
    can be copied.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the whole path is on the last line.
    :rtype: None
    """
    long_csv = tmp_path / ("d" * 100) / "bench.csv"
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(long_csv))
    result = RUNNER.invoke(app, ["bench"])
    last_line = plain(result.stdout).strip().splitlines()[-1]
    assert last_line == f"2 rows appended to {long_csv}"


def sent_think(
    monkeypatch: pytest.MonkeyPatch, config: str = ""
) -> set[bool | None]:
    """
    Run `crisol bench` and collect the `think` option of every request.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str config: Text of the config file, empty for none.
    :returns: The set of `think` values the provider received.
    :rtype: set[bool | None]
    """
    if config:
        path = Path(os.environ["XDG_CONFIG_HOME"]) / "crisol" / "config.yaml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(config)
    provider = RecordingProvider()
    container = make_container(FakeRuntime(["id-a"]), ["id-a"])
    install(monkeypatch, replace(container, provider=provider))
    assert RUNNER.invoke(app, ["bench"]).exit_code == 0
    assert provider.requests
    return {request.options.think for request in provider.requests}


def test_the_think_setting_reaches_every_bench_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `think: false` in the config turns thinking off for each prompt.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when every request has `think` False.
    :rtype: None
    """
    assert sent_think(monkeypatch, "think: false\n") == {False}


def test_bench_leaves_thinking_to_the_server_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Without the setting, no request touches thinking.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when every request has `think` None.
    :rtype: None
    """
    assert sent_think(monkeypatch) == {None}


def test_repeat_sets_the_requests_per_case(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    `--repeat 2` sends one warmup, then two measured requests per case.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when the provider got five requests and each
        row records two repeats.
    :rtype: None
    """
    provider = RecordingProvider()
    container = make_container(FakeRuntime(["id-a"]), ["id-a"])
    install(monkeypatch, replace(container, provider=provider))
    result = RUNNER.invoke(app, ["bench", "--repeat", "2"])
    assert result.exit_code == 0
    assert len(provider.requests) == 5
    assert {row["repeats"] for row in read_csv(bench_files)} == {"2"}


@pytest.mark.parametrize("value", ["0", "-1"])
def test_repeat_below_one_is_rejected(bench_files: Path, value: str) -> None:
    """
    A repeat count under 1 is a validation error and writes nothing.

    :param Path bench_files: The CSV path, from the fixture.
    :param str value: The rejected count, from the table.
    :returns: Nothing. Passes when the exit code is not 0, the message
        names `--repeat` and no CSV exists.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["bench", "--repeat", value])
    assert result.exit_code != 0
    assert "--repeat" in plain(result.output)
    assert not bench_files.exists()


@pytest.mark.parametrize(
    ("flag", "config", "expected"),
    [
        ("--think", "think: false\n", True),
        ("--no-think", "", False),
        ("--no-think", "think: true\n", False),
    ],
)
def test_think_flags_override_the_setting(
    monkeypatch: pytest.MonkeyPatch,
    bench_files: Path,
    flag: str,
    config: str,
    expected: bool,
) -> None:
    """
    An explicit flag wins over the `think` setting, in the requests and
    in the CSV.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :param str flag: The flag, from the table.
    :param str config: Config text, from the table.
    :param bool expected: The think value expected, from the table.
    :returns: Nothing. Passes when every request and row has that value.
    :rtype: None
    """
    provider = RecordingProvider()
    container = make_container(FakeRuntime(["id-a"]), ["id-a"])
    install(monkeypatch, replace(container, provider=provider))
    if config:
        path = Path(os.environ["XDG_CONFIG_HOME"]) / "crisol" / "config.yaml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(config)
    assert RUNNER.invoke(app, ["bench", flag]).exit_code == 0
    sent = {request.options.think for request in provider.requests}
    assert sent == {expected}
    written = {row["think"] for row in read_csv(bench_files)}
    assert written == {str(expected).lower()}


def test_help_lists_repeat_and_think() -> None:
    """
    `bench --help` documents the new options.

    :returns: Nothing. Passes when all three flags show.
    :rtype: None
    """
    text = plain(RUNNER.invoke(app, ["bench", "--help"]).stdout)
    assert "--repeat" in text
    assert "--think" in text
    assert "--no-think" in text


def preset_container(
    runtime: FakeRuntime, provider: FakeLLMProvider
) -> Container:
    """
    Build a container whose one model `qwen3-1.7b-q8_0` has a preset.

    :param FakeRuntime runtime: The runtime to wire in.
    :param FakeLLMProvider provider: The provider to wire in.
    :returns: The container; the preset is `long`.
    :rtype: Container
    """
    spec = ModelSpec(
        "qwen3-1.7b-q8_0",
        "id-a",
        frozenset(ModelRole),
        None,
        presets=(Preset("long", (), None),),
    )
    return replace(
        make_container(runtime, ["id-a"]),
        registry=InMemoryRegistry([spec]),
        provider=provider,
    )


def test_a_known_preset_is_benched_under_its_runtime_id(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    `<alias>:<preset>` runs and the row holds `<runtime id>:<preset>`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 0 and the row has the full id.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=["id-a:long"])
    runtime = FakeRuntime(["id-a:long"])
    install(monkeypatch, preset_container(runtime, provider))
    result = RUNNER.invoke(app, ["bench", "-m", "qwen3-1.7b-q8_0:long"])
    assert result.exit_code == 0
    assert read_csv(bench_files)[0]["model"] == "id-a:long"


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("qwen3-1.7b-q8_0:typo", "known presets: long"),
        ("nope:long", "unknown model 'nope'"),
    ],
)
def test_a_bad_model_preset_id_fails_before_any_request(
    monkeypatch: pytest.MonkeyPatch,
    bench_files: Path,
    name: str,
    expected: str,
) -> None:
    """
    An unknown preset or base stops the run before the provider is called,
    with the id and the known presets in the message and no CSV.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :param str name: The `--model` value, from the table.
    :param str expected: Text the error must hold, from the table.
    :returns: Nothing. Passes when exit is 1 with a short error that holds
        the id and the expected text, no request was sent, nothing was
        unloaded and no file exists.
    :rtype: None
    """
    provider = RecordingProvider()
    install(
        monkeypatch, preset_container(FakeRuntime(["id-a:long"]), provider)
    )
    result = RUNNER.invoke(app, ["bench", "-m", name])
    assert_short_failure(result)
    assert name in result.stderr
    assert expected in result.stderr
    assert provider.requests == []
    assert not bench_files.exists()


MULTI_IDS = ["id-a", "id-a:long", "id-a:fast", "id-b"]


class ModelLog(FakeLLMProvider):
    """
    A fake provider that logs the model of each request and can go down
    for one model.

    :ivar list[str] models: The model of every request, in order.
    """

    def __init__(self, fail_on: str | None = None) -> None:
        """
        Build the provider, knowing every id of `MULTI_IDS`.

        :param str | None fail_on: A model id whose requests raise
            ProviderUnavailable, or None for none.
        :returns: Nothing.
        :rtype: None
        """
        super().__init__(known_models=MULTI_IDS)
        self._fail_on = fail_on
        self.models: list[str] = []

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Log the model, then stream the scripted reply.

        :param ChatRequest request: The request.
        :returns: The chunks of the scripted reply.
        :rtype: Iterator[ChatChunk]
        :raises ProviderUnavailable: If the model is the failing one.
        """
        self.models.append(request.model)
        if request.model == self._fail_on:
            raise ProviderUnavailable("down")
        return super().stream_chat(request)


def multi_container(provider: ModelLog, runtime: FakeRuntime) -> Container:
    """
    Build a container with `alpha` (presets long, fast) and `beta`.

    :param ModelLog provider: The provider to wire in.
    :param FakeRuntime runtime: The runtime to wire in.
    :returns: The container; the runtime ids are in `MULTI_IDS`.
    :rtype: Container
    """
    roles = frozenset(ModelRole)
    presets = (Preset("long", (), None), Preset("fast", (), None))
    specs = [
        ModelSpec("alpha", "id-a", roles, None, presets=presets),
        ModelSpec("beta", "id-b", roles, None),
    ]
    return replace(
        make_container(runtime, MULTI_IDS),
        registry=InMemoryRegistry(specs),
        provider=provider,
    )


def bench_models(
    monkeypatch: pytest.MonkeyPatch, args: list[str], fail_on: str | None
) -> tuple[Result, ModelLog, FakeRuntime]:
    """
    Run `bench` with the multi-model container.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param list[str] args: Arguments after `bench`.
    :param str | None fail_on: A model id that fails, or None.
    :returns: The result, the provider log and the runtime.
    :rtype: tuple[Result, ModelLog, FakeRuntime]
    """
    provider = ModelLog(fail_on)
    runtime = FakeRuntime(MULTI_IDS)
    install(monkeypatch, multi_container(provider, runtime))
    return RUNNER.invoke(app, ["bench", *args]), provider, runtime


def csv_models(path: Path) -> list[str]:
    """
    List the model of each CSV row without repeats, in order.

    :param Path path: The CSV file.
    :returns: The distinct models, in first-seen order.
    :rtype: list[str]
    """
    return list(dict.fromkeys(row["model"] for row in read_csv(path)))


def test_several_models_run_one_after_another(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    Two `-m` options bench both models, in the order given.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 0, each model has both cases and
        the models are grouped in order.
    :rtype: None
    """
    args = ["-m", "beta", "-m", "alpha"]
    result, _, _ = bench_models(monkeypatch, args, None)
    assert result.exit_code == 0
    rows = [(r["model"], r["case"]) for r in read_csv(bench_files)]
    assert rows == [
        ("id-b", "short"),
        ("id-b", "long"),
        ("id-a", "short"),
        ("id-a", "long"),
    ]


def test_presets_flag_adds_each_preset_after_its_base(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    `--presets` benches every preset of each given base, after the base.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when the models are the base, then its
        presets, then the next base (which has none).
    :rtype: None
    """
    args = ["-m", "alpha", "-m", "beta", "--presets"]
    result, _, _ = bench_models(monkeypatch, args, None)
    assert result.exit_code == 0
    assert csv_models(bench_files) == MULTI_IDS


def test_presets_flag_leaves_an_explicit_preset_alone(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    A name that already has a preset is not expanded by `--presets`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when only the named preset runs.
    :rtype: None
    """
    args = ["-m", "alpha:long", "--presets"]
    result, _, _ = bench_models(monkeypatch, args, None)
    assert result.exit_code == 0
    assert csv_models(bench_files) == ["id-a:long"]


def test_presets_flag_warns_when_a_base_has_no_presets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `--presets` on a base without presets says so instead of silently
    benching only the base.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when `beta` (id-b) is named in a warning,
        `alpha` is not, and the run still succeeds.
    :rtype: None
    """
    args = ["-m", "alpha", "-m", "beta", "--presets"]
    result, _, _ = bench_models(monkeypatch, args, None)
    assert result.exit_code == 0
    assert "warning: no presets found for id-b" in result.stderr
    assert "id-a" not in result.stderr


def test_a_repeated_entry_runs_once(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    The same model given twice, by alias and by id, and a preset reached
    twice, is benched once and keeps the first position.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when each model has exactly two rows.
    :rtype: None
    """
    args = ["-m", "alpha", "-m", "id-a", "-m", "alpha:long", "--presets"]
    result, _, _ = bench_models(monkeypatch, args, None)
    assert result.exit_code == 0
    assert csv_models(bench_files) == ["id-a", "id-a:long", "id-a:fast"]
    assert len(read_csv(bench_files)) == 6


def test_a_bad_third_id_fails_before_the_first_request(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    One unknown preset among valid ids stops the run before any request.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1 with the bad id in a short
        error, no request was sent and no file exists.
    :rtype: None
    """
    args = ["-m", "alpha", "-m", "beta", "-m", "alpha:typo"]
    result, provider, _ = bench_models(monkeypatch, args, None)
    assert_short_failure(result)
    assert "alpha:typo" in result.stderr
    assert provider.models == []
    assert not bench_files.exists()


def test_a_failing_entry_stops_the_run_and_keeps_earlier_rows(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    When the second entry fails, the first entry's rows stay, the third
    is not tried, the failed id is named and the GPU is released.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when exit is 1, stderr names `id-a:long`,
        the CSV holds only `id-a` and nothing is left running.
    :rtype: None
    """
    args = ["-m", "alpha", "--presets"]
    result, provider, runtime = bench_models(monkeypatch, args, "id-a:long")
    assert result.exit_code == 1
    assert "id-a:long" in result.stderr
    assert "rows of the earlier models are kept" in result.stderr
    assert csv_models(bench_files) == ["id-a"]
    assert "id-a:fast" not in provider.models
    assert runtime.running() == []


def test_progress_names_each_entry_when_there_are_several(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Each entry gets a line with its id and position; a single entry does
    not.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the lines show for two models and not
        for one.
    :rtype: None
    """
    many, _, _ = bench_models(monkeypatch, ["-m", "alpha", "-m", "beta"], None)
    one, _, _ = bench_models(monkeypatch, ["-m", "alpha"], None)
    assert "id-a (1 of 2)" in plain(many.stdout)
    assert "id-b (2 of 2)" in plain(many.stdout)
    assert " of " not in plain(one.stdout).split("short")[0]


def test_help_lists_the_presets_option() -> None:
    """
    `bench --help` documents `--presets`.

    :returns: Nothing. Passes when the flag shows.
    :rtype: None
    """
    text = plain(RUNNER.invoke(app, ["bench", "--help"]).stdout)
    assert "--presets" in text


def test_report_does_not_run_a_bench(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    `bench report --csv X` only reads: the group callback must not run a
    bench before the subcommand.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path a bench would write to.
    :returns: Nothing. Passes when no request was sent and no row was
        appended.
    :rtype: None
    """
    provider = RecordingProvider()
    container = replace(
        make_container(FakeRuntime(["id-a"]), ["id-a"]), provider=provider
    )
    install(monkeypatch, container)
    other = bench_files.parent / "other.csv"
    result = RUNNER.invoke(app, ["bench", "report", "--csv", str(other)])
    assert result.exit_code == 0
    assert provider.requests == []
    assert not bench_files.exists()


def test_presets_flag_expands_only_the_given_base(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    With two models that both have presets, `-m alpha --presets` benches
    alpha and its presets, not the presets of beta.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when only alpha and its presets run.
    :rtype: None
    """
    roles = frozenset(ModelRole)
    alpha = (Preset("long", (), None), Preset("fast", (), None))
    beta = (Preset("slow", (), None),)
    specs = [
        ModelSpec("alpha", "id-a", roles, None, presets=alpha),
        ModelSpec("beta", "id-b", roles, None, presets=beta),
    ]
    ids = [*MULTI_IDS, "id-b:slow"]
    container = replace(
        make_container(FakeRuntime(ids), ids),
        registry=InMemoryRegistry(specs),
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["bench", "-m", "alpha", "--presets"])
    assert result.exit_code == 0
    assert csv_models(bench_files) == ["id-a", "id-a:long", "id-a:fast"]


def test_an_unreadable_config_in_a_two_model_run_names_the_stop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A model config error with several models says which model stopped the
    run, like a provider error does.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 1 and stderr has the
        "bench stopped at id-a" line.
    :rtype: None
    """
    container = replace(
        multi_container(ModelLog(None), FakeRuntime(MULTI_IDS)),
        model_config=FakeModelConfigSource(readable=False),
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["bench", "-m", "alpha", "-m", "beta"])
    assert result.exit_code == 1
    assert "bench stopped at id-a" in result.stderr


def test_a_zero_is_a_value_not_an_unknown_in_the_result_line() -> None:
    """
    A VRAM of 0 and a speed of 0.0 print as numbers, not as "n/a".

    :returns: Nothing. Passes when the line has the zeros.
    :rtype: None
    """
    zeros = Timings(0.0, 0.0, timedelta(0))
    result = BenchResult("m", "c", zeros, 0, "abc", fixed_time())
    assert format_result(result) == (
        "c: 0.0 tok/s generation, 0.0 tok/s prompt, "
        "0.00 s prompt eval, n/a s to first token, 0 MiB VRAM"
    )


def test_bench_migrates_an_old_csv_with_the_shared_writer(
    monkeypatch: pytest.MonkeyPatch, bench_files: Path
) -> None:
    """
    Benching into a file with an old header rewrites it through the writer
    the container carries, then appends.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path bench_files: The CSV path, from the fixture.
    :returns: Nothing. Passes when the writer was called once with the new
        header and the old rows are still in the file.
    :rtype: None
    """
    old = Path(__file__).parents[3] / "fixtures" / "bench_old_format.csv"
    bench_files.parent.mkdir(parents=True)
    bench_files.write_text(old.read_text(encoding="utf-8"), encoding="utf-8")
    written: list[tuple[Path, str]] = []

    def write(path: Path, text: str) -> None:
        written.append((path, text))
        path.write_text(text, encoding="utf-8")

    container = replace(
        make_container(FakeRuntime(["id-a"]), ["id-a"]), write_file=write
    )
    install(monkeypatch, container)
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 0
    assert [path for path, _ in written] == [bench_files]
    assert written[0][1].startswith("at,model,case,")
    assert len(read_csv(bench_files)) == 3 + 2


def test_format_result_writes_each_figure_in_lower_case() -> None:
    """
    :returns: Nothing. Passes when an infinite speed, time and prompt rate
        print as "inf", so the format specs are the lower-case ones.
    :rtype: None
    """
    infinity = float("inf")
    timings = Timings(infinity, infinity, timedelta(milliseconds=250))
    result = BenchResult(
        "m", "c", timings, 1, "abc", fixed_time(), wall_ttft_s=infinity
    )
    assert format_result(result) == (
        "c: inf tok/s generation, inf tok/s prompt, "
        "0.25 s prompt eval, inf s to first token, 1 MiB VRAM"
    )


def test_a_result_line_has_no_colour_codes_on_a_colour_terminal(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: An empty directory for the CSV.
    :returns: Nothing. Passes when the printed line holds no escape code
        even though the console can colour, so numbers are not highlighted.
    :rtype: None
    """
    buffer = StringIO()
    console = Console(
        file=buffer, force_terminal=True, color_system="standard", width=200
    )
    settings = Settings(bench_csv=tmp_path / "bench.csv")
    timings = Timings(100.0, 20.5, timedelta(milliseconds=250))
    result = BenchResult("m", "short", timings, 4321, "abc", fixed_time())

    def write(path: Path, text: str) -> None:
        path.write_text(text, encoding="utf-8")

    report_and_save(console, settings, result, write)
    assert "\x1b" not in buffer.getvalue()
    assert "short: 20.5 tok/s generation" in buffer.getvalue()


def test_the_summary_receives_the_results_that_were_saved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the list handed to the summary holds
        one BenchResult per case, not placeholders.
    :rtype: None
    """
    seen: list[list[BenchResult]] = []

    def capture(*args: object) -> None:
        seen.append(list(args[2]))  # type: ignore[call-overload]

    monkeypatch.setattr(bench_module, "summarize", capture)
    result = RUNNER.invoke(app, ["bench"])
    assert result.exit_code == 0
    assert len(seen) == 1
    assert [item.case for item in seen[0]] == ["short", "long"]
