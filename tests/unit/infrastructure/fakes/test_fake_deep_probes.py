"""Tests for FakeDeepProbes."""

from crisol.domain.models import ProbeOutcome
from crisol.infrastructure.fakes.deep_probes import FakeDeepProbes
from crisol.infrastructure.llamaswap.deep_probes import PROBE_NAMES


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
