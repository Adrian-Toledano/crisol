"""What the perf tools need from outside (Phase 10, integration).

`bootstrap.py` builds the adapters and hands them over as `PerfParts`;
the tool modules receive it. It is its own module so they can share it
without importing each other.

The file is ordered classes only.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from crisol.application.perf.cli_probes import CommandRunner, StateGuard
from crisol.application.perf.perf_csv import Rewrite
from crisol.application.perf.stack_probes import GpuGuard, StackTools
from crisol.domain.bench import BenchCase
from crisol.domain.ports import ModelConfigSource, ModelRegistry


class PerfError(Exception):
    """
    A perf tool could not do its job; the message is for the user.
    """


@dataclass(frozen=True, slots=True)
class PerfFacts:
    """
    The facts written on every row.

    :ivar Callable[[], datetime] now: Wall time.
    :ivar Callable[[], str] git_sha: The commit measured, empty when
        unknown.
    :ivar str version: The package version.
    :ivar Callable[[], str] machine: One text with the cpu, ram, gpu and
        driver, empty when unknown.
    :ivar Callable[[], str] llama_swap_build: The llama-swap build, empty
        when unknown.
    :ivar Callable[[], bool] dirty: True when the working tree has
        uncommitted changes, so the sha does not describe the code that
        was measured. A row says so in its note.
    """

    now: Callable[[], datetime]
    git_sha: Callable[[], str]
    version: str
    machine: Callable[[], str]
    llama_swap_build: Callable[[], str]
    dirty: Callable[[], bool] = lambda: False


@dataclass(frozen=True, slots=True)
class PerfFiles:
    """
    The files the perf tools read and write.

    :ivar Path perf_csv: `perf.csv`.
    :ivar Path profile_csv: `profile.csv`.
    :ivar Path | None baseline_doc: `docs/perf-baseline.md`, written on
        request; None when Crisol does not run from a source checkout.
    :ivar Path fixtures: The folder with the recorded inputs of the
        profiled commands (`tests/fixtures/perf`).
    :ivar Rewrite write_file: The atomic replace used to upgrade an older
        CSV header.
    """

    perf_csv: Path
    profile_csv: Path
    baseline_doc: Path | None
    fixtures: Path
    write_file: Rewrite


@dataclass(frozen=True, slots=True)
class BenchSetup:
    """
    What the speed probes need to run the bench runner once.

    :ivar ModelConfigSource model_config: Gives the launch command the
        runner fingerprints.
    :ivar Callable[[], Sequence[BenchCase]] cases: Reads the bench cases;
        called only when a speed probe runs.
    :ivar bool | None think: The thinking switch of the bench.
    """

    model_config: ModelConfigSource
    cases: Callable[[], Sequence[BenchCase]]
    think: bool | None


@dataclass(frozen=True, slots=True)
class PerfParts:
    """
    What the perf tools need from outside.

    :ivar CommandRunner commands: Runs `crisol` and other commands.
    :ivar StackTools stack: The engine, provider, hardware and clock.
    :ivar GpuGuard guard: When a GPU probe refuses.
    :ivar BenchSetup bench: What the speed probes run.
    :ivar ModelRegistry registry: Names the models of the stack probes.
    :ivar str default_model: The model that is loaded and unloaded.
    :ivar StateGuard state_guard: Saves and restores the files that
        `model apply` may change.
    :ivar Callable[[], bool] port_taken: True when the Open WebUI port of
        the Compose file is in use.
    :ivar Callable[[Sequence[str]], int] peak_kb: Runs a command in a
        fresh process and returns its peak memory in KiB.
    :ivar Callable[[], str | None] gpu_blocker: Why the GPU is not free,
        or None when it is.
    :ivar str python: The interpreter of the project environment.
    :ivar str crisol_script: The path of the `crisol` command, for the
        profiled child run.
    :ivar Callable[[Sequence[str], Mapping[str, str]], object] entry: Runs
        the `crisol` command line in this process with the environment
        values added, output discarded.
    :ivar PerfFacts facts: What every row records.
    :ivar PerfFiles files: The files.
    """

    commands: CommandRunner
    stack: StackTools
    guard: GpuGuard
    bench: BenchSetup
    registry: ModelRegistry
    default_model: str
    state_guard: StateGuard
    port_taken: Callable[[], bool]
    peak_kb: Callable[[Sequence[str]], int]
    gpu_blocker: Callable[[], str | None]
    python: str
    crisol_script: str
    entry: Callable[[Sequence[str], Mapping[str, str]], object]
    facts: PerfFacts
    files: PerfFiles
