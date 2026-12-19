"""Tests for FakeDeepProbes."""

import inspect

from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.infrastructure.fakes.deep_probes import FakeDeepProbes
from crisol.infrastructure.llamaswap.deep_probes import (
    PROBE_NAMES,
    run_deep_probes,
)


def test_every_probe_passes_by_default() -> None:
    """
    Call the fake with no configuration.

    :returns: None. A pass means one passing result per probe, in order.
    :rtype: None
    """
    results = FakeDeepProbes()("m", "m:p")
    assert [r.name for r in results] == list(PROBE_NAMES)
    assert {r.outcome for r in results} == {ProbeOutcome.PASS}


def test_a_configured_outcome_applies_to_that_probe_only() -> None:
    """
    Make /infill unsupported.

    :returns: None. A pass means only the infill result changes.
    :rtype: None
    """
    fake = FakeDeepProbes({"infill": ProbeOutcome.UNSUPPORTED})
    by_name = {r.name: r.outcome for r in fake("m", "m:p")}
    assert by_name.pop("infill") is ProbeOutcome.UNSUPPORTED
    assert set(by_name.values()) == {ProbeOutcome.PASS}


def test_calls_are_recorded() -> None:
    """
    Call the fake twice.

    :returns: None. A pass means both argument pairs are kept.
    :rtype: None
    """
    fake = FakeDeepProbes()
    fake("a", "a:p")
    fake("b", "b:p")
    assert fake.calls == [("a", "a:p"), ("b", "b:p")]


def test_the_fake_takes_the_arguments_the_runner_leaves_open() -> None:
    """
    Compare the fake's call with the real runner, minus what bootstrap binds.

    :returns: None. A pass means the same positional names and the same
        result type, so the fake cannot drift from `run_deep_probes`.
    :rtype: None
    """
    real = list(inspect.signature(run_deep_probes).parameters)
    fake = list(inspect.signature(FakeDeepProbes().__call__).parameters)
    assert real[1:3] == fake
    results = FakeDeepProbes()("m", "m:p")
    assert all(type(result) is ProbeResult for result in results)
