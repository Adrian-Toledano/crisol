"""Doctor checks that send real requests (`doctor --deep`, Phase 5).

The probes load a model, so they run only on request. One run of the five
probes is shared by five checks, one per probe, so the model loads once.
`bootstrap` supplies the runner (a callable) and the tests supply
`FakeDeepProbes`. No port is needed (plan 4, commit 83).

The model comes from the registry: the first one that has a preset (so
the preset probe has something to ask for), else the first one.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.application.doctor.check import (
    FAKE_SKIPPED,
    Check,
    CheckResult,
    Status,
)
from crisol.domain.model_ids import join_id
from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.domain.ports import ModelRegistry

DeepProbes = Callable[[str, str], tuple[ProbeResult, ...]]

PROBE_LABELS = {
    "chat-stream": "Editor deep: streamed chat",
    "tool-call": "Editor deep: tool call",
    "completions": "Editor deep: /v1/completions",
    "infill": "Editor deep: /infill",
    "preset": "Editor deep: preset id",
}
PRESET_NAME = "preset"
STATUS_OF = {
    ProbeOutcome.PASS: Status.PASS,
    ProbeOutcome.UNSUPPORTED: Status.WARN,
    ProbeOutcome.FAIL: Status.FAIL,
}
DEEP_SKIPPED_NAME = "Editor deep probes"
NO_MODEL = CheckResult(
    Status.WARN,
    "skipped: the registry has no model to probe",
    "crisol model add, then run doctor --deep again",
)
NO_PRESET = CheckResult(
    Status.WARN, "skipped: no model has a preset to ask for", None
)
PROBE_HINT = (
    "Run the request by hand against the same model and read the "
    "llama-swap log (docker compose logs llama-swap)"
)
NOT_RUN = CheckResult(Status.FAIL, "the probe returned no result", PROBE_HINT)


@dataclass(frozen=True, slots=True)
class DeepTarget:
    """
    What the probes ask for.

    :ivar str model_id: The runtime id of the model to load.
    :ivar str preset_id: The `<id>:<preset>` id, or the model id again
        when no model has a preset.
    :ivar bool has_preset: Whether `preset_id` is a real preset.
    """

    model_id: str
    preset_id: str
    has_preset: bool


class DeepRun:
    """
    Runs the probes at most once, when the first check asks.

    :ivar DeepProbes probes: The runner.
    :ivar DeepTarget target: What it is asked for.
    """

    def __init__(self, probes: DeepProbes, target: DeepTarget) -> None:
        """
        Build the run.

        :param DeepProbes probes: The runner.
        :param DeepTarget target: What it is asked for.
        :returns: Nothing.
        :rtype: None
        """
        self._probes = probes
        self._target = target
        self._results: dict[str, ProbeResult] | None = None

    @property
    def target(self) -> DeepTarget:
        """
        Give what the probes are asked for.

        :returns: The target.
        :rtype: DeepTarget
        """
        return self._target

    def result(self, name: str) -> ProbeResult | None:
        """
        Give one probe's result, running all of them on the first call.

        :param str name: The probe name.
        :returns: The result, or None when the runner did not return it.
        :rtype: ProbeResult | None
        """
        if self._results is None:
            found = self._probes(self._target.model_id, self._target.preset_id)
            self._results = {r.name: r for r in found}
        return self._results.get(name)


class DeepProbeCheck:
    """
    Shows one probe of a shared run as a check.

    :ivar str name: The label of the check.
    """

    def __init__(self, probe_name: str, run: DeepRun) -> None:
        """
        Build the check.

        :param str probe_name: The probe it shows (a key of
            `PROBE_LABELS`).
        :param DeepRun run: The shared run.
        :returns: Nothing.
        :rtype: None
        """
        self.name = PROBE_LABELS[probe_name]
        self._probe_name = probe_name
        self._run = run

    def run(self) -> CheckResult:
        """
        Show the probe's result.

        :returns: PASS, WARN for UNSUPPORTED, FAIL for FAIL; a skipped
            WARN for the preset probe when no preset exists.
        :rtype: CheckResult
        """
        if self._probe_name == PRESET_NAME and not self._run.target.has_preset:
            return NO_PRESET
        found = self._run.result(self._probe_name)
        if found is None:
            return NOT_RUN
        hint = None if found.outcome is ProbeOutcome.PASS else PROBE_HINT
        return CheckResult(STATUS_OF[found.outcome], found.detail, hint)


class SkippedCheck:
    """
    A single check that reports why the probes did not run.

    :ivar str name: The label of the check.
    """

    name = DEEP_SKIPPED_NAME

    def __init__(self, result: CheckResult) -> None:
        """
        Build the check.

        :param CheckResult result: What it reports.
        :returns: Nothing.
        :rtype: None
        """
        self._result = result

    def run(self) -> CheckResult:
        """
        Report the reason.

        :returns: The skipped WARN.
        :rtype: CheckResult
        """
        return self._result


def build_deep_checks(
    probes: DeepProbes | None, registry: ModelRegistry
) -> list[Check]:
    """
    Make the deep checks.

    :param DeepProbes | None probes: The runner. None means nothing is
        wired (the fake runtime).
    :param ModelRegistry registry: Where the model and preset are chosen.
    :returns: Five checks sharing one run, or one skipped WARN.
    :rtype: list[Check]
    """
    if probes is None:
        return [SkippedCheck(FAKE_SKIPPED)]
    target = pick_target(registry)
    if target is None:
        return [SkippedCheck(NO_MODEL)]
    run = DeepRun(probes, target)
    return [DeepProbeCheck(name, run) for name in PROBE_LABELS]


def pick_target(registry: ModelRegistry) -> DeepTarget | None:
    """
    Choose the model and the preset id to probe.

    :param ModelRegistry registry: The model catalog.
    :returns: The first model with a preset and its first preset, else the
        first model, else None for an empty registry.
    :rtype: DeepTarget | None
    """
    specs = registry.list()
    for spec in specs:
        if spec.presets:
            preset_id = join_id(spec.runtime_id, spec.presets[0].name)
            return DeepTarget(spec.runtime_id, preset_id, True)
    if specs:
        return DeepTarget(specs[0].runtime_id, specs[0].runtime_id, False)
    return None
