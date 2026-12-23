"""Tests for `crisol model pull`.

A catalog, a fake store serving a real GGUF header and a fake hardware
profile take the place of the real ones. Nothing touches the network.

The file is ordered constants, functions, then tests.
"""

import sys
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol.application.model_catalog import ModelCatalog
from crisol.application.model_pull import PullError
from crisol.config.settings import Settings
from crisol.domain.errors import ConfigError, ModelStoreError
from crisol.domain.hardware import GpuInfo, HardwareProfile
from crisol.domain.model_files import Mirror, ModelSource, Progress
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings
from crisol.domain.ports import HardwareDetector, ModelStore
from crisol.domain.sizes import MIB
from crisol.entrypoints.cli import model_pull as model_module
from crisol.entrypoints.cli.main import app
from crisol.entrypoints.cli.model_pull import available_bytes, ram_bytes
from crisol.infrastructure.fakes.hardware import FakeHardware
from crisol.infrastructure.fakes.model_store import FakeModelStore
from tests.unit.infrastructure.gguf.writer import (
    TYPE_STRING,
    TYPE_U32,
    Entry,
    write_gguf,
)

RUNNER = CliRunner()
MODEL_ID = "qwen3-8b-q4_k_m"
SOURCE = ModelSource("org/repo", "a.gguf")
ENTRIES: list[Entry] = [
    ("general.architecture", TYPE_STRING, "qwen3"),
    ("qwen3.block_count", TYPE_U32, 4),
    ("qwen3.context_length", TYPE_U32, 4096),
    ("qwen3.embedding_length", TYPE_U32, 512),
    ("qwen3.attention.head_count", TYPE_U32, 8),
    ("qwen3.attention.head_count_kv", TYPE_U32, 2),
]
GPU_MIB = 64 * 1024


def make_catalog(
    flags: tuple[str, ...], with_source: bool, file: str = "a.gguf"
) -> ModelCatalog:
    """
    Build a catalog with one model.

    :param tuple[str, ...] flags: The model's extra flags.
    :param bool with_source: Whether the model has a source.
    :param str file: The model's file name.
    :returns: The catalog.
    :rtype: ModelCatalog
    """
    spec = ModelSpec(
        alias=MODEL_ID,
        runtime_id=MODEL_ID,
        roles=frozenset({ModelRole.CHAT}),
        context_length=16384,
        file=file,
        source=SOURCE if with_source else None,
        flags=flags,
    )
    return ModelCatalog((spec,), SharedSettings(base="llama-server"))


def make_profile(vram_mb: int | None) -> HardwareProfile:
    """
    Build a hardware profile with one GPU, or none.

    :param int | None vram_mb: The GPU's VRAM in MiB; None for no GPU.
    :returns: The profile.
    :rtype: HardwareProfile
    """
    if vram_mb is None:
        return HardwareProfile((), 0)
    gpu = GpuInfo(0, "Test GPU", vram_mb, 0, None, ())
    return HardwareProfile((gpu,), 16384)


def install(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    content: bytes | None = None,
    flags: tuple[str, ...] = (),
    vram_mb: int | None = GPU_MIB,
    with_source: bool = True,
    file: str = "a.gguf",
) -> FakeModelStore:
    """
    Put the catalog, a seeded fake store and a hardware fake in place.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :param bytes | None content: What the source serves; None serves a
        valid GGUF header followed by fake tensor bytes.
    :param tuple[str, ...] flags: The model's extra flags.
    :param int | None vram_mb: The detected VRAM in MiB; None for no GPU.
    :param bool with_source: Whether the model has a source.
    :param str file: The model's file name.
    :returns: The store, to look at its files.
    :rtype: FakeModelStore
    """
    if content is None:
        header = write_gguf(tmp_path / "m.gguf", ENTRIES).read_bytes()
        content = header + b"\0" * 4096
    store = FakeModelStore()
    store.seed_remote(SOURCE, content)

    def catalog(settings: Settings) -> ModelCatalog:
        assert isinstance(settings, Settings)
        return make_catalog(flags, with_source, file)

    def build_store(
        settings: Settings, provider: str | None = None
    ) -> ModelStore:
        assert isinstance(settings, Settings)
        assert provider in (None, "huggingface")
        return store

    def hardware(settings: Settings) -> HardwareDetector:
        assert isinstance(settings, Settings)
        return FakeHardware(make_profile(vram_mb))

    monkeypatch.setattr(model_module, "build_model_catalog", catalog)
    monkeypatch.setattr(model_module, "build_model_store", build_store)
    monkeypatch.setattr(model_module, "build_hardware", hardware)
    return store


def pull(*options: str) -> tuple[int, str]:
    """
    Run `crisol model pull` on the test model.

    :param str options: Extra command-line options.
    :returns: The exit code and the output (standard error included).
    :rtype: tuple[int, str]
    """
    result = RUNNER.invoke(app, ["model", "pull", MODEL_ID, "--yes", *options])
    return result.exit_code, result.output


def pull_asking(answer: str, *options: str) -> tuple[int, str]:
    """
    Run `crisol model pull` without --yes, typing an answer.

    :param str answer: What the user types at the question.
    :param str options: Extra command-line options.
    :returns: The exit code and the output (standard error included).
    :rtype: tuple[int, str]
    """
    result = RUNNER.invoke(
        app, ["model", "pull", MODEL_ID, *options], input=f"{answer}\n"
    )
    return result.exit_code, result.output


def test_a_model_that_fits_is_checked_then_downloaded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The fit check prints first, then the file is downloaded with progress.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the verdict "fits" comes
        before "100%", and the file is listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull()
    assert code == 0
    assert output.index("fits") < output.index("100%")
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_a_model_that_does_not_fit_is_refused(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    No fit and no --force: the verdict, a pointer to --force, no download.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the output says it does not
        fit and names --force, and nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull("--vram", "1MiB")
    assert code == 1
    assert "does not fit" in output
    assert "--force" in output
    assert store.files() == ()


def test_force_downloads_a_model_that_does_not_fit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --force prints the warning and downloads anyway.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the warning is printed and
        the file is listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull("--vram", "1MiB", "--force")
    assert code == 0
    assert "does not fit" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_dry_run_checks_and_downloads_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --dry-run prints the verdict and stops.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the verdict is printed, there
        is no progress and no file.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull("--dry-run")
    assert code == 0
    assert "fits" in output
    assert "100%" not in output
    assert store.files() == ()


def test_dry_run_of_a_model_that_does_not_fit_exits_with_1(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A dry run answers the same question as the real pull, with the same
    exit code, so a script can rely on it.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull("--dry-run", "--vram", "1MiB")
    assert code == 1
    assert "does not fit" in output
    assert store.files() == ()


def test_dry_run_with_force_exits_with_0(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --force accepts a model that does not fit; --dry-run still downloads
    nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0 and nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, _ = pull("--dry-run", "--force", "--vram", "1MiB")
    assert code == 0
    assert store.files() == ()


def test_force_without_vram_needs_no_gpu(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --force does not look for a GPU, so it works on a machine without one.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the output says the check
        was skipped and the file is listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=None)
    code, output = pull("--force")
    assert code == 0
    assert "skipped" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_dry_run_with_force_needs_no_gpu(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A forced dry run has nothing to check against, and says so.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0 and nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=None)
    code, output = pull("--dry-run", "--force")
    assert code == 0
    assert "skipped" in output
    assert store.files() == ()


def test_force_does_not_skip_the_source_file_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A source file that is not the model file is refused even with --force.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, `model set` is named and
        nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=None, file="b.gguf")
    code, output = pull("--force")
    assert code == 1
    assert "model set" in output
    assert store.files() == ()


def test_the_detected_vram_is_used_without_vram(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With no --vram the first GPU's total VRAM is the budget.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when a 1 MiB GPU refuses the model.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=1)
    code, output = pull()
    assert code == 1
    assert "does not fit" in output
    assert store.files() == ()


def test_vram_replaces_the_detected_vram(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --vram checks against other hardware, whatever this machine has.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when a 1 MiB GPU plus --vram 64GiB downloads.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=1)
    code, _ = pull("--vram", "64GiB")
    assert code == 0
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_no_gpu_and_no_vram_is_an_error_that_names_vram(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Without a GPU there is no budget to check; the message says what to do.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, --vram is named and nothing
        was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=None)
    code, output = pull()
    assert code == 1
    assert "--vram <size>, for example --vram 8GiB" in output
    assert store.files() == ()


def test_a_cpu_moe_model_prints_the_not_estimated_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--n-cpu-moe` is never blocked silently: the message says it was not
    estimated, and the download goes on.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, "not estimated" and
        "--n-cpu-moe" are printed even on a 1 MiB budget, and the file is
        listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, flags=("--n-cpu-moe", "28"))
    code, output = pull("--vram", "1MiB")
    assert code == 0
    assert "not estimated" in output
    assert "--n-cpu-moe" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_a_header_that_cannot_be_read_stops_the_pull(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A file that is not a GGUF is an error, not a silent skip of the check.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the file is named and
        nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, content=b"x" * 2048)
    code, output = pull()
    assert code == 1
    assert "a.gguf" in output
    assert store.files() == ()


def test_force_skips_a_check_that_cannot_be_made(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With --force an unreadable header is a warning, and the file comes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the output says the check
        was skipped and the file is listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, content=b"x" * 2048)
    code, output = pull("--force")
    assert code == 0
    assert "fit check skipped (--force without --vram)" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_different_cache_types_are_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    K and V cache types must agree; the message comes from the fit check.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, "cache types differ" is
        printed and nothing was downloaded.
    :rtype: None
    """
    flags = ("--cache-type-k", "q8_0")
    store = install(monkeypatch, tmp_path, flags=flags)
    code, output = pull()
    assert code == 1
    assert "cache types differ" in output
    assert store.files() == ()


def test_a_model_without_a_source_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    There is nothing to pull from; the message names the model.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and "no source" is printed.
    :rtype: None
    """
    install(monkeypatch, tmp_path, with_source=False)
    code, output = pull()
    assert code == 1
    assert "no source" in output
    assert MODEL_ID in output


def test_an_unknown_model_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    An id that is not registered points at `crisol model list`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and the output names the id
        and the list command.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "pull", "nope"])
    assert result.exit_code == 1
    assert "nope" in result.output
    assert "crisol model list" in result.output


def test_a_bad_vram_size_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --vram without a unit is rejected before anything is fetched.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the bad text is named and
        nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull("--vram", "8")
    assert code == 1
    assert "'8'" in output
    assert store.files() == ()


def test_progress_prints_one_line_per_whole_percent(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    On a terminal, several updates in the same percent print once.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when updates at 0, 5, 5, 5, 10 and 100
        percent print four progress lines and then the summary.
    :rtype: None
    """
    counts = [0, 5, 5, 5, 10, 100]
    updates = iter(Progress("a.gguf", count, 100) for count in counts)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    model_module.show_progress(updates, SOURCE)
    output = capsys.readouterr().out
    lines = [part for part in output.split("\r") if part]
    assert [
        line.split(":")[1].split("%")[0].strip() for line in lines[:4]
    ] == [
        "0",
        "5",
        "10",
        "100",
    ]
    assert len(lines) == 4
    assert lines[-1].endswith("downloaded a.gguf\n")


def test_progress_off_a_terminal_prints_a_line_per_ten_percent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """
    Piped output gets whole lines, at most one per ten percent.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :returns: Nothing. Passes when 101 updates give lines for 0, 10, 20 up
        to 100 percent and the summary, with no carriage return.
    :rtype: None
    """
    updates = iter(Progress("a.gguf", count, 100) for count in range(101))
    model_module.show_progress(updates, SOURCE)
    output = capsys.readouterr().out
    lines = output.splitlines()
    assert "\r" not in output
    assert len(lines) == 12
    assert lines[1].startswith("a.gguf: 10%")
    assert lines[-2].startswith("a.gguf: 100%")
    assert lines[-1] == "downloaded a.gguf"


def test_progress_on_a_terminal_ends_the_redrawn_line_before_the_summary(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    On a terminal the summary starts on a fresh line.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the output ends with a newline, then
        the summary line.
    :rtype: None
    """
    updates = iter([Progress("a.gguf", 100, 100)])
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    model_module.show_progress(updates, SOURCE)
    output = capsys.readouterr().out
    assert output.endswith("\ndownloaded a.gguf\n")


def test_cpu_backend_checks_against_the_system_ram(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With `backend: cpu` a machine with no GPU has a budget: its RAM, and
    the refusal names RAM.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when 1 MiB of RAM refuses the model and the
        output names RAM.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, vram_mb=None)

    def hardware(_settings: Settings) -> HardwareDetector:
        return FakeHardware(HardwareProfile((), 1))

    monkeypatch.setattr(model_module, "build_hardware", hardware)
    monkeypatch.setenv("CRISOL_BACKEND", "cpu")
    code, output = pull()
    assert code == 1
    assert "does not fit" in output
    assert "RAM" in output
    assert store.files() == ()


def test_the_vram_help_mentions_the_ram_budget() -> None:
    """
    The `--vram` help tells what it does on the CPU backend.

    :returns: Nothing. Passes when the help names the CPU backend, RAM and
        the 80 percent budget.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "pull", "--help"])
    flat = " ".join(result.output.replace("│", " ").split())
    assert "CPU backend" in flat
    assert "total RAM" in flat
    assert "80 percent" in flat


def test_the_licence_is_shown_before_the_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The card's licence is printed, then the download starts.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the licence comes before "100%" and a
        checked licence has no warning.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "apache-2.0")
    code, output = pull()
    assert code == 0
    assert output.index("apache-2.0") < output.index("100%")
    assert "warning" not in output


def test_an_unchecked_licence_gets_a_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A licence outside the checked list is shown with the warning.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the output names the licence and warns.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "gemma")
    code, output = pull()
    assert code == 0
    assert "gemma" in output
    assert "responsibility" in output


def test_a_card_that_cannot_be_read_is_an_unknown_licence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    No card to read: "licence unknown" and the warning, and the pull goes
    on with --yes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the output says unknown and warns, and
        the file is downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull()
    assert code == 0
    assert "licence unknown" in output
    assert "responsibility" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_the_pull_asks_and_downloads_on_yes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Without --yes the licence is followed by a question; "y" continues.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the file is downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, output = pull_asking("y")
    assert code == 0
    assert "Continue" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_the_pull_stops_on_no(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Answering "n" to the question downloads nothing and exits with 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and the store is empty.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, _ = pull_asking("n")
    assert code == 1
    assert store.files() == ()


def test_the_pull_stops_at_the_end_of_input(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With empty standard input the question gets no answer: the pull stops
    with the same message as for "n", not with a bare abort.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the message says nothing was
        downloaded and the store is empty.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    result = RUNNER.invoke(app, ["model", "pull", MODEL_ID], input="")
    assert result.exit_code == 1
    assert "nothing was downloaded" in result.output
    assert store.files() == ()


def test_yes_skips_the_question(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With --yes the licence is printed and no question is asked.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when "Continue" is not in the output.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, output = pull()
    assert code == 0
    assert "Continue" not in output


def test_a_dry_run_shows_the_licence_and_asks_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --dry-run prints the licence but asks nothing and downloads nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the licence is shown, there
        is no question and the store is empty.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, output = pull_asking("", "--dry-run")
    assert code == 0
    assert "mit" in output
    assert "Continue" not in output
    assert store.files() == ()


def test_a_dry_run_of_an_unchecked_licence_warns_and_asks_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --dry-run with a licence Crisol has not checked shows the warning, asks
    nothing and downloads nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the licence and the warning
        are shown, there is no question and the store is empty.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "gemma")
    code, output = pull_asking("", "--dry-run")
    assert code == 0
    assert "gemma" in output
    assert "responsibility" in output
    assert "Continue" not in output
    assert store.files() == ()


def test_a_model_that_does_not_fit_is_refused_before_the_licence(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The refusal for a model that does not fit comes before the licence
    and the question.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and no question was asked.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, output = pull_asking("y", "--vram", "1MiB")
    assert code == 1
    assert "Continue" not in output


def test_the_yes_help_says_it_skips_the_licence_question() -> None:
    """
    The `--yes` option is documented in the pull help.

    :returns: Nothing. Passes when the help names --yes and the licence.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "pull", "--help"])
    flat = " ".join(result.output.replace("│", " ").split())
    assert "--yes" in flat
    assert "licence" in flat


def test_vram_is_scaled_to_exact_bytes() -> None:
    """
    The `--vram` text becomes its exact size in bytes, whatever is
    detected.

    :returns: Nothing. Passes when "8GiB" gives 8 * 1024**3 and "512MiB"
        gives 512 * MIB.
    :rtype: None
    """
    settings = Settings()
    assert available_bytes(settings, "8GiB") == 8 * 1024**3
    assert available_bytes(settings, "512MiB") == 512 * MIB


def test_the_first_gpu_total_is_the_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    With two GPUs of different VRAM the first one's total is the budget.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the budget is the first GPU's VRAM in
        bytes, not the second's nor the sum.
    :rtype: None
    """
    gpus = (
        GpuInfo(0, "First", 8192, 0, None, ()),
        GpuInfo(1, "Second", 24576, 0, None, ()),
    )

    def hardware(_settings: Settings) -> HardwareDetector:
        return FakeHardware(HardwareProfile(gpus, 16384))

    monkeypatch.setattr(model_module, "build_hardware", hardware)
    assert available_bytes(Settings(), None) == 8192 * MIB


def test_ram_in_mib_is_scaled_and_unreadable_ram_is_refused() -> None:
    """
    Detected RAM becomes bytes; a reading below 1 MiB is an error.

    :returns: Nothing. Passes when 1 gives MIB, 16384 gives 16384 * MIB
        and 0 raises PullError that names --vram.
    :rtype: None
    """
    assert ram_bytes(1) == MIB
    assert ram_bytes(16384) == 16384 * MIB
    with pytest.raises(PullError, match="pass --vram <size>"):
        ram_bytes(0)


def test_an_empty_answer_to_the_question_means_no(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Pressing Enter at the question takes the default, which is no.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the message says nothing
        was downloaded and the store is empty.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, output = pull_asking("")
    assert code == 1
    assert "Continue with the download? [y/N]" in output
    assert "stopped at the licence: nothing was downloaded" in output
    assert store.files() == ()


def test_a_store_failure_while_downloading_is_a_clean_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A ModelStoreError from the download exits with 1 and a message.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the output holds the error
        text and no traceback, and the exception is only the exit.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")

    def download(_source: ModelSource) -> Iterator[Progress]:
        raise ModelStoreError("disk is full")

    monkeypatch.setattr(store, "download", download)
    result = RUNNER.invoke(app, ["model", "pull", MODEL_ID, "--yes"])
    assert result.exit_code == 1
    assert "error: disk is full" in result.output
    assert "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)


def test_a_store_that_cannot_be_built_is_a_clean_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A ModelStoreError while building the store exits with 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the output holds the error
        text and no traceback.
    :rtype: None
    """
    install(monkeypatch, tmp_path)

    def build_store(
        _settings: Settings, _provider: str | None = None
    ) -> ModelStore:
        raise ModelStoreError("no models folder")

    monkeypatch.setattr(model_module, "build_model_store", build_store)
    result = RUNNER.invoke(app, ["model", "pull", MODEL_ID, "--yes"])
    assert result.exit_code == 1
    assert "error: no models folder" in result.output
    assert "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)


def test_a_config_error_is_a_clean_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A ConfigError while reading the models file exits with 1.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, the output holds the error
        text and no traceback.
    :rtype: None
    """
    install(monkeypatch, tmp_path)

    def catalog(_settings: Settings) -> ModelCatalog:
        raise ConfigError("models.yaml is invalid")

    monkeypatch.setattr(model_module, "build_model_catalog", catalog)
    result = RUNNER.invoke(app, ["model", "pull", MODEL_ID, "--yes"])
    assert result.exit_code == 1
    assert "error: models.yaml is invalid" in result.output
    assert "Traceback" not in result.output
    assert isinstance(result.exception, SystemExit)


def test_without_options_the_pull_checks_asks_and_downloads_on_yes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Every flag is off by default: the check, the question, the download.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when a model that fits is asked about,
        answering no downloads nothing, and answering yes downloads it.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    store.seed_licence(SOURCE, "mit")
    code, output = pull_asking("n")
    assert code == 1
    assert "nothing was downloaded" in output
    assert store.files() == ()
    code, _ = pull_asking("y")
    assert code == 0
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_without_force_a_model_that_does_not_fit_is_not_downloaded(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    --force is off by default, even when the user says yes at the question.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and nothing was downloaded.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, _ = pull_asking("y", "--vram", "1MiB")
    assert code == 1
    assert store.files() == ()


def test_force_with_vram_skips_a_header_that_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    With --force and --vram, an unreadable header is only a warning.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0, the output starts a warning
        and the file is listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path, content=b"x" * 2048)
    code, output = pull("--force", "--vram", "64GiB")
    assert code == 0
    assert "warning: " in output
    assert "fit check skipped (--force)" in output
    assert [f.name for f in store.files()] == ["a.gguf"]


def test_progress_on_a_terminal_redraws_one_line_from_the_first_percent(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Each whole percent is drawn over the last, with no newline between.

    :param pytest.CaptureFixture[str] capsys: The pytest fixture.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when updates at 1, 2 and 3 percent give
        three redraws and the only newlines are the ones before the
        summary and after it.
    :rtype: None
    """
    counts = [1, 2, 3]
    updates = iter(Progress("a.gguf", count, 100) for count in counts)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    model_module.show_progress(updates, SOURCE)
    output = capsys.readouterr().out
    assert output.count("\r") == 3
    assert output.count("\n") == 2


def install_mirror(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    licences: tuple[str | None, str | None],
) -> tuple[FakeModelStore, FakeModelStore]:
    """
    Put a Hugging Face store and a ModelScope store in place.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :param tuple[str | None, str | None] licences: The licence tag of the
        ModelScope card, then of the Hugging Face card; None for no tag.
    :returns: The Hugging Face store and the ModelScope store.
    :rtype: tuple[FakeModelStore, FakeModelStore]
    """
    hugging_face = install(monkeypatch, tmp_path)
    scoped = FakeModelStore()
    scoped_source = SOURCE.for_provider("modelscope")
    content = hugging_face.read_head(SOURCE, 1 << 20)
    scoped.seed_remote(scoped_source, content)
    scoped.seed_licence(scoped_source, licences[0])
    hugging_face.seed_licence(SOURCE, licences[1])
    asked: list[str] = []

    def build_store(
        settings: Settings, provider: str | None = None
    ) -> ModelStore:
        chosen = provider or settings.model_provider
        asked.append(chosen)
        return scoped if chosen == "modelscope" else hugging_face

    monkeypatch.setattr(model_module, "build_model_store", build_store)
    return hugging_face, scoped


def test_provider_modelscope_downloads_from_the_modelscope_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--provider modelscope` pulls through the ModelScope store, with the
    ModelScope view of the source.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the file lands in the ModelScope store
        only.
    :rtype: None
    """
    hugging_face, scoped = install_mirror(
        monkeypatch, tmp_path, ("apache-2.0", "apache-2.0")
    )
    code, _ = pull("--provider", "modelscope")
    assert code == 0
    assert [f.name for f in scoped.files()] == ["a.gguf"]
    assert hugging_face.files() == ()


def test_the_provider_setting_is_the_default_provider(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Without `--provider`, `model_provider` decides.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the setting picks ModelScope, and the
        flag picks Hugging Face against it.
    :rtype: None
    """
    hugging_face, scoped = install_mirror(
        monkeypatch, tmp_path, ("apache-2.0", "apache-2.0")
    )
    monkeypatch.setenv("CRISOL_MODEL_PROVIDER", "modelscope")
    code, _ = pull()
    assert code == 0
    assert [f.name for f in scoped.files()] == ["a.gguf"]
    code, _ = pull("--provider", "huggingface")
    assert code == 0
    assert [f.name for f in hugging_face.files()] == ["a.gguf"]


def test_an_unknown_provider_is_a_clean_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A provider that does not exist names the valid ones and downloads
    nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the exit code is 1 and both providers
        are listed.
    :rtype: None
    """
    store = install(monkeypatch, tmp_path)
    code, output = pull("--provider", "nowhere")
    assert code == 1
    assert "huggingface" in output
    assert "modelscope" in output
    assert store.files() == ()


def test_a_mirror_pull_shows_both_licences_and_warns_when_they_differ(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The mirror's licence and the original's are both printed, before the
    download, with a warning when they differ.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when both are named, the warning comes before
        the progress and the pull still goes on with --yes.
    :rtype: None
    """
    install_mirror(monkeypatch, tmp_path, ("apache-2.0", "gemma"))
    code, output = pull("--provider", "modelscope")
    assert code == 0
    assert "modelscope: apache-2.0" in output
    assert "huggingface: gemma" in output
    assert output.index("differ") < output.index("100%")


def test_a_mirror_pull_with_an_unknown_original_licence_goes_on(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    An original card with no readable licence is unknown, not an error.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the output says unknown and the file is
        downloaded.
    :rtype: None
    """
    _, scoped = install_mirror(monkeypatch, tmp_path, ("apache-2.0", None))
    code, output = pull("--provider", "modelscope")
    assert code == 0
    assert "huggingface: unknown" in output
    assert [f.name for f in scoped.files()] == ["a.gguf"]


def test_a_guessed_mirror_without_a_pin_warns_before_the_download(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A ModelScope pull of an unpinned source says the repo is guessed.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the warning names the pin command and
        comes before the download summary.
    :rtype: None
    """
    install_mirror(monkeypatch, tmp_path, ("apache-2.0", "apache-2.0"))
    code, output = pull("--provider", "modelscope")
    assert code == 0
    assert "unpinned, the mirror repo is guessed" in output
    assert f"crisol model pin {MODEL_ID}" in output
    assert output.index("unpinned") < output.index("downloaded a.gguf")


def use_source(monkeypatch: pytest.MonkeyPatch, source: ModelSource) -> None:
    """
    Make the catalog's one model carry another source.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param ModelSource source: The source the model should have.
    :returns: Nothing.
    :rtype: None
    """
    base = make_catalog((), True)
    spec = replace(base.specs[0], source=source)

    def catalog(settings: Settings) -> ModelCatalog:
        assert isinstance(settings, Settings)
        return ModelCatalog((spec,), base.shared)

    monkeypatch.setattr(model_module, "build_model_catalog", catalog)


def test_a_dry_run_of_a_guessed_mirror_still_warns(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The warning is printed even when nothing is downloaded.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when --dry-run prints the warning.
    :rtype: None
    """
    install_mirror(monkeypatch, tmp_path, ("apache-2.0", "apache-2.0"))
    code, output = pull("--provider", "modelscope", "--dry-run")
    assert code == 0
    assert "unpinned, the mirror repo is guessed" in output


@pytest.mark.parametrize(
    "source",
    [
        "pinned",
        replace(SOURCE, mirrors=(Mirror("modelscope", "org/repo", "master"),)),
    ],
    ids=["pinned", "mirror-listed"],
)
def test_a_pinned_or_listed_mirror_pull_prints_no_warning(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    source: ModelSource | str,
) -> None:
    """
    A pin, or a mirror the models file names, silences the warning.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :param ModelSource | str source: A source with a mirror entry, or
        "pinned" for the source with the digest the mirror declares.
    :returns: Nothing. Passes when the dry run prints no warning.
    :rtype: None
    """
    _, scoped = install_mirror(
        monkeypatch, tmp_path, ("apache-2.0", "apache-2.0")
    )
    if isinstance(source, str):
        digest = scoped.inspect(SOURCE.for_provider("modelscope")).sha256
        source = replace(SOURCE, sha256=digest)
    use_source(monkeypatch, source)
    code, output = pull("--provider", "modelscope", "--dry-run")
    assert code == 0
    assert "unpinned" not in output


def test_a_hugging_face_pull_has_no_unpinned_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The default provider needs no pin to be trusted as before.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the output has no such warning.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    code, output = pull()
    assert code == 0
    assert "unpinned" not in output
