"""Run one probe of the catalog on the parts `bootstrap.py` built.

Some probes give two rows from one run (the swap and the bench speeds),
so the second row is kept in a `pending` store and handed out when its
probe comes. The probes themselves are in `cli_probes`, `stack_probes`
and `resource_probes`; this module only picks the inputs for them.

The file is ordered constants, then functions.
"""

from collections.abc import Sequence
from dataclasses import replace

from crisol.application.bench.runner import BenchRunner
from crisol.application.perf.cli_probes import (
    probe_connect,
    probe_doctor,
    probe_doctor_deep,
    probe_help,
    probe_imports,
    probe_model_apply,
    probe_model_list,
    probe_ui_start,
    probe_version,
)
from crisol.application.perf.perf_catalog import (
    RSS_HELP_PROBE,
    RSS_PLAN_PROBE,
    VRAM_PROBE,
    plan_for,
    spec_of,
)
from crisol.application.perf.perf_parts import PerfError, PerfParts
from crisol.application.perf.resource_probes import (
    VramStages,
    measure_vram_stages,
    peak_child_rss_mb,
)
from crisol.application.perf.stack_probes import (
    FIRST_TOKEN_PROBE,
    SPEED_PROBE,
    SWAP_PROBES,
    StackRuns,
    check_foreign_use,
    probe_load,
    probe_speeds,
    probe_swap,
    probe_unload,
    refused,
    run_guarded,
    tiny_chat,
)
from crisol.application.perf.stats import empty_summary, summarize
from crisol.application.perf.timer import time_once
from crisol.domain.bench import BenchResult
from crisol.domain.errors import (
    ConfigError,
    ModelConfigError,
    ModelNotFound,
    ProviderError,
)
from crisol.domain.models import ModelRole
from crisol.domain.perf import (
    PerfProbe,
    PerfSample,
    PerfSummary,
    ProbeGroup,
    ProbeStatus,
)

Pending = dict[str, PerfSummary]

IMPORTS_TOP = 15
PLAN_FILE = "config/tune/ctx-kv-batch.yaml"
NEEDS_TWO_MODELS = (
    "the swap needs a second chat model in models.yaml besides the first"
)
NO_GPU_VRAM_NOTE = "no GPU found (CPU backend), VRAM not measured"
BENCH_PAIR = (FIRST_TOKEN_PROBE, SPEED_PROBE)
HELPER_NOTE = (
    "the seconds include the start of the helper Python process that "
    "reads the peak memory"
)


def run_probe(
    parts: PerfParts,
    pending: Pending,
    probe: PerfProbe,
    repeats: int | None,
) -> PerfSummary:
    """
    Time one probe.

    :param PerfParts parts: The adapters and files.
    :param Pending pending: Rows of a pair whose first row already ran.
    :param PerfProbe probe: The probe, from the catalog.
    :param int | None repeats: The user's repeat count, or None.
    :returns: The summary; status `refused` or `failed` with a note when
        the probe could not measure.
    :rtype: PerfSummary
    :raises PerfError: If the probe is not in the catalog.
    """
    if probe.name in pending:
        return pending.pop(probe.name)
    runs, warmup = plan_for(spec_of(probe.name), repeats)
    if probe.group == ProbeGroup.CLI:
        return run_cli_probe(parts, probe.name, runs, warmup)
    if probe.group == ProbeGroup.MEMORY:
        return run_memory_probe(parts, probe, runs)
    return run_stack_probe(parts, pending, probe.name, runs)


def run_cli_probe(
    parts: PerfParts, name: str, runs: int, warmup: int
) -> PerfSummary:
    """
    Time one `crisol` command as a child process.

    :param PerfParts parts: The adapters and files.
    :param str name: The probe name.
    :param int runs: Measured runs.
    :param int warmup: Runs discarded first.
    :returns: The summary.
    :rtype: PerfSummary
    :raises PerfError: If the name is not a cli probe.
    """
    run, clock = parts.commands, parts.stack.clock
    if name == "cli.imports":
        return import_summary(parts)
    if name == "cli.model_apply":
        guard = parts.state_guard
        return probe_model_apply(run, clock, guard, runs, warmup)
    if name == "cli.ui_start":
        taken = parts.port_taken
        up = parts.stack.runtime.is_reachable
        return probe_ui_start(run, clock, taken, runs, warmup, up)
    simple = {
        "cli.help": probe_help,
        "cli.version": probe_version,
        "cli.doctor": probe_doctor,
        "cli.doctor_deep": probe_doctor_deep,
        "cli.connect_continue": probe_connect,
        "cli.model_list": probe_model_list,
    }
    if name not in simple:
        raise PerfError(f"unknown probe {name}")
    return simple[name](run, clock, runs, warmup)


def import_summary(parts: PerfParts) -> PerfSummary:
    """
    Time the import of the CLI and list the slowest modules in the note.

    :param PerfParts parts: The adapters and files.
    :returns: The one-run summary of `cli.imports`.
    :rtype: PerfSummary
    """
    result = probe_imports(
        parts.commands, parts.stack.clock, IMPORTS_TOP, parts.python
    )
    modules = ", ".join(
        f"{item.module} {item.self_us / 1000:.1f} ms"
        for item in result.modules
    )
    if not modules:
        return result.summary
    return replace(result.summary, note=modules)


def run_memory_probe(
    parts: PerfParts, probe: PerfProbe, runs: int
) -> PerfSummary:
    """
    Measure the peak memory of a `crisol` command, one fresh child a run.

    :param PerfParts parts: The adapters and files.
    :param PerfProbe probe: `memory.rss_help` or `memory.rss_tune_plan`.
    :param int runs: Measured runs.
    :returns: The summary; failed when no peak could be read.
    :rtype: PerfSummary
    :raises PerfError: If the probe is not a memory probe.
    """
    commands = {
        RSS_HELP_PROBE.name: ("crisol", "--help"),
        RSS_PLAN_PROBE.name: ("crisol", "tune", "plan", PLAN_FILE),
    }
    if probe.name not in commands:
        raise PerfError(f"unknown probe {probe.name}")
    samples = [rss_sample(parts, commands[probe.name]) for _ in range(runs)]
    if any(not sample.rss_peak_mb for sample in samples):
        note = "the peak memory of the child could not be read"
        return summarize(
            probe, samples, 0, status=ProbeStatus.FAILED, note=note
        )
    return summarize(probe, samples, 0, note=HELPER_NOTE)


def rss_sample(parts: PerfParts, command: Sequence[str]) -> PerfSample:
    """
    Run a command in a fresh process and time it with its peak memory.

    :param PerfParts parts: The adapters and files.
    :param Sequence[str] command: The command line.
    :returns: One sample with seconds and the peak in MiB.
    :rtype: PerfSample
    """
    peak = [0]
    timed: list[PerfSample] = []

    def child() -> None:
        peak[0] = parts.peak_kb(command)

    megabytes = peak_child_rss_mb(
        lambda: timed.append(time_once(child, parts.stack.clock)),
        lambda: peak[0],
    )
    return PerfSample(timed[0].seconds, rss_peak_mb=megabytes)


def run_stack_probe(
    parts: PerfParts, pending: Pending, name: str, runs: int
) -> PerfSummary:
    """
    Time one probe that needs the model stack.

    :param PerfParts parts: The adapters and files.
    :param Pending pending: Receives the second row of a pair.
    :param str name: The probe name.
    :param int runs: Measured runs.
    :returns: The summary.
    :rtype: PerfSummary
    :raises PerfError: If the registry cannot name the models.
    """
    count = StackRuns(runs=runs, warmup=0)
    if name == "stack.vram":
        return vram_summary(parts, count)
    if name in (probe.name for probe in SWAP_PROBES):
        return swap_summary(parts, pending, count)
    if name in (probe.name for probe in BENCH_PAIR):
        return speed_summary(parts, pending, runs)
    model = default_model_id(parts)
    run = probe_load if name == "stack.load" else probe_unload
    return run(parts.stack, model, parts.guard, count)


def vram_summary(parts: PerfParts, runs: StackRuns) -> PerfSummary:
    """
    Read the VRAM before a load, with the model loaded and after unload.

    :param PerfParts parts: The adapters and files.
    :param StackRuns runs: How often to repeat.
    :returns: The summary; its VRAM is the reading with the model loaded
        and its note has the three readings of the last run.
    :rtype: PerfSummary
    """
    model = default_model_id(parts)
    tools = parts.stack
    stages: list[VramStages] = []

    def cycle() -> tuple[PerfSample, ...]:
        seen: list[PerfSample] = []
        found = measure_vram_stages(
            tools.hardware,
            lambda: seen.append(
                time_once(lambda: tiny_chat(tools, model), tools.clock)
            ),
            lambda: tools.runtime.unload(model),
        )
        stages.append(found)
        return (PerfSample(seen[0].seconds, vram_mb=found.after_load),)

    summary = run_guarded(tools, (VRAM_PROBE,), parts.guard, runs, cycle)[0]
    if not stages:
        return summary
    if all(found.after_load is None for found in stages):
        return refused(VRAM_PROBE, NO_GPU_VRAM_NOTE)
    last = stages[-1]
    note = (
        f"{summary.note}; VRAM MiB before the load {last.before_load}, "
        f"loaded {last.after_load}, after the unload {last.after_unload}; "
        "a VRAM read costs about 20 ms"
    )
    return replace(summary, note=note)


def swap_summary(
    parts: PerfParts, pending: Pending, runs: StackRuns
) -> PerfSummary:
    """
    Run the swap once and keep the second call's row for later.

    :param PerfParts parts: The adapters and files.
    :param Pending pending: Receives the second call's row.
    :param StackRuns runs: How often to repeat.
    :returns: The first call's row.
    :rtype: PerfSummary
    """
    target = second_model_id(parts)
    if target is None:
        rows = tuple(refused(p, NEEDS_TWO_MODELS) for p in SWAP_PROBES)
    else:
        source = default_model_id(parts)
        rows = probe_swap(parts.stack, source, target, parts.guard, runs)
    pending[SWAP_PROBES[1].name] = rows[1]
    return rows[0]


def second_model_id(parts: PerfParts) -> str | None:
    """
    Find the model a swap goes to: the first other chat model listed.

    :param PerfParts parts: The adapters and files.
    :returns: The runtime id, or None when there is no other chat model.
    :rtype: str | None
    """
    first = default_model_id(parts)
    for spec in parts.registry.list():
        if ModelRole.CHAT in spec.roles and spec.runtime_id != first:
            return spec.runtime_id
    return None


def speed_summary(
    parts: PerfParts, pending: Pending, runs: int
) -> PerfSummary:
    """
    Run the bench once and keep the speed row for later.

    :param PerfParts parts: The adapters and files.
    :param Pending pending: Receives the tokens-per-second row.
    :param int runs: Bench repeats.
    :returns: The first token's row.
    :rtype: PerfSummary
    """
    rows = bench_rows(parts, runs)
    pending[SPEED_PROBE.name] = rows[1]
    return rows[0]


def bench_rows(parts: PerfParts, runs: int) -> tuple[PerfSummary, PerfSummary]:
    """
    Run the bench runner for one case and read the two speed rows.

    :param PerfParts parts: The adapters and files.
    :param int runs: Bench repeats.
    :returns: The first token's and the speed's rows; refused when other
        programs hold GPU memory, failed when the bench cannot run.
    :rtype: tuple[PerfSummary, PerfSummary]
    """
    try:
        foreign = check_foreign_use(parts.stack, parts.guard)
        if isinstance(foreign, str):
            return (
                refused(FIRST_TOKEN_PROBE, foreign),
                refused(SPEED_PROBE, foreign),
            )
        result = run_bench(parts, runs)
    except (ProviderError, ModelConfigError) as error:
        return (
            empty_summary(FIRST_TOKEN_PROBE, ProbeStatus.FAILED, str(error)),
            empty_summary(SPEED_PROBE, ProbeStatus.FAILED, str(error)),
        )
    return probe_speeds(result)


def run_bench(parts: PerfParts, runs: int) -> BenchResult:
    """
    Run the first bench case on the default model.

    :param PerfParts parts: The adapters and files.
    :param int runs: Measured requests of the case.
    :returns: The result of the case.
    :rtype: BenchResult
    :raises ProviderError: If the engine fails.
    :raises ModelConfigError: If the model config cannot be read.
    :raises PerfError: If the model or the bench case cannot be found.
    """
    setup, tools = parts.bench, parts.stack
    runner = BenchRunner(
        tools.provider,
        tools.runtime,
        tools.hardware,
        setup.model_config,
        think=setup.think,
        repeats=runs,
    )
    cases = setup.cases()
    if not cases:
        raise PerfError("the bench file has no case")
    return runner.run(default_model_id(parts), cases[:1])[0]


def default_model_id(parts: PerfParts) -> str:
    """
    Find the runtime id of the model that is loaded and unloaded.

    :param PerfParts parts: The adapters and files.
    :returns: The runtime id.
    :rtype: str
    :raises PerfError: If the registry does not know the default model.
    """
    try:
        return parts.registry.get(parts.default_model).runtime_id
    except (ModelNotFound, ConfigError) as error:
        raise PerfError(f"cannot find the model: {error}") from error
