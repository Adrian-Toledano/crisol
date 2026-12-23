"""Tests for `crisol model list|show`.

They put a catalog and a fake store in place of the real ones, and point
the bench CSV at a temporary file.

The file is ordered constants, functions, then tests.
"""

import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import typer.main
from typer.testing import CliRunner

from crisol.application.model_catalog import ModelCatalog
from crisol.config.settings import Settings
from crisol.domain.bench import BenchResult
from crisol.domain.chat import Timings
from crisol.domain.model_files import ModelSource
from crisol.domain.models import ModelRole, ModelSpec, Preset, SharedSettings
from crisol.domain.ports import ModelStore
from crisol.entrypoints.cli import model as model_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.model_store import FakeModelStore
from tests.unit.csv_support import append_results

RUNNER = CliRunner()
BASE_ID = "qwen3-8b-q4_k_m"
SOURCE = ModelSource("org/repo", "a.gguf")
CONTENT = b"x" * 2048


def make_catalog() -> ModelCatalog:
    """
    Build a catalog with one model that has a preset.

    :returns: The catalog.
    :rtype: ModelCatalog
    """
    spec = ModelSpec(
        alias=BASE_ID,
        runtime_id=BASE_ID,
        roles=frozenset({ModelRole.CHAT}),
        context_length=16384,
        file="a.gguf",
        presets=(Preset("long", (), 32768, 300),),
    )
    return ModelCatalog((spec,), SharedSettings(base="llama-server", ttl=900))


def make_store(present: bool) -> FakeModelStore:
    """
    Build a fake store, with `a.gguf` downloaded or not.

    :param bool present: Whether the file is on disk.
    :returns: The store.
    :rtype: FakeModelStore
    """
    store = FakeModelStore()
    if present:
        store.seed_remote(SOURCE, CONTENT)
        for _progress in store.download(SOURCE):
            pass
    return store


def install(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    present: bool = True,
) -> Path:
    """
    Make the commands use the catalog, the fake store and a temp CSV.

    The config check of `model list` is switched off here: it reads real
    files and has its own tests in `test_model_list_config.py`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :param bool present: Whether `a.gguf` is on disk.
    :returns: The bench CSV path the commands read.
    :rtype: Path
    """
    csv_path = tmp_path / "bench.csv"
    monkeypatch.setenv("CRISOL_BENCH_CSV", str(csv_path))

    def catalog(_settings: Settings) -> ModelCatalog:
        return make_catalog()

    def store(_settings: Settings) -> ModelStore:
        return make_store(present)

    monkeypatch.setattr(model_module, "build_model_catalog", catalog)
    monkeypatch.setattr(model_module, "build_model_store", store)
    monkeypatch.setattr(model_module, "report_config_state", lambda _s: None)
    return csv_path


def bench_row(model: str, gen_tps: float) -> BenchResult:
    """
    Build one bench result.

    :param str model: The runtime id.
    :param float gen_tps: Generation speed.
    :returns: The result.
    :rtype: BenchResult
    """
    timings = Timings(100.0, gen_tps, timedelta(milliseconds=250))
    at = datetime(2026, 12, 1, tzinfo=UTC)
    return BenchResult(model, "short", timings, 5000, "abc", at)


def test_model_help_lists_the_commands() -> None:
    """
    `crisol model --help` lists exactly add, apply, list, pin, pull, remove,
    route, set and show.

    :returns: Nothing. Passes when exit code is 0, the registered commands
        are exactly those nine and each is a line of the help table.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "--help"])
    assert result.exit_code == 0
    group = typer.main.get_group(model_module.model_app)
    assert sorted(group.commands) == [
        "add",
        "apply",
        "list",
        "pin",
        "pull",
        "remove",
        "route",
        "set",
        "show",
    ]
    lines = [
        line.strip("│ ").split()[:1] for line in result.output.splitlines()
    ]
    for name in (
        "add",
        "apply",
        "list",
        "pin",
        "pull",
        "remove",
        "set",
        "show",
    ):
        assert [name] in lines


def test_model_help_keeps_the_command_order() -> None:
    """
    `crisol model --help` lists the commands in the order they are shown.

    :returns: Nothing. A pass means the registered order is route, list,
        show, pull, pin, add, set, remove, apply.
    :rtype: None
    """
    group = typer.main.get_group(model_module.model_app)
    expected = [
        "route",
        "list",
        "show",
        "pull",
        "pin",
        "add",
        "set",
        "remove",
        "apply",
    ]
    assert list(group.commands) == expected


def test_list_prints_a_row_for_the_base_and_the_preset(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `model list` shows the base and `base:preset`, with the file present.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when both ids and "present" are printed.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "list"])
    assert result.exit_code == 0
    ids = [line.split()[0] for line in result.output.splitlines()]
    assert ids == ["ID", BASE_ID, f"{BASE_ID}:long"]
    assert "present" in result.output


def test_list_says_missing_when_the_file_is_not_on_disk(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A file the store does not list is shown as missing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when "missing" is printed and "present" not.
    :rtype: None
    """
    install(monkeypatch, tmp_path, present=False)
    result = RUNNER.invoke(app, ["model", "list"])
    assert "missing" in result.output
    assert "present" not in result.output


def test_show_prints_the_parameters_and_the_bench_numbers(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `model show <preset id>` prints the merged parameters, and the bench
    rows of that id only.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the merged context and the preset's own
        bench row are printed, and the base's row is not.
    :rtype: None
    """
    csv_path = install(monkeypatch, tmp_path)
    preset_id = f"{BASE_ID}:long"
    append_results(csv_path, [bench_row(preset_id, 41.5)])
    append_results(csv_path, [bench_row(BASE_ID, 99.5)])
    result = RUNNER.invoke(app, ["model", "show", preset_id])
    assert result.exit_code == 0
    assert "context length: 32768" in result.output
    assert "41.5 tok/s generation" in result.output
    assert "99.5" not in result.output


def test_show_with_no_bench_file_says_no_runs_yet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A missing bench.csv is not an error for `show`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit code is 0 and the line is printed.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "show", BASE_ID])
    assert result.exit_code == 0
    assert "no bench runs yet" in result.output


def test_show_unknown_id_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    An id that is not registered exits with code 1 and points at `list`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit code is 1 and the message names
        the id and the list command.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "show", f"{BASE_ID}:nope"])
    assert result.exit_code == 1
    assert f"{BASE_ID}:nope" in result.output
    assert "crisol model list" in result.output


def test_show_malformed_id_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    An id with a bad character exits with code 1 and no traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit code is 1 and the id is named.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "show", "bad/id"])
    assert result.exit_code == 1
    assert "bad/id" in result.output


def test_show_reports_a_broken_bench_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A bench.csv that cannot be read exits with code 1 naming the file.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit code is 1 and the file is named.
    :rtype: None
    """
    csv_path = install(monkeypatch, tmp_path)
    csv_path.write_text("at,model\nbad,m\n", encoding="utf-8")
    result = RUNNER.invoke(app, ["model", "show", BASE_ID])
    assert result.exit_code == 1
    assert "bench.csv" in result.output


def test_show_reads_a_bench_file_in_the_old_format(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A bench.csv with the 8-column header still shows its rows.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit code is 0 and the fixture's
        generation speed is printed.
    :rtype: None
    """
    csv_path = install(monkeypatch, tmp_path)
    fixture = Path(__file__).parents[3] / "fixtures" / "bench_old_format.csv"
    shutil.copy(fixture, csv_path)
    result = RUNNER.invoke(app, ["model", "show", BASE_ID])
    assert result.exit_code == 0
    assert "tok/s generation" in result.output
    assert "40.1" in result.output
