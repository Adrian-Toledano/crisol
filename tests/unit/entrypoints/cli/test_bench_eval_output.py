"""Tests for the exact output and wiring of `bench_eval` helpers.

The helpers are called directly with a console that records its calls, so
every message and every print option is pinned. No test reads model output.

The file is ordered constants, classes, functions, then tests.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
import typer
from rich.console import Console

from crisol.application.evals.results_csv import OLDER_HEADERS
from crisol.application.evals.runner import (
    EvalRunner,
    answer_budget,
    item_hash,
)
from crisol.bootstrap import Container
from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError, ProviderError
from crisol.domain.evals import EvalItem, EvalResult
from crisol.entrypoints.cli import bench_eval as eval_module
from crisol.entrypoints.cli.bench_eval import (
    EvalOptions,
    ReferenceKey,
    check_quick,
    confirmed,
    long_run_notice,
    policy_for,
    run_entry,
    run_eval,
    run_one_entry,
    save_and_report,
)
from crisol.entrypoints.cli.common import ProviderChoice, SuiteChoice
from crisol.infrastructure.fakes import FakeLLMProvider
from tests.unit.entrypoints.cli.test_bench_eval_quick import (
    SHIPPED_PROMPTS,
    make_container,
)

PLAIN = {"markup": False, "highlight": False}
WRAPPED = {"markup": False, "highlight": False, "soft_wrap": True}
OPTIONS = EvalOptions((), False, (SuiteChoice.GSM8K,), None, None, None, None)
ITEM = EvalItem("g1", "gsm8k", "What is 2+2?", final_number=4)
NOW = datetime(2026, 12, 22, tzinfo=UTC)


class RecordingConsole(Console):
    """
    A console that keeps the arguments of every `print` call.

    :ivar list[tuple[tuple[Any, ...], dict[str, Any]]] calls: The calls.
    """

    def __init__(self) -> None:
        """
        Start with no calls.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__()
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def print(self, *objects: Any, **kwargs: Any) -> None:
        """
        Record the call instead of printing.

        :param Any objects: The positional arguments.
        :param Any kwargs: The keyword arguments.
        :returns: Nothing.
        :rtype: None
        """
        self.calls.append((objects, kwargs))


class StopRun(Exception):
    """
    Raised by a stub to end `run_eval` once the settings were seen.
    """


def make_result(suite: str, passed: bool) -> EvalResult:
    """
    Build one result.

    :param str suite: The suite name.
    :param bool passed: The verdict.
    :returns: The result.
    :rtype: EvalResult
    """
    return EvalResult("i", suite, passed, "x", "id-a", NOW)


def stub_runner(error: Exception | None = None) -> EvalRunner:
    """
    Build a stand-in runner that reports 2 reused items.

    :param Exception | None error: Raised by `run`, or None.
    :returns: An object that looks like a runner to the helpers.
    :rtype: EvalRunner
    """

    def run(_model_id: str, _items: object) -> list[EvalResult]:
        if error is not None:
            raise error
        return [make_result("gsm8k", True)] * 3

    return cast(EvalRunner, SimpleNamespace(reused=2, run=run))


def test_the_reference_hashes_use_the_thinking_switch() -> None:
    """
    The hash is taken with the budget of the run's switch.

    :returns: None when the hash equals the one of the no-think budget.
    :rtype: None
    """
    key = ReferenceKey((ITEM,), False, None, "quick")
    budget = answer_budget(False, None)
    assert budget != answer_budget(None, None)
    assert key.hashes() == {("gsm8k", "g1"): item_hash(ITEM, budget)}


def test_the_provider_option_replaces_the_setting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--provider` reaches the settings the container is built from.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when the settings seen say `fake` although the
        environment says `openai_compat`.
    :rtype: None
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.delenv("CRISOL_CONFIG", raising=False)
    monkeypatch.setenv("CRISOL_PROVIDER", "openai_compat")
    monkeypatch.setenv("CRISOL_EVAL_CSV", str(tmp_path / "e.csv"))
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(SHIPPED_PROMPTS))
    seen: list[Settings] = []

    def build(settings: Settings) -> Container:
        seen.append(settings)
        raise StopRun

    monkeypatch.setattr(eval_module, "build_container", build)
    options = EvalOptions(
        (), False, (SuiteChoice.GSM8K,), ProviderChoice.FAKE, None, 1, None
    )
    with pytest.raises(StopRun):
        run_eval(RecordingConsole(), options)
    assert seen[0].provider == "fake"


def test_the_reuse_line_is_plain_text() -> None:
    """
    The reuse line is printed without markup or highlighting.

    :returns: None when one call carries the exact line and options.
    :rtype: None
    """
    console = RecordingConsole()
    run_one_entry(console, stub_runner(), "id-a", [ITEM], None, OPTIONS)
    assert console.calls == [(("reused 2 of 3",), PLAIN)]


def test_quick_with_limit_says_why(capsys: pytest.CaptureFixture[str]) -> None:
    """
    The refusal gives the whole message.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: None when standard error has the exact text.
    :rtype: None
    """
    options = EvalOptions(
        (), False, (SuiteChoice.GSM8K,), None, None, 5, None, quick=True
    )
    with pytest.raises(typer.Exit):
        check_quick(options)
    assert capsys.readouterr().err == (
        "error: --quick runs a fixed sample of each suite; do not combine "
        "it with --limit\n"
    )


def test_against_with_auto_says_why(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """
    The refusal of `--against` with `auto` has its exact message.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when standard error has the exact text.
    :rtype: None
    """
    options = EvalOptions(
        ("auto",),
        False,
        (SuiteChoice.GSM8K,),
        None,
        None,
        None,
        None,
        against="ref",
    )
    run = ReferenceKey((ITEM,), None, None, "full")
    with pytest.raises(typer.Exit):
        eval_module.against_scores(
            options,
            make_container(FakeLLMProvider()).registry,
            tmp_path / "e.csv",
            run,
        )
    assert capsys.readouterr().err == (
        "error: --against cannot be used with `-m auto`\n"
    )


def test_policy_for_passes_the_settings_and_names_the_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The policy is read from the given settings and a missing block is
    reported with the path of the models file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None when the builder got the settings and the message is
        exact.
    :rtype: None
    """
    settings = cast(Settings, SimpleNamespace(models_file=Path("m.yaml")))
    given: list[object] = []

    def build(arg: object) -> None:
        given.append(arg)

    monkeypatch.setattr(eval_module, "build_route_policy", build)
    with pytest.raises(ConfigError) as caught:
        policy_for(settings, ["auto"])
    assert given == [settings]
    assert str(caught.value) == (
        "no routing: block in m.yaml, `-m auto` has nothing to route with"
    )


def test_a_long_run_without_a_terminal_gives_the_whole_advice(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    The refusal names the item count, `--yes` and `--limit`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: None when standard error has the exact text.
    :rtype: None
    """
    monkeypatch.setattr(eval_module, "stdin_is_tty", lambda: False)
    with pytest.raises(typer.Exit):
        confirmed(RecordingConsole(), OPTIONS, 1, 61)
    assert capsys.readouterr().err == (
        "error: this run has 61 items per entry and would ask first, "
        "but there is no terminal; add --yes to run it anyway, or "
        "--limit N to keep it to 60 items or fewer.\n"
    )


def test_the_question_prints_the_notice_and_asks_with_no_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The notice is plain wrapped text and the question defaults to no.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None when the notice, its options and the question match,
        and declining prints `nothing was run` as plain text.
    :rtype: None
    """
    monkeypatch.setattr(eval_module, "stdin_is_tty", lambda: True)
    asked: list[tuple[str, dict[str, Any]]] = []

    def confirm(text: str, **kwargs: Any) -> bool:
        asked.append((text, kwargs))
        return False

    monkeypatch.setattr(typer, "confirm", confirm)
    console = RecordingConsole()
    assert confirmed(console, OPTIONS, 2, 61) is False
    assert asked == [("Run it?", {"default": False})]
    assert console.calls == [
        ((long_run_notice(2, 61),), WRAPPED),
        (("nothing was run",), PLAIN),
    ]


def test_the_long_run_notice_text_is_exact() -> None:
    """
    The notice wording, singular and plural.

    :returns: None when both texts equal the expected ones.
    :rtype: None
    """
    tail = (
        "thinking on it can take hours (one entry often takes 30 to 60 "
        "minutes or more). --limit N runs only the first N items of each "
        "suite; --no-think is much faster but its scores are not "
        "comparable with thinking-on ones."
    )
    assert long_run_notice(1, 70) == (
        f"This run scores 1 entry of 70 items each. With {tail}"
    )
    assert long_run_notice(3, 70) == (
        f"This run scores 3 entries of 70 items each. With {tail}"
    )


def test_a_provider_failure_names_the_stopped_model(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    The stop line gives the whole advice on standard error.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: None when the error is raised again and the text is exact.
    :rtype: None
    """
    runner = stub_runner(ProviderError("down"))
    with pytest.raises(ProviderError):
        run_entry(runner, "id-a", [ITEM])
    assert capsys.readouterr().err == (
        "eval stopped at id-a; its rows were not saved, the rows of the "
        "earlier models are kept, the rest were not run.\n"
    )


def test_saving_writes_the_file_and_prints_plain_lines(
    tmp_path: Path,
) -> None:
    """
    The rows are written through the container, and each suite line and
    its margin note is plain text.

    :param Path tmp_path: An empty directory.
    :returns: None when the file exists and both calls carry plain options.
    :rtype: None
    """
    console = RecordingConsole()
    path = tmp_path / "e.csv"
    results = [make_result("gsm8k", True)]
    container = make_container(FakeLLMProvider())
    save_and_report(console, container, path, results, {"gsm8k": 5})
    assert path.exists()
    assert [kwargs for _, kwargs in console.calls] == [PLAIN, PLAIN]
    assert str(console.calls[0][0][0]).startswith("gsm8k: 1/1 passed")


def test_saving_migrates_an_older_file_through_the_container_writer(
    tmp_path: Path,
) -> None:
    """
    An older header is rewritten with the container's atomic writer.

    :param Path tmp_path: An empty directory.
    :returns: None when the container's writer received the migrated file.
    :rtype: None
    """
    path = tmp_path / "e.csv"
    path.write_text(",".join(OLDER_HEADERS[0]) + "\n", encoding="utf-8")
    written: list[Path] = []

    def write(target: Path, text: str) -> None:
        written.append(target)
        target.write_text(text, encoding="utf-8")

    container = replace(make_container(FakeLLMProvider()), write_file=write)
    save_and_report(
        RecordingConsole(),
        container,
        path,
        [make_result("gsm8k", True)],
        {"gsm8k": 5},
    )
    assert written == [path]
