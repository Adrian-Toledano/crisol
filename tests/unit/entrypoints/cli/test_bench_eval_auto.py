"""Tests for `crisol bench eval -m auto` (Phase 12).

The command runs through Typer's `CliRunner` on fakes: the policy and the
container replace the builders where `bench_eval` uses them, and every CSV
goes to a temporary directory. No test reads model output.

The file is ordered constants, functions, then tests.
"""

import csv
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner, Result

from crisol.application.evals.results_csv import COLUMNS
from crisol.bootstrap import Container
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    Preset,
)
from crisol.domain.routing import RoutePolicy, RouteRule
from crisol.entrypoints.cli import bench_eval as eval_module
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
IDS = ["id-small", "id-small:long", "id-big"]
RULE_OVER = 200


def make_policy(sticky: bool = False) -> RoutePolicy:
    """
    Build a policy: prompts over `RULE_OVER` characters go to `big`.

    :param bool sticky: The sticky switch.
    :returns: The policy.
    :rtype: RoutePolicy
    """
    rule = RouteRule(RULE_OVER, None, None, "big")
    return RoutePolicy("small", sticky, (rule,))


def make_container(provider: FakeLLMProvider) -> Container:
    """
    Build a container whose registry knows `small` (preset `long`), `big`.

    :param FakeLLMProvider provider: The provider to wire in.
    :returns: The container.
    :rtype: Container
    """
    roles = frozenset(ModelRole)
    specs = [
        ModelSpec(
            "small",
            "id-small",
            roles,
            None,
            presets=(Preset("long", (), None),),
        ),
        ModelSpec("big", "id-big", roles, None),
    ]
    models = [ConfiguredModel("id-small", timedelta(seconds=900), "srv")]
    return Container(
        provider=provider,
        registry=InMemoryRegistry(specs),
        runtime=FakeRuntime(IDS),
        hardware=FakeHardware(HardwareProfile((), 0)),
        model_config=FakeModelConfigSource(models),
    )


def install(
    monkeypatch: pytest.MonkeyPatch,
    provider: FakeLLMProvider,
    policy: RoutePolicy | None,
) -> None:
    """
    Make the command use the fake container and the given policy.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param FakeLLMProvider provider: The provider to wire in.
    :param RoutePolicy | None policy: What the policy builder returns.
    :returns: Nothing.
    :rtype: None
    """
    container = make_container(provider)
    monkeypatch.setattr(
        eval_module, "build_container", lambda _settings: container
    )
    monkeypatch.setattr(
        eval_module, "build_route_policy", lambda _settings: policy
    )


def run_auto(*args: str) -> Result:
    """
    Run `bench eval -m auto --limit 3` with extra arguments.

    :param str args: The extra arguments.
    :returns: The `CliRunner` result.
    :rtype: Result
    """
    return RUNNER.invoke(
        app, ["bench", "eval", "-m", "auto", "--limit", "3", *args]
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    """
    Read the CSV back as dictionaries.

    :param Path path: The file.
    :returns: One dictionary per data row.
    :rtype: list[dict[str, str]]
    """
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def item_models(provider: FakeLLMProvider) -> list[str]:
    """
    List the model of each item request, not the build probes.

    :param FakeLLMProvider provider: The provider that received them.
    :returns: The ids, in order.
    :rtype: list[str]
    """
    return [r.model for r in provider.requests if r.options.max_tokens != 1]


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
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    for name in (
        "CRISOL_CONFIG",
        "CRISOL_PROVIDER",
        "CRISOL_RUNTIME",
        "CRISOL_HARDWARE",
        "CRISOL_DEFAULT_MODEL",
        "CRISOL_THINK",
    ):
        monkeypatch.delenv(name, raising=False)
    csv_path = tmp_path / "out" / "eval.csv"
    monkeypatch.setenv("CRISOL_EVAL_CSV", str(csv_path))
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(tmp_path / "out" / "b.csv"))
    monkeypatch.setenv("CRISOL_BENCH_PROMPTS", str(SHIPPED_PROMPTS))
    return csv_path


def test_each_item_is_sent_to_the_model_the_rules_choose(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With a policy and no sticky mode, the items are split between the two
    models by their prompt length.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when exit is 0 and both ids got requests.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=IDS)
    install(monkeypatch, provider, make_policy())
    result = run_auto()
    assert result.exit_code == 0, result.output
    assert set(item_models(provider)) == {"id-small", "id-big"}


def test_the_csv_keeps_its_header_and_records_auto(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    The rows have the unchanged header, model `auto`, and name the model
    that answered at the start of the detail.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the header is the schema and each row
        is `auto` with a tagged detail.
    :rtype: None
    """
    install(monkeypatch, FakeLLMProvider(known_models=IDS), make_policy())
    assert run_auto().exit_code == 0
    header = eval_files.read_text(encoding="utf-8").splitlines()[0]
    assert tuple(header.split(",")) == COLUMNS
    rows = read_csv(eval_files)
    assert len(rows) == 9
    assert {row["model"] for row in rows} == {"auto"}
    assert all(
        row["detail"].startswith(("[id-small]", "[id-big]", "truncated"))
        for row in rows
    )


def test_each_progress_line_names_the_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The pass or fail line of each item ends with the model that answered.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when every item line ends with a model id.
    :rtype: None
    """
    install(monkeypatch, FakeLLMProvider(known_models=IDS), make_policy())
    text = plain(run_auto().stdout)
    item_lines = [
        ln for ln in text.splitlines() if ln.startswith("  ") and "/" in ln
    ]
    assert len(item_lines) == 9
    assert all(ln.endswith(("-> id-small", "-> id-big")) for ln in item_lines)


def test_sticky_policy_keeps_the_first_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    In sticky mode with a soft rule the model of the first item stays for
    the whole run, as in a real session.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when one id received every item.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=IDS)
    install(monkeypatch, provider, make_policy(sticky=True))
    assert run_auto().exit_code == 0
    assert len(set(item_models(provider))) == 1


def test_suite_and_limit_still_apply(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    `--suite` and `--limit` cut the items as for any model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when only two gsm8k rows exist.
    :rtype: None
    """
    install(monkeypatch, FakeLLMProvider(known_models=IDS), make_policy())
    result = RUNNER.invoke(
        app,
        ["bench", "eval", "-m", "auto", "--suite", "gsm8k", "--limit", "2"],
    )
    assert result.exit_code == 0, result.output
    rows = read_csv(eval_files)
    assert [r["suite"] for r in rows] == ["gsm8k", "gsm8k"]


def test_think_switch_is_recorded_and_sent(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    `--no-think` reaches every request and every row.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the rows say think is false.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=IDS)
    install(monkeypatch, provider, make_policy())
    assert run_auto("--no-think").exit_code == 0
    assert {r["think"] for r in read_csv(eval_files)} == {"false"}
    assert {r.options.think for r in provider.requests} == {False}


def test_presets_expand_other_models_but_not_auto(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    With `--presets`, `auto` stays one entry and `small` adds its preset.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the CSV has rows for `auto`, `id-small`
        and `id-small:long`.
    :rtype: None
    """
    install(monkeypatch, FakeLLMProvider(known_models=IDS), make_policy())
    result = RUNNER.invoke(
        app,
        [
            "bench", "eval", "-m", "auto", "-m", "small", "--presets",
            "--suite", "gsm8k", "--limit", "1",
        ],
    )  # fmt: skip
    assert result.exit_code == 0, result.output
    rows = read_csv(eval_files)
    pairs = [(r["model"], r["preset"]) for r in rows]
    assert pairs == [("auto", ""), ("id-small", ""), ("id-small", "long")]


def test_without_a_routing_block_it_fails_with_one_line(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    No `routing:` block means no run: one plain line, exit 1, no request
    and no file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the message names the block and nothing
        was sent or written.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=IDS)
    install(monkeypatch, provider, None)
    result = run_auto()
    assert result.exit_code == 1
    assert "no routing: block" in result.stderr
    assert len(result.stderr.strip().splitlines()) == 1
    assert provider.requests == []
    assert not eval_files.exists()


def test_a_long_auto_run_asks_first_and_yes_skips_it(
    monkeypatch: pytest.MonkeyPatch, eval_files: Path
) -> None:
    """
    More than 60 items per entry ask first, as for any model; with no
    terminal the command stops, and `--yes` runs it.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path eval_files: The eval CSV path, from the fixture.
    :returns: Nothing. Passes when the run stops without `--yes` and
        writes rows with it.
    :rtype: None
    """
    provider = FakeLLMProvider(known_models=IDS)
    install(monkeypatch, provider, make_policy())
    monkeypatch.setattr(eval_module, "stdin_is_tty", lambda: False)
    stopped = RUNNER.invoke(app, ["bench", "eval", "-m", "auto"])
    assert stopped.exit_code == 1
    assert provider.requests == []
    assert not eval_files.exists()
    done = RUNNER.invoke(
        app, ["bench", "eval", "-m", "auto", "--yes", "--suite", "bfcl"]
    )
    assert done.exit_code == 0, done.output
    assert eval_files.exists()
