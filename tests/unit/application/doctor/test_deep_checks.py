"""Tests for the deep editor doctor checks.

They run on `FakeDeepProbes` and an in-memory registry, so no server is
touched and no model is loaded.

The file is ordered constants, functions, then tests.
"""

from crisol.application.doctor.check import Status, run_checks
from crisol.application.doctor.deep_checks import (
    PROBE_LABELS,
    build_deep_checks,
)
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    ProbeOutcome,
    ProbeResult,
)
from crisol.infrastructure.fakes.deep_probes import FakeDeepProbes
from crisol.infrastructure.fakes.registry import InMemoryRegistry
from crisol.infrastructure.llamaswap.deep_probes import PROBE_NAMES

CHAT = frozenset({ModelRole.CHAT})
PLAIN = ModelSpec("plain", "plain-id", CHAT, 4096)
WITH_PRESET = ModelSpec(
    "tuned",
    "tuned-id",
    CHAT,
    4096,
    presets=(Preset("long", ("--temp 0.1",), 8192),),
)


def statuses(probes: FakeDeepProbes, *specs: ModelSpec) -> tuple[Status, ...]:
    """
    Run the deep checks over a registry of `specs`.

    :param FakeDeepProbes probes: The fake probe runner.
    :param ModelSpec specs: The registry specs.
    :returns: The status of each check, in order.
    :rtype: tuple[Status, ...]
    """
    checks = build_deep_checks(probes, InMemoryRegistry(list(specs)))
    return tuple(r.status for r in run_checks(checks))


def test_labels_cover_the_probe_names_in_order() -> None:
    """
    The application labels match the infrastructure probe names.

    :returns: None; a pass means the same names in the same order.
    :rtype: None
    """
    assert tuple(PROBE_LABELS) == PROBE_NAMES


def test_one_check_per_probe_and_one_run() -> None:
    """
    Five checks share one run of the probes.

    :returns: None; a pass means five PASS and exactly one call.
    :rtype: None
    """
    probes = FakeDeepProbes()
    assert statuses(probes, WITH_PRESET) == (Status.PASS,) * 5
    assert len(probes.calls) == 1


def test_picks_the_model_with_a_preset() -> None:
    """
    The base and the preset id come from the first model with a preset.

    :returns: None; a pass means the call got its runtime id and preset id.
    :rtype: None
    """
    probes = FakeDeepProbes()
    statuses(probes, PLAIN, WITH_PRESET)
    assert probes.calls == [("tuned-id", "tuned-id:long")]


def test_outcomes_map_to_statuses() -> None:
    """
    PASS is pass, UNSUPPORTED is warn and FAIL is fail.

    :returns: None; a pass means the mapped statuses, in probe order.
    :rtype: None
    """
    probes = FakeDeepProbes(
        {
            "tool-call": ProbeOutcome.FAIL,
            "infill": ProbeOutcome.UNSUPPORTED,
        }
    )
    assert statuses(probes, WITH_PRESET) == (
        Status.PASS,
        Status.FAIL,
        Status.PASS,
        Status.WARN,
        Status.PASS,
    )


def test_message_is_the_detail_and_failures_have_a_hint() -> None:
    """
    The message is the probe detail; a non-pass has a fix hint.

    :returns: None; a pass means the detail and a hint only on the FAIL.
    :rtype: None
    """
    probes = FakeDeepProbes({"chat-stream": ProbeOutcome.FAIL}, "HTTP 500")
    checks = build_deep_checks(probes, InMemoryRegistry([WITH_PRESET]))
    results = run_checks(checks)
    assert results[0].message == "HTTP 500"
    assert results[0].fix_hint is not None
    assert results[1].fix_hint is None


def test_no_preset_skips_only_the_preset_check() -> None:
    """
    Without any preset the preset probe is a skipped WARN.

    :returns: None; a pass means four results from the run and a WARN last.
    :rtype: None
    """
    probes = FakeDeepProbes()
    result = statuses(probes, PLAIN)
    assert result == (Status.PASS,) * 4 + (Status.WARN,)
    assert probes.calls == [("plain-id", "plain-id")]


def test_empty_registry_is_one_skipped_warn_and_nothing_is_sent() -> None:
    """
    With no model the probes are not called.

    :returns: None; a pass means one WARN and no call.
    :rtype: None
    """
    probes = FakeDeepProbes()
    assert statuses(probes) == (Status.WARN,)
    assert probes.calls == []


def test_no_runner_is_one_skipped_warn() -> None:
    """
    With no runner wired (the fake runtime) the check is skipped.

    :returns: None; a pass means one WARN naming the fake runtime.
    :rtype: None
    """
    checks = build_deep_checks(None, InMemoryRegistry([PLAIN]))
    results = run_checks(checks)
    assert [r.status for r in results] == [Status.WARN]
    assert "fake runtime" in results[0].message


def test_a_probe_missing_from_the_results_fails_only_its_check() -> None:
    """
    The runner returns four of the five results.

    :returns: None. A pass means the check of the missing probe is a FAIL
        and the other four stay as the runner said.
    :rtype: None
    """
    full = FakeDeepProbes()

    def runner(model_id: str, preset_id: str) -> tuple[ProbeResult, ...]:
        """
        Drop the infill result.

        :param str model_id: The model id.
        :param str preset_id: The preset id.
        :returns: Four results.
        :rtype: tuple[ProbeResult, ...]
        """
        return tuple(
            r for r in full(model_id, preset_id) if r.name != "infill"
        )

    checks = build_deep_checks(runner, InMemoryRegistry([WITH_PRESET]))
    results = run_checks(checks)
    assert [r.status for r in results] == [
        Status.PASS,
        Status.PASS,
        Status.PASS,
        Status.FAIL,
        Status.PASS,
    ]
    assert results[3].fix_hint is not None


def test_with_two_presets_the_first_one_is_asked_for() -> None:
    """
    A model has two presets.

    :returns: None. A pass means the preset id is built from the first.
    :rtype: None
    """
    two = ModelSpec(
        "tuned",
        "tuned-id",
        CHAT,
        4096,
        presets=(
            Preset("long", ("--temp 0.1",), 8192),
            Preset("short", ("--temp 0.9",), 2048),
        ),
    )
    probes = FakeDeepProbes()
    statuses(probes, two)
    assert probes.calls == [("tuned-id", "tuned-id:long")]
