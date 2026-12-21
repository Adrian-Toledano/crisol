"""The probes `crisol perf run` can time, and what each one costs.

A spec holds the probe, how often it repeats by default and a rough
number of seconds for one run, which is only used to say how long a run
will take before asking. The tooling group is not here: a script times
it (`make perf-tooling`).

The file is ordered constants, classes, then functions.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from crisol.application.perf.perf_parts import PerfError
from crisol.application.perf.stack_probes import (
    FIRST_TOKEN_PROBE,
    LOAD_PROBE,
    SPEED_PROBE,
    SWAP_PROBES,
    UNLOAD_PROBE,
)
from crisol.domain.perf import PerfProbe, ProbeGroup

SECONDS_PER_MINUTE = 60
DEFAULT_GROUPS = (ProbeGroup.CLI, ProbeGroup.MEMORY)
VRAM_PROBE = PerfProbe("stack.vram", ProbeGroup.STACK, needs_gpu=True)
RSS_HELP_PROBE = PerfProbe(
    "memory.rss_help", ProbeGroup.MEMORY, needs_gpu=False
)
RSS_PLAN_PROBE = PerfProbe(
    "memory.rss_tune_plan", ProbeGroup.MEMORY, needs_gpu=False
)
DOCTOR_PROBE = PerfProbe("cli.doctor", ProbeGroup.CLI, False, needs_stack=True)
DOCTOR_DEEP_PROBE = PerfProbe(
    "cli.doctor_deep", ProbeGroup.CLI, needs_gpu=True, needs_stack=True
)
CONNECT_PROBE = PerfProbe("cli.connect_continue", ProbeGroup.CLI, False, True)
MODEL_LIST_PROBE = PerfProbe("cli.model_list", ProbeGroup.CLI, False, True)
MODEL_APPLY_PROBE = PerfProbe("cli.model_apply", ProbeGroup.CLI, False, True)
UI_START_PROBE = PerfProbe("cli.ui_start", ProbeGroup.CLI, False, True)


@dataclass(frozen=True, slots=True)
class ProbeSpec:
    """
    One probe and its cost.

    :ivar PerfProbe probe: The probe.
    :ivar int runs: Measured runs by default, 1 or greater.
    :ivar int warmup: Runs discarded first, zero or greater.
    :ivar float seconds: A rough time of one run, for the estimate only.
    """

    probe: PerfProbe
    runs: int
    warmup: int
    seconds: float


CATALOG = (
    ProbeSpec(PerfProbe("cli.help", ProbeGroup.CLI, False), 7, 1, 0.6),
    ProbeSpec(PerfProbe("cli.version", ProbeGroup.CLI, False), 7, 1, 0.6),
    ProbeSpec(PerfProbe("cli.imports", ProbeGroup.CLI, False), 1, 0, 1.5),
    ProbeSpec(DOCTOR_PROBE, 3, 1, 3.0),
    ProbeSpec(DOCTOR_DEEP_PROBE, 3, 1, 6.0),
    ProbeSpec(CONNECT_PROBE, 3, 1, 2.0),
    ProbeSpec(MODEL_LIST_PROBE, 3, 1, 2.0),
    ProbeSpec(MODEL_APPLY_PROBE, 3, 1, 3.0),
    ProbeSpec(UI_START_PROBE, 3, 1, 15.0),
    ProbeSpec(RSS_HELP_PROBE, 3, 0, 1.0),
    ProbeSpec(RSS_PLAN_PROBE, 3, 0, 1.5),
    ProbeSpec(LOAD_PROBE, 3, 0, 10.0),
    ProbeSpec(UNLOAD_PROBE, 3, 0, 8.0),
    ProbeSpec(SWAP_PROBES[0], 3, 0, 12.0),
    ProbeSpec(SWAP_PROBES[1], 3, 0, 0.0),
    ProbeSpec(FIRST_TOKEN_PROBE, 3, 1, 6.0),
    ProbeSpec(SPEED_PROBE, 3, 0, 0.0),
    ProbeSpec(VRAM_PROBE, 3, 0, 10.0),
)


def select_probes(groups: Sequence[str]) -> tuple[PerfProbe, ...]:
    """
    List the probes of some groups, in catalog order.

    :param Sequence[str] groups: The group names. Empty means the default
        run: the cli and memory probes that need neither the stack nor the
        GPU.
    :returns: The probes; none for a group that has none here (tooling).
    :rtype: tuple[PerfProbe, ...]
    """
    if not groups:
        return default_probes()
    return tuple(spec.probe for spec in CATALOG if spec.probe.group in groups)


def default_probes() -> tuple[PerfProbe, ...]:
    """
    List the probes that are safe to run with no group named.

    :returns: The cli and memory probes that need neither the stack nor
        the GPU, in catalog order.
    :rtype: tuple[PerfProbe, ...]
    """
    return tuple(
        spec.probe
        for spec in CATALOG
        if spec.probe.group in DEFAULT_GROUPS
        and not (spec.probe.needs_stack or spec.probe.needs_gpu)
    )


def spec_of(name: str) -> ProbeSpec:
    """
    Find the spec of a probe.

    :param str name: The probe name.
    :returns: The spec.
    :rtype: ProbeSpec
    :raises PerfError: If the catalog has no such probe.
    """
    for spec in CATALOG:
        if spec.probe.name == name:
            return spec
    raise PerfError(f"unknown probe {name}")


def plan_for(spec: ProbeSpec, repeats: int | None) -> tuple[int, int]:
    """
    Say how often a probe runs.

    :param ProbeSpec spec: The probe's spec.
    :param int | None repeats: The user's repeat count, or None.
    :returns: The measured runs and the warmup runs.
    :rtype: tuple[int, int]
    """
    runs = spec.runs if repeats is None else repeats
    return (runs, spec.warmup)


def estimate_minutes(
    probes: Sequence[PerfProbe], repeats: int | None
) -> float:
    """
    Estimate how long timing the probes takes.

    :param Sequence[PerfProbe] probes: The probes to run.
    :param int | None repeats: The user's repeat count, or None.
    :returns: Minutes, from the rough time of each run.
    :rtype: float
    """
    seconds = 0.0
    for probe in probes:
        spec = spec_of(probe.name)
        runs, warmup = plan_for(spec, repeats)
        seconds += spec.seconds * (runs + warmup)
    return seconds / SECONDS_PER_MINUTE
