"""The deep editor probes against a real, throwaway llama-swap.

The test is `slow`: `make check` and CI skip it. It runs only when
`CRISOL_PROBE_URL` points at a throwaway server (never the stack on port
8080, which the test refuses) and `CRISOL_PROBE_MODEL` names a model it
serves. `CRISOL_PROBE_PRESET` may name a preset id; it defaults to
`<model>:probe`, which the throwaway config must define.

The file is ordered constants, functions, then tests.
"""

import os
from urllib.parse import urlparse

import pytest

from crisol.domain.models import ProbeOutcome, ProbeResult
from crisol.infrastructure.llamaswap.deep_probes import (
    INFILL,
    run_deep_probes,
)

pytestmark = pytest.mark.slow

URL_VARIABLE = "CRISOL_PROBE_URL"
MODEL_VARIABLE = "CRISOL_PROBE_MODEL"
PRESET_VARIABLE = "CRISOL_PROBE_PRESET"
USER_STACK_PORT = 8080
LIVE_TIMEOUT_SECONDS = 300.0


def live_results() -> tuple[ProbeResult, ...]:
    """
    Run the probes against the throwaway server, or skip.

    :returns: The results.
    :rtype: tuple[ProbeResult, ...]
    """
    url = os.environ.get(URL_VARIABLE)
    model = os.environ.get(MODEL_VARIABLE)
    if not url or not model:
        pytest.skip(f"set {URL_VARIABLE} and {MODEL_VARIABLE}")
    if urlparse(url).port == USER_STACK_PORT:
        pytest.skip("refusing to probe the stack on port 8080")
    preset = os.environ.get(PRESET_VARIABLE, f"{model}:probe")
    return run_deep_probes(
        url, model, preset, timeout_seconds=LIVE_TIMEOUT_SECONDS
    )


def test_every_probe_but_infill_passes_on_a_real_server() -> None:
    """
    Run the five probes against a throwaway llama-swap.

    :returns: None. A pass means all but /infill pass.
    :rtype: None
    """
    results = live_results()
    failed = [
        (r.name, r.detail)
        for r in results
        if r.name != INFILL and r.outcome is not ProbeOutcome.PASS
    ]
    assert failed == []


def test_infill_is_never_a_failure_on_a_real_server() -> None:
    """
    Run the probes and look at /infill only.

    :returns: None. A pass means it passes or is reported unsupported.
    :rtype: None
    """
    infill = next(r for r in live_results() if r.name == INFILL)
    assert infill.outcome in (ProbeOutcome.PASS, ProbeOutcome.UNSUPPORTED)
