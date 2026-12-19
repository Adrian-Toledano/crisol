"""A deep-probe runner that returns results given up front."""

from collections.abc import Mapping

from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.infrastructure.llamaswap.deep_probes import PROBE_NAMES


class FakeDeepProbes:
    """
    A callable that plays `run_deep_probes` with a fixed outcome per probe.

    Used by tests of the doctor checks, so no server is needed.
    """

    def __init__(
        self,
        outcomes: Mapping[str, ProbeOutcome] | None = None,
        detail: str = "fake",
    ) -> None:
        """
        Build the fake.

        :param Mapping[str, ProbeOutcome] | None outcomes: The outcome of
            each probe by name. A probe not listed passes.
        :param str detail: The detail every result carries.
        :returns: Nothing.
        :rtype: None
        """
        self._outcomes = dict(outcomes or {})
        self._detail = detail
        self.calls: list[tuple[str, str]] = []

    def __call__(
        self, model_id: str, preset_id: str
    ) -> tuple[ProbeResult, ...]:
        """
        Return one result per probe, in the real order.

        :param str model_id: The model the probes would use. Recorded.
        :param str preset_id: The preset id. Recorded.
        :returns: The results.
        :rtype: tuple[ProbeResult, ...]
        """
        self.calls.append((model_id, preset_id))
        return tuple(
            ProbeResult(
                name,
                self._outcomes.get(name, ProbeOutcome.PASS),
                self._detail,
            )
            for name in PROBE_NAMES
        )
