"""Tests for the response catalog.

The file is ordered constants, then tests.
"""

import pytest

from crisol.domain.tuning import (
    Goal,
    NoiseClass,
    Source,
    Summary,
)
from crisol.domain.tuning_catalog import (
    RESPONSE_CATALOG,
    response_by_name,
    response_names,
)

EXPECTED_NAMES = (
    "gen_tps",
    "prompt_tps",
    "ttft_s",
    "load_s",
    "vram_used_mb",
    "vram_free_mb",
    "kv_cache_est_mb",
    "extra_ctx_tokens",
    "power_w",
    "gpu_temp_c",
    "gpu_clock_mhz",
    "throttle_share",
    "energy_j_per_token",
)


def test_catalog_lists_the_planned_responses_once_each() -> None:
    """
    The catalog holds the thirteen responses of the plan, without repeats.

    :returns: None. A pass means the names, in order, are the expected
        ones.
    :rtype: None
    """
    assert response_names() == EXPECTED_NAMES
    assert len(set(response_names())) == len(RESPONSE_CATALOG)


def test_response_by_name_returns_the_entry() -> None:
    """
    Looking up a name returns the entry with that name.

    :returns: None. A pass means `gen_tps` comes back with its unit and
        its default goal.
    :rtype: None
    """
    response = response_by_name("gen_tps")
    assert (response.unit, response.goal) == ("tok/s", Goal.MAXIMIZE)


def test_response_by_name_refuses_an_unknown_name() -> None:
    """
    An unknown name raises and the message lists the known ones.

    :returns: None. A pass means ValueError names the bad name.
    :rtype: None
    """
    with pytest.raises(ValueError, match="no_such"):
        response_by_name("no_such")


@pytest.mark.parametrize(
    ("name", "source", "summary"),
    [
        ("power_w", Source.SENSOR, Summary.MEAN),
        ("gpu_temp_c", Source.SENSOR, Summary.MAX),
        ("gen_tps", Source.REQUEST, Summary.MEDIAN),
        ("energy_j_per_token", Source.DERIVED, Summary.NONE),
        ("kv_cache_est_mb", Source.COMPUTED, Summary.NONE),
    ],
)
def test_limits_use_the_summary_the_plan_names(
    name: str, source: Source, summary: Summary
) -> None:
    """
    Power uses the mean and temperature the maximum of the decode samples.

    :param str name: The response, from the table.
    :param Source source: Its expected source.
    :param Summary summary: Its expected summary.
    :returns: None. A pass means source and summary match the table.
    :rtype: None
    """
    response = response_by_name(name)
    assert (response.source, response.summary) == (source, summary)


def test_computed_responses_have_no_noise() -> None:
    """
    A response computed from the model file is deterministic.

    :returns: None. A pass means every computed entry has noise NONE.
    :rtype: None
    """
    computed = [r for r in RESPONSE_CATALOG if r.source is Source.COMPUTED]
    assert computed
    assert all(r.noise is NoiseClass.NONE for r in computed)


@pytest.mark.parametrize(
    "name",
    ["ttft_s", "load_s", "vram_used_mb", "power_w", "gpu_temp_c"],
)
def test_cost_responses_default_to_minimize(name: str) -> None:
    """
    Time, memory used, power and temperature default to "lower is better".

    :param str name: The response, from the list.
    :returns: None. A pass means its goal is MINIMIZE.
    :rtype: None
    """
    assert response_by_name(name).goal is Goal.MINIMIZE
