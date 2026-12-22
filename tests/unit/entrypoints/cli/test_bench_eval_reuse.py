"""Tests for the reuse of stored eval results and `--fresh` (Phase 14).

The command runs through Typer's `CliRunner` on fakes, with every CSV in a
temporary directory. The provider reports a server build, because a result
without one is never reused. No test reads model output.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.entrypoints.cli import bench_eval as eval_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import FakeLLMProvider
from tests.unit.entrypoints.cli.cli_support import plain
from tests.unit.entrypoints.cli.test_bench_eval_quick import (
    IDS,
    SHIPPED_PROMPTS,
    item_requests,
    make_container,
    read_ids,
)

RUNNER = CliRunner()
SAMPLE = 30


def run_gsm8k(*args: str) -> Result:
    """
    Run `bench eval -m alpha --suite gsm8k` with extra arguments.

    :param str args: The extra arguments.
    :returns: The `CliRunner` result.
    :rtype: Result
    """
    return RUNNER.invoke(
        app, ["bench", "eval", "-m", "alpha", "--suite", "gsm8k", *args]
    )


@pytest.fixture(autouse=True)
def reuse_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> FakeLLMProvider:
    """
    Isolate settings, use a temporary CSV and a provider with a build.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The provider the command will use.
    :rtype: FakeLLMProvider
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
    monkeypatch.setenv("CRISOL_EVAL_CSV", str(tmp_path / "out" / "eval.csv"))
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(tmp_path / "out" / "b.csv"))
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(SHIPPED_PROMPTS))
    provider = FakeLLMProvider(known_models=IDS, fingerprint="b1-abc")
    container = make_container(provider)
    monkeypatch.setattr(
        eval_module, "build_container", lambda _settings: container
    )
    return provider


def test_a_rerun_copies_every_result_and_says_how_many(
    reuse_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    The second identical run sends no item, saves its rows again and
    prints `reused 30 of 30`; the first printed `reused 0 of 30`.

    :param FakeLLMProvider reuse_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when the counts, the requests and the rows are as stated.
    :rtype: None
    """
    first = run_gsm8k("--quick")
    assert f"reused 0 of {SAMPLE}" in plain(first.stdout)
    assert len(item_requests(reuse_env)) == SAMPLE
    second = run_gsm8k("--quick")
    assert f"reused {SAMPLE} of {SAMPLE}" in plain(second.stdout)
    assert len(item_requests(reuse_env)) == SAMPLE
    assert len(read_ids(tmp_path / "out" / "eval.csv")) == 2 * SAMPLE


def test_fresh_asks_for_every_item_again(
    reuse_env: FakeLLMProvider,
) -> None:
    """
    `--fresh` turns the reuse off and prints no reuse line.

    :param FakeLLMProvider reuse_env: The provider, from the fixture.
    :returns: None when the whole sample is sent twice.
    :rtype: None
    """
    run_gsm8k("--quick")
    again = run_gsm8k("--quick", "--fresh")
    assert len(item_requests(reuse_env)) == 2 * SAMPLE
    assert "reused" not in plain(again.stdout)


def test_a_full_run_reuses_too(reuse_env: FakeLLMProvider) -> None:
    """
    Reuse is on without `--quick`: a repeated limited run copies.

    :param FakeLLMProvider reuse_env: The provider, from the fixture.
    :returns: None when the rerun sends nothing and says `reused 2 of 2`.
    :rtype: None
    """
    run_gsm8k("--limit", "2")
    again = run_gsm8k("--limit", "2")
    assert len(item_requests(reuse_env)) == 2
    assert "reused 2 of 2" in plain(again.stdout)


def test_a_quick_result_is_not_reused_by_a_full_run(
    reuse_env: FakeLLMProvider,
) -> None:
    """
    The answer budget is in the item hash, so a 512-token result is not a
    1024-token one.

    :param FakeLLMProvider reuse_env: The provider, from the fixture.
    :returns: None when the full run asks for its items again.
    :rtype: None
    """
    run_gsm8k("--quick")
    sent = len(item_requests(reuse_env))
    again = run_gsm8k("--no-think", "--limit", "2")
    assert len(item_requests(reuse_env)) == sent + 2
    assert "reused 0 of 2" in plain(again.stdout)


def test_the_help_says_what_fresh_is_for() -> None:
    """
    The help names `--fresh` and warns that replaced weights are not seen.

    :returns: None when both facts are in the help text.
    :rtype: None
    """
    text = " ".join(
        plain(RUNNER.invoke(app, ["bench", "eval", "--help"]).stdout).split()
    )
    assert "--fresh" in text
    assert "weights" in text


def test_the_reuse_line_counts_the_items_the_run_was_meant_to_do() -> None:
    """
    A run stopped early by `--against` says `of 30`, the sample, not the
    number of rows it wrote. Against itself with a score of zero it stops
    at the first item.

    :returns: None when the line reads `reused 1 of 30` and the stop text names
        item 1.
    :rtype: None
    """
    run_gsm8k("--quick")
    stopped = run_gsm8k("--quick", "--against", "alpha")
    assert f"reused 1 of {SAMPLE}" in plain(stopped.stdout)
    assert "stopped early at n=1 of 30" in plain(stopped.stdout)
