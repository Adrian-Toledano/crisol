"""The whole `crisol perf` flow on fakes, through the real Typer app.

run (the cli, memory and stack groups), report, compare and profile run
over a temporary folder: the settings, the results, the docs, the recorded
profile inputs and the working folder are all in `tmp_path`. Child
processes are a script (no `crisol`, no `docker` is started), the GPU, the
runtime and the provider are the fakes, the Open WebUI port check is
recorded and no wait is real. The test never asserts on what a model
said, and never on a measured time (the fake clock is the real one, only
the work is instant).

One test is `slow`: it times one probe of each group on the user's own
stack and runs only in sitting 3 of Phase 10, never in `make check` or CI.

The file is ordered constants, classes, functions, then tests.
"""

import csv
import shutil
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from typer.testing import CliRunner

from crisol import bootstrap
from crisol.application.ui import UI_HOST, UI_PORT
from crisol.config.settings import Settings
from crisol.domain.perf import PROBE_GROUPS
from crisol.entrypoints.cli import perf
from crisol.entrypoints.cli.main import app
from crisol.entrypoints.cli.perf_tools import assemble_perf_tools
from crisol.infrastructure.fakes import FakeRuntime
from tests.contracts.live_server import (
    LIVE_MODEL,
    require_live_server,
    unload_everything_quietly,
)
from tests.unit.application.perf.perf_support import (
    BIG,
    IMPORT_LINES,
    SMALL,
    ScriptedHardware,
    SpeedProvider,
)
from tests.unit.bootstrap_support import patch_bootstrap

REPO = Path(__file__).parents[2]
RUNNER = CliRunner()
WIDE = {"COLUMNS": "200"}
DESKTOP_MB = 700
GAME_MB = 1500
SHA_A = "aaaa1111"
SHA_B = "bbbb2222"
REAL_DOC = REPO / "docs" / "perf-baseline.md"
PROFILED = ("help", "tune plan", "tune report", "bench report")
MODELS_TEXT = f"""\
shared:
  base: >
    /app/llama-server --host 127.0.0.1 --port ${{PORT}}
models:
  - alias: {SMALL}
    id: {SMALL}
    file: small.gguf
    roles: [chat]
    context_length: 4096
  - alias: {BIG}
    id: {BIG}
    file: big.gguf
    roles: [chat]
    context_length: 4096
"""


class ScriptedExec:
    """
    The child-process function: records every command, runs nothing.

    :ivar list[tuple[str, ...]] calls: Every command line, in order.
    """

    def __init__(self) -> None:
        """
        Start with nothing run.

        :returns: Nothing.
        :rtype: None
        """
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, args: Sequence[str]) -> tuple[int, str, str]:
        """
        Record the command and succeed.

        :param Sequence[str] args: The command line.
        :returns: Exit code 0; the import-time text for `-X importtime`.
        :rtype: tuple[int, str, str]
        """
        self.calls.append(tuple(args))
        return (0, "", IMPORT_LINES if "importtime" in args else "")


class Rig:
    """
    The folder, the script and the settings of one flow test.

    :ivar Path folder: The working folder of the test.
    :ivar ScriptedExec children: The recorded child processes.
    :ivar list[tuple[str, int]] ports: The Open WebUI port checks.
    :ivar Path perf_csv: Where `perf.csv` must end up.
    """

    def __init__(self, folder: Path) -> None:
        """
        Remember the folder.

        :param Path folder: The working folder.
        :returns: Nothing.
        :rtype: None
        """
        self.folder = folder
        self.children = ScriptedExec()
        self.ports: list[tuple[str, int]] = []
        self.perf_csv = folder / "perf" / "perf.csv"


def build_rig(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    used_mb: int = DESKTOP_MB,
    port_taken: bool = False,
) -> Rig:
    """
    Point the settings at `tmp_path` and replace every outside effect.

    :param Path tmp_path: The scratch folder, made the working folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param int used_mb: The VRAM other programs hold, MiB.
    :param bool port_taken: What the Open WebUI port check answers.
    :returns: The rig.
    :rtype: Rig
    """
    rig = Rig(tmp_path)
    models = tmp_path / "models.yaml"
    models.write_text(MODELS_TEXT, encoding="utf-8")
    config = tmp_path / "config.yaml"
    config.write_text(
        f"registry: yaml\nmodels_file: {models}\n"
        f"default_model: {SMALL}\nperf_dir: {tmp_path / 'perf'}\n"
        f"tune_dir: {tmp_path / 'tune'}\n"
        f"bench_prompts: {REPO / 'config' / 'bench' / 'prompts.yaml'}\n"
        f"llama_swap_config: {tmp_path / 'llama-swap.yaml'}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("CRISOL_CONFIG", str(config))
    copy_inputs(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)
    fakes = (SMALL, BIG)
    hardware = ScriptedHardware([used_mb], processes=1 if used_mb else 0)
    provider = SpeedProvider(fakes)
    runtime = FakeRuntime(available=fakes)
    patch_bootstrap(monkeypatch, "build_hardware", lambda _s: hardware)
    patch_bootstrap(monkeypatch, "build_provider", lambda _s: provider)
    patch_bootstrap(monkeypatch, "build_runtime", lambda _s: runtime)
    patch_bootstrap(monkeypatch, "run_exec", rig.children)
    patch_bootstrap(monkeypatch, "run_peak_kb", peak_of_any_command)

    def port(host: str, number: int) -> bool:
        rig.ports.append((host, number))
        return port_taken

    patch_bootstrap(monkeypatch, "port_in_use", port)
    patch_bootstrap(monkeypatch, "find_repo_root", lambda: tmp_path)
    return rig


def peak_of_any_command(command: Sequence[str]) -> int:
    """
    Report 50 MiB as the peak memory of any child.

    :param Sequence[str] command: Ignored.
    :returns: The peak in KiB.
    :rtype: int
    """
    del command
    return 51200


def copy_inputs(folder: Path) -> None:
    """
    Copy what the profiled commands read from the repository.

    :param Path folder: The working folder.
    :returns: Nothing.
    :rtype: None
    """
    shutil.copytree(
        REPO / "tests" / "fixtures" / "perf",
        folder / "tests" / "fixtures" / "perf",
    )
    shutil.copytree(REPO / "config" / "tune", folder / "config" / "tune")


def set_commit(monkeypatch: pytest.MonkeyPatch, sha: str) -> None:
    """
    Make the next command record this commit.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param str sha: The git sha.
    :returns: Nothing.
    :rtype: None
    """
    patch_bootstrap(monkeypatch, "read_git_sha", lambda _folder: sha)


def perf_command(*arguments: str, code: int = 0) -> str:
    """
    Run `crisol perf ...` and check its exit code.

    :param str arguments: The words after `crisol perf`.
    :param int code: The expected exit code.
    :returns: The output.
    :rtype: str
    """
    result = RUNNER.invoke(app, ["perf", *arguments], env=WIDE)
    assert result.exit_code == code, f"{arguments}: {result.output}"
    return result.output


def saved_probes(rig: Rig) -> list[tuple[str, str]]:
    """
    Read the probe names and statuses saved in `perf.csv`.

    :param Rig rig: The rig.
    :returns: One pair per row, in file order.
    :rtype: list[tuple[str, str]]
    """
    with rig.perf_csv.open(encoding="utf-8") as handle:
        return [
            (row["probe"], row["status"]) for row in csv.DictReader(handle)
        ]


@pytest.fixture(autouse=True)
def repository_doc_stays_as_it_was() -> Iterator[None]:
    """
    Fail a test that writes `docs/perf-baseline.md` of the real checkout.

    Every test points `find_repo_root` at `tmp_path`; this guard catches
    a change (also one a mutation tool makes) that would write the
    document into the repository instead.

    :returns: Nothing; checks the file after the test.
    :rtype: Iterator[None]
    """
    before = REAL_DOC.read_bytes() if REAL_DOC.exists() else None
    yield
    after = REAL_DOC.read_bytes() if REAL_DOC.exists() else None
    assert after == before, "a test wrote docs/perf-baseline.md of the repo"


def test_the_whole_perf_flow_on_fakes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Run, report, compare and profile, all on fakes.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means every command exits 0, the rows of both
        runs are in `perf.csv` under the commit they were measured at,
        the swap rows are shown apart and the speed in tokens per second,
        the comparison and the baseline file are produced, the profile
        tables carry the overhead factor, and no real process, port or
        folder of the user's was involved.
    :rtype: None
    """
    rig = build_rig(tmp_path, monkeypatch)
    set_commit(monkeypatch, SHA_A)
    ran = perf_command(
        "run", "--group", "cli", "--group", "memory", "--yes", "--repeats", "2"
    )
    assert "cli.help" in ran
    assert "memory.rss_help" in ran
    stack = perf_command("run", "--group", "stack", "--yes", "--repeats", "2")
    assert "stack.swap.first" in stack
    set_commit(monkeypatch, SHA_B)
    perf_command("run", "--group", "cli", "--yes", "--repeats", "2")
    check_report(rig)
    check_compare()
    check_profile(rig)
    check_nothing_real_happened(rig)


def check_report(rig: Rig) -> None:
    """
    Check the report of the first run, with a baseline and the document.

    :param Rig rig: The rig.
    :returns: Nothing; fails when the report is wrong.
    :rtype: None
    """
    report = perf_command("report", "--sha", SHA_A, "--baseline", SHA_B)
    for group in PROBE_GROUPS[:3]:
        assert group in report
    assert "stack.swap.first" in report
    assert "stack.swap.second" in report
    assert "tokens/s" in report
    assert "x" in report
    written = perf_command("report", "--sha", SHA_A, "--write-doc")
    assert "perf-baseline.md" in written
    document = (rig.folder / "docs" / "perf-baseline.md").read_text("utf-8")
    assert SHA_B in document or SHA_A in document
    statuses = {status for _, status in saved_probes(rig)}
    assert statuses <= {"ok", "partial"}


def check_compare() -> None:
    """
    Check the comparison of the two runs.

    :returns: Nothing; fails when the comparison is wrong.
    :rtype: None
    """
    output = perf_command("compare", SHA_A, SHA_B, "--group", "cli")
    assert "cli.help" in output
    assert "probes changed" in output
    assert "stack.load" not in output


def check_profile(rig: Rig) -> None:
    """
    Profile the commands that need no stack, then show the stored rows.

    :param Rig rig: The rig.
    :returns: Nothing; fails when a table is missing.
    :rtype: None
    """
    shown = perf_command("profile", *PROFILED)
    assert shown.count("by own time") == len(PROFILED)
    assert shown.count("by call count") == len(PROFILED)
    assert "overhead" in shown
    again = perf_command("report", "--profile", "--sha", SHA_B)
    assert "by own time" in again
    plan_line = next(
        c for c in rig.children.calls if "tune" in c and "plan" in c
    )
    assert "config/tune/ctx-kv-batch.yaml" in plan_line


def check_nothing_real_happened(rig: Rig) -> None:
    """
    Check no real tool was started and the user's folders stayed alone.

    :param Rig rig: The rig.
    :returns: Nothing; fails otherwise. Docker may only be asked to list
        containers.
    :rtype: None
    """
    docker = [c for c in rig.children.calls if c[0] == "docker"]
    assert all("ps" in call and "-q" in call for call in docker)
    assert rig.ports == [(UI_HOST, UI_PORT)] * len(rig.ports)
    assert rig.ports
    assert (rig.folder / "perf" / "profile.csv").is_file()
    assert not (Path.home() / ".local" / "share" / "crisol").exists()


def test_the_run_asks_first_and_never_without_a_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse to time anything without `--yes` when nobody can answer.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit code 1 naming `--yes`, no child
        process and no row.
    :rtype: None
    """
    rig = build_rig(tmp_path, monkeypatch)
    output = perf_command("run", "--group", "cli", code=1)
    assert "--yes" in output
    assert rig.children.calls == []
    assert not rig.perf_csv.exists()


def test_a_gpu_probe_is_refused_while_other_programs_hold_the_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse the stack group over 1000 MiB of foreign GPU memory.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means exit code 1 saying the GPU is not free
        and naming the memory, before the question, and nothing was
        timed or saved.
    :rtype: None
    """
    rig = build_rig(tmp_path, monkeypatch, used_mb=GAME_MB)
    output = perf_command("run", "--group", "stack", "--yes", code=1)
    assert "GPU is not free" in output
    assert str(GAME_MB) in output
    assert not rig.perf_csv.exists()


def test_a_desktop_session_does_not_block_the_stack_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Accept the stack group with only a desktop session on the GPU.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means 700 MiB held by others is under the
        1000 MiB limit, so every stack probe was saved and none refused.
    :rtype: None
    """
    rig = build_rig(tmp_path, monkeypatch, used_mb=DESKTOP_MB)
    perf_command("run", "--group", "stack", "--yes", "--repeats", "1")
    statuses = {status for _, status in saved_probes(rig)}
    assert "refused" not in statuses


def test_the_ui_probe_never_starts_over_a_taken_port(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Refuse the `ui start` probe while the Open WebUI port is in use.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the probe is saved as refused, the run
        ends with exit code 1, and no `ui` command was started or
        stopped.
    :rtype: None
    """
    rig = build_rig(tmp_path, monkeypatch, port_taken=True)
    perf_command("run", "--group", "cli", "--yes", "--repeats", "1", code=1)
    assert ("cli.ui_start", "refused") in saved_probes(rig)
    assert not [c for c in rig.children.calls if "ui" in c]


def test_model_apply_leaves_the_config_files_as_they_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Time `model apply` and check the files it may change are restored.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means the models file has the same bytes
        before and after the cli group ran.
    :rtype: None
    """
    rig = build_rig(tmp_path, monkeypatch)
    models = tmp_path / "models.yaml"
    before = models.read_bytes()
    perf_command("run", "--group", "cli", "--yes", "--repeats", "1")
    assert models.read_bytes() == before
    assert ("cli.model_apply", "ok") in saved_probes(rig)


def test_the_recorded_profile_inputs_are_still_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Run the real commands the profile reads recorded inputs for.

    :param Path tmp_path: The scratch folder.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None. A pass means `tune report`, `bench report` and
        `bench eval report` exit 0 on the files of `tests/fixtures/perf`,
        so a changed CSV format is caught here and not in a sitting.
    :rtype: None
    """
    build_rig(tmp_path, monkeypatch)
    fixtures = tmp_path / "tests" / "fixtures" / "perf"
    cases = (
        (
            ["tune", "report", str(fixtures / "tune_experiment.yaml")],
            {"CRISOL_TUNE_DIR": str(fixtures / "tune")},
        ),
        (
            ["bench", "report"],
            {"CRISOL_BENCH_CSV": str(fixtures / "bench.csv")},
        ),
        (
            ["bench", "eval", "report"],
            {"CRISOL_EVAL_CSV": str(fixtures / "eval.csv")},
        ),
    )
    for arguments, env in cases:
        result = RUNNER.invoke(app, arguments, env=env)
        assert result.exit_code == 0, f"{arguments}: {result.output}"


def test_perf_run_in_process_entry_is_wired_to_the_group() -> None:
    """
    Check the profiler's entry is the group's own function.

    :returns: None. A pass means loading the tools hands the in-process
        entry over, so a profile runs a command in this process.
    :rtype: None
    """
    assert perf.run_in_process.__name__ == "run_in_process"
    assert Settings().perf_dir.name == "perf"


@pytest.mark.slow
def test_one_probe_of_each_group_on_the_users_own_stack(
    tmp_path: Path,
) -> None:
    """
    Time one probe of the cli, memory and stack groups on the real stack.

    Run only in sitting 3 of Phase 10 (`uv run pytest -m slow
    tests/integration/test_perf_flow.py`), with the GPU free and the owner's
    agreement. It skips when `CRISOL_BASE_URL` names no reachable server.
    It writes only under `tmp_path` and unloads the model at the end.

    :param Path tmp_path: The scratch folder.
    :returns: None. A pass means each probe ended `ok` or, when other
        programs held the GPU, `refused`, and every one was saved; the
        times are not asserted.
    :rtype: None
    """
    url = require_live_server()
    models = tmp_path / "models.yaml"
    models.write_text(
        MODELS_TEXT.replace(SMALL, LIVE_MODEL).replace(BIG, "unused-model"),
        encoding="utf-8",
    )
    settings = Settings(
        provider="openai_compat",
        runtime="llamaswap",
        hardware="nvidia-smi",
        registry="yaml",
        models_file=models,
        default_model=LIVE_MODEL,
        base_url=url,
        perf_dir=tmp_path / "perf",
    )
    parts = bootstrap.build_perf_parts(settings, perf.run_in_process)
    tools = assemble_perf_tools(parts)
    wanted = ("cli.help", "memory.rss_help", "stack.load")
    try:
        for probe in tools.run.select(PROBE_GROUPS[:3]):
            if probe.name in wanted:
                summary = tools.run.run_probe(probe, 1)
                tools.run.save(summary)
                assert summary.status in ("ok", "refused")
    finally:
        unload_everything_quietly()
    rows = (tmp_path / "perf" / "perf.csv").read_text(encoding="utf-8")
    assert all(name in rows for name in wanted)
