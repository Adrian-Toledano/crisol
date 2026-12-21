"""Tests for the composition of the perf tools in `bootstrap.py`.

Nothing here uses the GPU, a port or the user's folders: the hardware is
scripted, the port probe is recorded, the waits are skipped and every
file lives in `tmp_path`.

The file is ordered constants, functions, then tests.
"""

import re
import shutil
import sys
import time
import types
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from functools import partial
from pathlib import Path

import pytest

from crisol import __version__, bootstrap
from crisol.application.perf.perf_parts import PerfParts
from crisol.application.ui import UI_HOST, UI_PORT
from crisol.config.settings import Settings
from crisol.entrypoints.cli.perf_tools import PerfTools, assemble_perf_tools
from crisol.infrastructure.perf.system import read_git_sha
from tests.unit.application.perf.perf_support import ScriptedHardware
from tests.unit.bootstrap_support import patch_bootstrap

REPO = Path(__file__).parents[2]
FOREIGN_LIMIT_MB = 1000
DESKTOP_MB = 700
GAME_MB = 1500


def perf_settings(tmp_path: Path, **changes: object) -> Settings:
    """
    Build settings whose files live in `tmp_path`.

    :param Path tmp_path: The scratch folder.
    :param object changes: Settings to replace.
    :returns: The settings.
    :rtype: Settings
    """
    values: dict[str, object] = {
        "perf_dir": tmp_path / "perf",
        "models_file": tmp_path / "models.yaml",
        "llama_swap_config": tmp_path / "deploy" / "llama-swap.yaml",
        "bench_prompts": REPO / "config" / "bench" / "prompts.yaml",
    }
    return Settings(**(values | changes))  # type: ignore[arg-type]


def entry(argv: Sequence[str], env: Mapping[str, str]) -> None:
    """
    Stand in for the in-process command entry.

    :param Sequence[str] argv: Ignored.
    :param Mapping[str, str] env: Ignored.
    :returns: Nothing.
    :rtype: None
    """
    del argv, env


def build_parts(tmp_path: Path, **changes: object) -> PerfParts:
    """
    Build the perf parts from settings in `tmp_path`.

    :param Path tmp_path: The scratch folder.
    :param object changes: Settings to replace.
    :returns: The parts.
    :rtype: PerfParts
    """
    return bootstrap.build_perf_parts(
        perf_settings(tmp_path, **changes), entry
    )


def use_hardware(
    monkeypatch: pytest.MonkeyPatch, used: Sequence[int], processes: int = 0
) -> None:
    """
    Make the settings build a scripted GPU, and skip every wait.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Sequence[int] used: The VRAM readings, MiB.
    :param int processes: How many foreign compute processes to list.
    :returns: Nothing.
    :rtype: None
    """
    hardware = ScriptedHardware(used, processes)
    patch_bootstrap(monkeypatch, "build_hardware", lambda _s: hardware)
    monkeypatch.setattr(time, "sleep", lambda _s: None)


def test_the_parts_make_the_five_bundles(tmp_path: Path) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the parts the bootstrap builds assemble
        into the tool bundles and the default probes need no GPU.
    :rtype: None
    """
    tools = assemble_perf_tools(build_parts(tmp_path))
    assert isinstance(tools, PerfTools)
    assert not any(p.needs_gpu for p in tools.run.select(()))


def test_rows_go_to_perf_csv_in_the_perf_dir(tmp_path: Path) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means a saved summary lands in `perf.csv`
        under `perf_dir` with the version of the package, and the
        profile file sits next to it.
    :rtype: None
    """
    parts = build_parts(tmp_path)
    assert parts.files.perf_csv == tmp_path / "perf" / "perf.csv"
    assert parts.files.profile_csv == tmp_path / "perf" / "profile.csv"
    assert parts.files.fixtures == REPO / "tests" / "fixtures" / "perf"
    assert parts.files.baseline_doc == REPO / "docs" / "perf-baseline.md"
    assert parts.facts.version == __version__


def test_the_repository_is_found_from_the_package_not_the_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means running from another folder still finds
        the checkout the package lives in.
    :rtype: None
    """
    monkeypatch.chdir(tmp_path)
    assert bootstrap.find_repo_root() == REPO


def test_outside_a_checkout_the_baseline_has_no_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means with no checkout the document path is
        None and the fixtures are looked for from the working folder.
    :rtype: None
    """
    patch_bootstrap(monkeypatch, "find_repo_root", lambda: None)
    parts = build_parts(tmp_path)
    assert parts.files.baseline_doc is None
    assert parts.files.fixtures == Path("tests/fixtures/perf")


def test_the_git_sha_is_the_commit_of_the_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the sha is 40 hex digits (or empty
        where git is missing) even when the working folder is not the
        repository.
    :rtype: None
    """
    monkeypatch.chdir(tmp_path)
    sha = build_parts(tmp_path).facts.git_sha()
    assert re.fullmatch(r"[0-9a-f]{40}|", sha)
    assert sha == read_git_sha(REPO)


def test_the_llama_swap_build_is_the_tag_in_the_env_file(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the tag of the `.env` next to the
        llama-swap config is the build, and no `.env` gives an empty one.
    :rtype: None
    """
    assert build_parts(tmp_path).facts.llama_swap_build() == ""
    folder = tmp_path / "deploy"
    folder.mkdir()
    (folder / ".env").write_text("LLAMA_SWAP_TAG=v999-cuda-b1\n")
    assert build_parts(tmp_path).facts.llama_swap_build() == "v999-cuda-b1"


def test_the_machine_text_names_the_gpu_and_the_driver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the machine text has the GPU name and
        driver of the detector.
    :rtype: None
    """
    use_hardware(monkeypatch, (DESKTOP_MB,))
    text = build_parts(tmp_path).facts.machine()
    assert "Test GPU" in text
    assert "driver 999.1" in text


def test_a_desktop_session_does_not_block_the_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means 700 MiB in use (a desktop) leaves the
        GPU free, and the stack probes refuse over the same 1000 MiB.
    :rtype: None
    """
    use_hardware(monkeypatch, (DESKTOP_MB,))
    parts = build_parts(tmp_path)
    assert parts.gpu_blocker() is None
    assert parts.guard.max_foreign_mb == FOREIGN_LIMIT_MB


def test_other_programs_over_the_limit_block_the_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means 1500 MiB held by a game is a reason that
        names the memory and the program.
    :rtype: None
    """
    use_hardware(monkeypatch, (GAME_MB,), processes=1)
    reason = build_parts(tmp_path).gpu_blocker()
    assert reason is not None
    assert str(GAME_MB) in reason
    assert "game" in reason


def test_the_ui_probe_checks_the_port_of_crisols_open_webui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the compose file gives Open WebUI the
        port the check asks about, and that port is not 3000, where the
        user's own container lives.
    :rtype: None
    """
    compose = (REPO / "deploy" / "runtime" / "compose.yaml").read_text()
    assert f'PORT: "{UI_PORT}"' in compose
    assert UI_PORT != 3000
    asked: list[tuple[str, int]] = []

    def taken(host: str, port: int) -> bool:
        asked.append((host, port))
        return True

    patch_bootstrap(monkeypatch, "port_in_use", taken)
    assert build_parts(tmp_path).port_taken() is True
    assert asked == [(UI_HOST, UI_PORT)]


def test_the_state_guard_covers_the_models_and_the_swap_config(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means both files change after `save` and are
        back after `restore`.
    :rtype: None
    """
    settings = perf_settings(tmp_path)
    settings.llama_swap_config.parent.mkdir()
    settings.models_file.write_text("models: one\n")
    settings.llama_swap_config.write_text("config: one\n")
    guard = bootstrap.build_perf_parts(settings, entry).state_guard
    guard.save()
    settings.models_file.write_text("models: two\n")
    settings.llama_swap_config.write_text("config: two\n")
    guard.restore()
    assert settings.models_file.read_text() == "models: one\n"
    assert settings.llama_swap_config.read_text() == "config: one\n"


def test_the_default_model_and_the_bench_follow_the_settings(
    tmp_path: Path,
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the default model is the setting's, the
        bench cases are the prompts file's and the thinking switch
        follows the `think` setting.
    :rtype: None
    """
    parts = build_parts(tmp_path, default_model="some-model", think=False)
    assert parts.default_model == "some-model"
    assert parts.bench.think is False
    assert parts.bench.cases()
    assert build_parts(tmp_path).bench.think is None


def test_the_clock_is_a_real_monotonic_clock(tmp_path: Path) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means two reads never go back.
    :rtype: None
    """
    clock: Callable[[], float] = build_parts(tmp_path).stack.clock
    first = clock()
    assert clock() >= first


def test_the_stack_waits_with_the_real_sleep(tmp_path: Path) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means the stack probes get `time.sleep`.
    :rtype: None
    """
    assert build_parts(tmp_path).stack.sleep is time.sleep


def test_the_subprocesses_use_this_python_and_the_crisol_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the interpreter is `sys.executable`,
        the script is the one `which` finds, and `crisol` when none is.
    :rtype: None
    """
    monkeypatch.setattr(
        shutil, "which", lambda n: "/found/crisol" if n == "crisol" else None
    )
    parts = build_parts(tmp_path)
    assert parts.python == sys.executable
    assert parts.crisol_script == "/found/crisol"
    monkeypatch.setattr(shutil, "which", lambda _n: None)
    assert build_parts(tmp_path).crisol_script == "crisol"


def test_the_gpu_blocker_gets_the_settle_time_and_the_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the blocker waits the settle time and
        asks the runtime the stack was built with.
    :rtype: None
    """
    runtime = object()
    patch_bootstrap(monkeypatch, "build_runtime", lambda _s: runtime)
    blocker = build_parts(tmp_path).gpu_blocker
    assert isinstance(blocker, partial)
    assert blocker.args[2] == bootstrap.PERF_GPU_SETTLE_S
    assert blocker.args[4] is runtime


def test_a_folder_needs_both_marks_to_be_the_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `pyproject.toml` alone or `src/crisol`
        alone is not a checkout, and both together are.
    :rtype: None
    """
    parents = bootstrap.REPO_PARENTS
    deep = tmp_path.joinpath(*["d"] * parents)
    fake = types.SimpleNamespace(__file__=str(deep / "crisol.py"))
    patch_bootstrap(monkeypatch, "crisol", fake)
    deep.mkdir(parents=True)
    assert bootstrap.find_repo_root() is None
    (tmp_path / "pyproject.toml").write_text("")
    assert bootstrap.find_repo_root() is None
    (tmp_path / "pyproject.toml").unlink()
    (tmp_path / "src" / "crisol").mkdir(parents=True)
    assert bootstrap.find_repo_root() is None
    (tmp_path / "pyproject.toml").write_text("")
    assert bootstrap.find_repo_root() == tmp_path.resolve()


def test_the_facts_use_utc_the_cpu_and_the_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the clock is timezone-aware UTC, the
        machine text gets the CPU name, and the dirty check gets the
        repository folder.
    :rtype: None
    """
    seen: list[object] = []
    patch_bootstrap(monkeypatch, "read_cpu_name", lambda: "cpu-x")
    patch_bootstrap(
        monkeypatch, "describe_machine", lambda cpu, _h: f"m {cpu}"
    )

    def dirty(repo: Path) -> bool:
        seen.append(repo)
        return True

    patch_bootstrap(monkeypatch, "read_git_dirty", dirty)
    facts = bootstrap.build_perf_facts(
        perf_settings(tmp_path), ScriptedHardware((0,)), tmp_path
    )
    assert facts.now().utcoffset() == timedelta(0)
    assert facts.machine() == "m cpu-x"
    assert facts.dirty() is True
    assert seen == [tmp_path]
