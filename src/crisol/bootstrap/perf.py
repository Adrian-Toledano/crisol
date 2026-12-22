"""Wiring of the perf command.

The file is ordered constants, then functions.
"""

import shutil
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from functools import cache, partial
from pathlib import Path

import crisol
from crisol.application.perf.perf_parts import (
    BenchSetup,
    PerfFacts,
    PerfFiles,
    PerfParts,
)
from crisol.application.perf.perf_runners import ExecCommands
from crisol.application.perf.perf_store import describe_machine
from crisol.application.perf.resource_probes import (
    SittingBaseline,
    foreign_gpu_blocker,
)
from crisol.application.perf.stack_probes import GpuGuard, StackTools
from crisol.application.ui import (
    UI_HOST,
    UI_PORT,
)
from crisol.bootstrap.ports import (
    build_hardware,
    build_model_config_source,
    build_provider,
    build_registry,
    build_runtime,
)
from crisol.config.bench_cases import load_bench_cases
from crisol.config.settings import Settings
from crisol.domain.ports import (
    HardwareDetector,
)
from crisol.infrastructure.compose.commands import (
    port_in_use,
)
from crisol.infrastructure.compose.probes import read_env_file
from crisol.infrastructure.files.atomic_write import write_if_changed
from crisol.infrastructure.perf.system import (
    FileStateGuard,
    read_cpu_name,
    read_git_dirty,
    read_git_sha,
    run_exec,
    run_peak_kb,
)

PERF_FOREIGN_GPU_MB = 1000
PERF_GPU_SETTLE_S = 2.0
PERF_FIXTURES = Path("tests/fixtures/perf")
PERF_BASELINE_DOC = Path("docs/perf-baseline.md")
REPO_PARENTS = 2


def build_perf_parts(
    settings: Settings,
    entry: Callable[[Sequence[str], Mapping[str, str]], object],
) -> PerfParts:
    """
    Build the adapters and files the perf tools need.

    :param Settings settings: The user settings.
    :param Callable[[Sequence[str], Mapping[str, str]], object] entry:
        Runs a `crisol` command line in this process.
    :returns: The parts.
    :rtype: PerfParts
    """
    root = find_repo_root()
    hardware = build_hardware(settings)
    runtime = build_runtime(settings)
    stack = StackTools(
        runtime,
        build_provider(settings),
        hardware,
        time.perf_counter,
        time.sleep,
    )
    baseline = SittingBaseline()
    return PerfParts(
        commands=ExecCommands(run_exec),
        stack=stack,
        guard=GpuGuard(max_foreign_mb=PERF_FOREIGN_GPU_MB, baseline=baseline),
        bench=BenchSetup(
            build_model_config_source(settings),
            lambda: load_bench_cases(settings.bench_prompts),
            None if settings.think else False,
        ),
        registry=build_registry(settings),
        default_model=settings.default_model,
        state_guard=FileStateGuard(
            (settings.models_file, settings.llama_swap_config)
        ),
        port_taken=lambda: port_in_use(UI_HOST, UI_PORT),
        peak_kb=run_peak_kb,
        gpu_blocker=partial(
            foreign_gpu_blocker,
            hardware,
            PERF_FOREIGN_GPU_MB,
            PERF_GPU_SETTLE_S,
            time.sleep,
            runtime,
            baseline,
        ),
        python=sys.executable,
        crisol_script=shutil.which("crisol") or "crisol",
        entry=entry,
        facts=build_perf_facts(settings, hardware, root or Path.cwd()),
        files=PerfFiles(
            settings.perf_dir / "perf.csv",
            settings.perf_dir / "profile.csv",
            None if root is None else root / PERF_BASELINE_DOC,
            PERF_FIXTURES if root is None else root / PERF_FIXTURES,
            write_if_changed,
        ),
    )


def find_repo_root() -> Path | None:
    """
    Find the source checkout this package runs from.

    :returns: The folder with `pyproject.toml` and `src/crisol` two
        levels above the package, or None when the package is installed
        somewhere else (then nothing can be written into a repository).
    :rtype: Path | None
    """
    root = Path(crisol.__file__).resolve().parents[REPO_PARENTS]
    found = (root / "pyproject.toml").is_file()
    return root if found and (root / "src" / "crisol").is_dir() else None


def build_perf_facts(
    settings: Settings,
    hardware: HardwareDetector,
    repo: Path,
) -> PerfFacts:
    """
    Create what every perf row records about where it was measured.

    Each fact is read once, the first time a row needs it.

    :param Settings settings: Supplies the llama-swap config folder.
    :param HardwareDetector hardware: Describes the machine.
    :param Path repo: The folder whose commit and state are recorded.
    :returns: The facts.
    :rtype: PerfFacts
    """
    env_file = settings.llama_swap_config.parent / ".env"

    def swap_build() -> str:
        values = read_env_file(env_file) or {}
        return values.get("LLAMA_SWAP_TAG", "")

    return PerfFacts(
        now=lambda: datetime.now(UTC),
        git_sha=cache(partial(read_git_sha, repo)),
        version=crisol.__version__,
        machine=cache(lambda: describe_machine(read_cpu_name(), hardware)),
        llama_swap_build=cache(swap_build),
        dirty=cache(partial(read_git_dirty, repo)),
    )
