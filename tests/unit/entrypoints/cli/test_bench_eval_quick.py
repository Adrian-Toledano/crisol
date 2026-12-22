"""Tests for `crisol bench eval --quick` (Phase 14).

The command runs through Typer's `CliRunner` on fakes: a container with a
fake provider replaces `build_container`, and every CSV goes to a temporary
directory. No test reads model output.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import append_eval_results
from crisol.application.evals.runner import item_hash
from crisol.application.evals.sample import sample_items
from crisol.application.evals.suites import (
    QUICK_MAX_TOKENS,
    QUICK_SIZES,
    SUITE_SOURCES,
)
from crisol.bootstrap import Container
from crisol.domain.chat import ChatRequest
from crisol.domain.evals import EvalResult, EvalSuite
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    Preset,
)
from crisol.domain.routing import RoutePolicy
from crisol.entrypoints.cli import bench_eval as eval_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeLLMProvider,
    FakeModelConfigSource,
    FakeRuntime,
    InMemoryRegistry,
)
from crisol.infrastructure.files.atomic_write import write_if_changed
from tests.unit.entrypoints.cli.cli_support import plain

RUNNER = CliRunner()
REPO_ROOT = Path(__file__).resolve().parents[4]
SHIPPED_PROMPTS = REPO_ROOT / "config" / "bench" / "prompts.yaml"
IDS = ["id-a", "id-b", "id-a:long"]
QUICK_TOTAL = 80
BUILD = "b1-abc"


def make_container(provider: FakeLLMProvider) -> Container:
    """
    Build a container whose registry knows `alpha` (preset `long`) and
    `beta`.

    :param FakeLLMProvider provider: The provider to wire in.
    :returns: The container.
    :rtype: Container
    """
    roles = frozenset(ModelRole)
    alpha = ModelSpec(
        "alpha", "id-a", roles, None, presets=(Preset("long", (), None),)
    )
    beta = ModelSpec("beta", "id-b", roles, None)
    models = [ConfiguredModel("id-a", timedelta(seconds=900), "srv")]
    return Container(
        provider=provider,
        registry=InMemoryRegistry([alpha, beta]),
        runtime=FakeRuntime(IDS),
        hardware=FakeHardware(HardwareProfile((), 0)),
        model_config=FakeModelConfigSource(models),
    )


def run_quick(*args: str) -> Result:
    """
    Run `bench eval -m alpha --quick` with extra arguments.

    :param str args: The extra arguments.
    :returns: The `CliRunner` result.
    :rtype: Result
    """
    return RUNNER.invoke(
        app, ["bench", "eval", "-m", "alpha", "--quick", *args]
    )


def store_reference(
    path: Path,
    passed: bool,
    mode: str = "quick",
    other_hash: str = "",
    build: str = BUILD,
    model: str = "ref",
) -> None:
    """
    Write rows of the model `ref` for the quick sample of GSM8K, with
    thinking off, every one with the same verdict.

    :param Path path: The eval CSV to create.
    :param bool passed: The verdict of every row.
    :param str mode: The mode of every row.
    :param str other_hash: The item hash of every row, or empty for the
        real hash of the item.
    :param str build: The server build of every row, or empty.
    :param str model: The model id of every row.
    :returns: Nothing.
    :rtype: None
    """
    source = SUITE_SOURCES[EvalSuite.GSM8K]
    found = source.load(
        SHIPPED_PROMPTS.parent / source.folder / source.filename
    )
    picked = sample_items(found, QUICK_SIZES[EvalSuite.GSM8K])
    rows = [
        EvalResult(
            item.item_id,
            "gsm8k",
            passed,
            "x",
            model,
            datetime(2026, 12, 22, tzinfo=UTC),
            think=False,
            item_hash=other_hash or item_hash(item, QUICK_MAX_TOKENS),
            mode=mode,
            server_build=build,
        )
        for item in picked
    ]
    append_eval_results(path, rows, write_if_changed)


def read_ids(path: Path) -> list[str]:
    """
    Read the item ids of the CSV, in row order.

    :param Path path: The eval CSV.
    :returns: The ids.
    :rtype: list[str]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return [row["item_id"] for row in csv.DictReader(handle)]


def item_requests(provider: FakeLLMProvider) -> list[ChatRequest]:
    """
    Keep the requests that carry an item, not the one-token build probe.

    :param FakeLLMProvider provider: The provider that saw them.
    :returns: The item requests.
    :rtype: list[ChatRequest]
    """
    return [r for r in provider.requests if r.options.max_tokens != 1]


@pytest.fixture(autouse=True)
def quick_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> FakeLLMProvider:
    """
    Isolate settings, point eval at a temporary CSV and install the fakes.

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
    provider = FakeLLMProvider(known_models=IDS, fingerprint=BUILD)
    container = make_container(provider)
    monkeypatch.setattr(
        eval_module, "build_container", lambda _settings: container
    )
    return provider


def test_quick_runs_the_fixed_sample_of_each_suite(
    tmp_path: Path,
) -> None:
    """
    `--quick` scores exactly the fixed sample of every suite, without a
    question first (the run is not a terminal and no `--yes` is given).

    :param Path tmp_path: An empty directory.
    :returns: None when exit is 0 and the rows are the sample ids.
    :rtype: None
    """
    result = run_quick()
    assert result.exit_code == 0, plain(result.output)
    expected: list[str] = []
    for name, source in SUITE_SOURCES.items():
        path = SHIPPED_PROMPTS.parent / source.folder / source.filename
        picked = sample_items(source.load(path), QUICK_SIZES[name])
        expected.extend(item.item_id for item in picked)
    assert read_ids(tmp_path / "out" / "eval.csv") == expected
    assert len(expected) == QUICK_TOTAL


def test_quick_turns_thinking_off(quick_env: FakeLLMProvider) -> None:
    """
    `--quick` sends every item with thinking off.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :returns: None when every item request has think False.
    :rtype: None
    """
    run_quick("--suite", "gsm8k")
    sent = item_requests(quick_env)
    assert len(sent) == QUICK_SIZES[EvalSuite.GSM8K]
    assert {r.options.think for r in sent} == {False}


def test_quick_with_think_keeps_thinking_on(
    quick_env: FakeLLMProvider,
) -> None:
    """
    An explicit `--think` wins over the quick default.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :returns: None when every item request has think True.
    :rtype: None
    """
    run_quick("--suite", "gsm8k", "--think")
    sent = item_requests(quick_env)
    assert {r.options.think for r in sent} == {True}


def test_quick_with_limit_is_an_error_before_any_request(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    `--quick` and `--limit` cannot be combined.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when exit is 1, the message names both flags and
        nothing was sent or written.
    :rtype: None
    """
    result = run_quick("--limit", "3")
    assert result.exit_code == 1
    assert "--quick" in result.stderr
    assert "--limit" in result.stderr
    assert quick_env.requests == []
    assert not (tmp_path / "out" / "eval.csv").exists()


def test_quick_asks_for_a_512_token_answer_budget(
    quick_env: FakeLLMProvider,
) -> None:
    """
    `--quick` sends every item with a 512-token budget, also with thinking
    on.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :returns: None when every item request asks for 512 tokens.
    :rtype: None
    """
    run_quick("--suite", "gsm8k")
    run_quick("--suite", "gsm8k", "--think")
    budgets = {r.options.max_tokens for r in item_requests(quick_env)}
    assert budgets == {512}


def test_a_full_run_keeps_the_usual_budgets(
    quick_env: FakeLLMProvider,
) -> None:
    """
    Without `--quick` the budgets are the unchanged 1024 and 4096.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :returns: None when no-think sends 1024 and think sends 4096.
    :rtype: None
    """
    base = ["bench", "eval", "-m", "alpha", "--suite", "gsm8k", "--limit", "1"]
    RUNNER.invoke(app, [*base, "--no-think"])
    RUNNER.invoke(app, [*base, "--think"])
    budgets = [r.options.max_tokens for r in item_requests(quick_env)]
    assert budgets == [1024, 4096]


def test_quick_prints_the_margin_line_of_each_suite() -> None:
    """
    After each suite's count, `--quick` prints its sample size, the
    range and the truncated count.

    :returns: None when each suite has a line saying it is a sample.
    :rtype: None
    """
    text = plain(run_quick().stdout)
    for suite, shown, total in (
        ("ifeval", 30, 97),
        ("gsm8k", 30, 50),
        ("bfcl", 20, 40),
    ):
        needle = f"{suite} sample: n={shown} of {total}, 95 percent range +-"
        assert needle in text, text
    assert text.count(" truncated") >= 3


def test_a_whole_suite_run_does_not_say_sample() -> None:
    """
    A run of every item of a suite prints the margin without "sample".

    :returns: None when the line reads `bfcl: n=40 of 40`.
    :rtype: None
    """
    result = RUNNER.invoke(
        app, ["bench", "eval", "-m", "alpha", "--suite", "bfcl"]
    )
    text = plain(result.stdout)
    assert "bfcl: n=40 of 40, 95 percent range +-" in text, text
    assert "sample" not in text


def test_against_stops_a_suite_that_cannot_reach_the_reference(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    A reference that passed every sample item cannot be reached once the
    candidate fails one: the suite stops at item 1 and says so.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when one item was sent, one row saved and the decision
        printed.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    store_reference(path, True)
    before = len(read_ids(path))
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert result.exit_code == 0, plain(result.output)
    assert len(item_requests(quick_env)) == 1
    assert len(read_ids(path)) == before + 1
    text = plain(result.stdout)
    assert "worse than the reference; stopped early at n=1 of 30" in text


def test_against_stops_when_the_candidate_matches_the_reference(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    A reference that failed every item is matched at the first item.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when one item was sent and the matching text printed.
    :rtype: None
    """
    store_reference(tmp_path / "out" / "eval.csv", False)
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert len(item_requests(quick_env)) == 1
    assert "at least as good on this sample" in plain(result.stdout)


def test_against_without_reference_rows_is_an_error_before_any_request(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    No stored rows of the reference is refused, naming the model.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when exit is 1, the message says there are no stored
        rows and nothing was sent or written.
    :rtype: None
    """
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert result.exit_code == 1
    assert "same items and budget" in result.stderr
    assert "ref" in result.stderr
    assert quick_env.requests == []
    assert not (tmp_path / "out" / "eval.csv").exists()


def test_against_refuses_a_reference_of_other_items_or_another_mode(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    Rows of the reference with another item hash (a changed items file or
    budget) or another mode are not a score to beat.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when each stale reference gives exit 1 with one error
        line that asks for a reference run with the same items and budget, and
        nothing is sent.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    store_reference(path, True, other_hash="0" * 16)
    store_reference(path, True, mode="full")
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert result.exit_code == 1
    lines = plain(result.stderr).splitlines()
    assert len([x for x in lines if x.startswith("error:")]) == 1
    assert "same items and budget" in result.stderr
    assert "--quick" in result.stderr
    assert quick_env.requests == []


def test_against_refuses_a_reference_of_another_server_build(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    A reference run on another build is not a score to beat: one error
    line names both builds and says to run the reference again.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when exit is 1, the line names both builds and no row
        was saved.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    store_reference(path, True, build="b0-old")
    before = len(read_ids(path))
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert result.exit_code == 1
    lines = plain(result.stderr).splitlines()
    assert len([x for x in lines if x.startswith("error:")]) == 1
    assert "b0-old" in result.stderr
    assert BUILD in result.stderr
    assert "run the reference again" in result.stderr
    assert len(item_requests(quick_env)) == 0
    assert len(read_ids(path)) == before


def test_against_refuses_a_reference_of_unknown_build(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    A reference stored without a build cannot be tied to this server, so
    it is refused like reuse does, and the line says the build is unknown.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when exit is 1 and the line says the build is unknown.
    :rtype: None
    """
    store_reference(tmp_path / "out" / "eval.csv", True, build="")
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert result.exit_code == 1
    assert "unknown" in result.stderr
    assert len(item_requests(quick_env)) == 0


def test_against_refuses_when_the_server_build_is_unknown(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A server that reports no build gives no match with any reference.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when exit is 1 and the line says the build is unknown.
    :rtype: None
    """
    store_reference(tmp_path / "out" / "eval.csv", True)
    silent = FakeLLMProvider(known_models=IDS)
    container = make_container(silent)
    monkeypatch.setattr(
        eval_module, "build_container", lambda _settings: container
    )
    result = run_quick("--suite", "gsm8k", "--against", "ref")
    assert result.exit_code == 1
    assert "unknown" in result.stderr
    assert len(item_requests(silent)) == 0


def test_a_run_without_against_scores_every_item(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    Without `--against` a run never stops early, whatever is stored.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when the whole sample was sent.
    :rtype: None
    """
    store_reference(tmp_path / "out" / "eval.csv", True)
    run_quick("--suite", "gsm8k")
    assert len(item_requests(quick_env)) == QUICK_SIZES[EvalSuite.GSM8K]


def test_rows_record_the_mode_and_the_item_hash(tmp_path: Path) -> None:
    """
    A quick run writes `quick` and a full run `full`, each row with a
    non-empty item hash.

    :param Path tmp_path: An empty directory.
    :returns: None when the modes and hashes are as stated.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    run_quick("--suite", "gsm8k")
    RUNNER.invoke(
        app,
        ["bench", "eval", "-m", "alpha", "--suite", "gsm8k", "--limit", "2"],
    )
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["mode"] for r in rows] == ["quick"] * 30 + ["full"] * 2
    assert all(len(r["item_hash"]) == 16 for r in rows)


def test_against_gives_each_model_its_own_early_stop(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    With two models and `--against`, each model is stopped at its own
    first item: the early stop and the reuse count are not shared.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when each model got one item request and one row.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    store_reference(path, True)
    before = len(read_ids(path))
    result = RUNNER.invoke(
        app,
        [
            "bench", "eval", "-m", "alpha", "-m", "beta", "--quick",
            "--suite", "gsm8k", "--against", "ref",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, plain(result.output)
    models = [r.model for r in item_requests(quick_env)]
    assert models == ["id-a", "id-b"]
    assert len(read_ids(path)) == before + 2


def test_against_with_presets_compares_a_preset_with_its_base(
    quick_env: FakeLLMProvider, tmp_path: Path
) -> None:
    """
    With `--presets`, the reference is the base model and the preset entry
    is the candidate: the preset is stopped at its first item.

    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when the preset got one item request, saved as a row
        with its preset name.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    store_reference(path, True, model="id-a")
    result = RUNNER.invoke(
        app,
        [
            "bench", "eval", "-m", "alpha", "--presets", "--quick",
            "--suite", "gsm8k", "--against", "alpha",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, plain(result.output)
    long_requests = [
        r for r in item_requests(quick_env) if r.model == "id-a:long"
    ]
    assert len(long_requests) == 1
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["preset"] for r in rows].count("long") == 1


def test_against_refuses_auto_before_any_request(
    monkeypatch: pytest.MonkeyPatch,
    quick_env: FakeLLMProvider,
    tmp_path: Path,
) -> None:
    """
    `--against` together with `-m auto` is refused in one line, before any
    request, and the CSV keeps its stored rows.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param FakeLLMProvider quick_env: The provider, from the fixture.
    :param Path tmp_path: An empty directory.
    :returns: None when exit is 1, the message is shown and nothing was
        sent or written.
    :rtype: None
    """
    path = tmp_path / "out" / "eval.csv"
    store_reference(path, True)
    before = len(read_ids(path))
    policy = RoutePolicy("alpha", False, ())
    monkeypatch.setattr(
        eval_module, "build_route_policy", lambda _settings: policy
    )
    result = RUNNER.invoke(
        app,
        ["bench", "eval", "-m", "auto", "--quick", "--against", "ref"],
    )
    assert result.exit_code == 1
    assert "--against cannot be used with `-m auto`" in plain(result.output)
    assert quick_env.requests == []
    assert len(read_ids(path)) == before
