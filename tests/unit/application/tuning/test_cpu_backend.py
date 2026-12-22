"""Tests for the tune checks of the CPU backend (ADR-0039).

Pure checks on an experiment: no GPU, no Docker, no server.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace

import pytest

from crisol.application.tuning.cpu_backend import (
    GPU_RESPONSES,
    cpu_tune_blocker,
    flag_name,
    sets_gpu_flag,
)
from crisol.config.experiment_file import load_experiment
from crisol.domain.tuning import (
    Comparator,
    Experiment,
    Factor,
    FactorKind,
    Goal,
    Level,
    Limit,
    Objective,
    Source,
)
from crisol.domain.tuning_catalog import RESPONSE_CATALOG
from tests.unit.test_bootstrap_tune import EXPERIMENT

SPEED_ONLY = Objective("gen_tps", Goal.MAXIMIZE)
CTX = Factor("ctx", FactorKind.NUMERIC, 2048, 8192, key="context_length")


def cpu_friendly() -> Experiment:
    """
    Build an experiment with nothing that needs a GPU.

    :returns: The shipped example with a context factor, speed responses
        and no limits.
    :rtype: Experiment
    """
    return replace(
        load_experiment(EXPERIMENT),
        factors=(CTX,),
        responses=("gen_tps", "ttft_s"),
        objective=SPEED_ONLY,
    )


def test_an_experiment_with_nothing_for_a_gpu_has_no_blocker() -> None:
    """
    Let a context-and-speed experiment run on the CPU.

    :returns: None. A pass means there is no reason to refuse.
    :rtype: None
    """
    assert cpu_tune_blocker(cpu_friendly()) is None


def test_a_gpu_layers_factor_is_refused_with_its_name() -> None:
    """
    Refuse a factor that sets the layers sent to the GPU.

    :returns: None. A pass means the reason is one line naming the
        factor and the CPU backend.
    :rtype: None
    """
    layers = Factor(
        "layers", FactorKind.NUMERIC, 10, 40, flag="--n-gpu-layers"
    )
    reason = cpu_tune_blocker(replace(cpu_friendly(), factors=(layers,)))
    assert reason is not None
    assert "\n" not in reason
    assert "layers" in reason
    assert "CPU backend" in reason
    assert reason == (
        "factor 'layers' sets a GPU flag that does nothing on the CPU backend"
    )


def test_a_kv_cache_level_is_refused() -> None:
    """
    Refuse a categorical factor whose level sets the KV cache type.

    :returns: None. A pass means the reason names the factor.
    :rtype: None
    """
    kv = Factor(
        "kv",
        FactorKind.CATEGORICAL,
        levels=(
            Level("f16", ("--cache-type-k f16",)),
            Level("q8", ("--cache-type-k q8_0",)),
        ),
    )
    reason = cpu_tune_blocker(replace(cpu_friendly(), factors=(kv,)))
    assert reason is not None
    assert "kv" in reason


def test_a_gpu_objective_or_limit_is_refused() -> None:
    """
    Refuse an objective or a limit on a response only a GPU gives.

    :returns: None. A pass means both are refused and the reason names
        the response.
    :rtype: None
    """
    base = replace(
        cpu_friendly(), responses=("gen_tps", "vram_used_mb", "power_w")
    )
    limited = replace(
        base,
        objective=Objective(
            "gen_tps",
            Goal.MAXIMIZE,
            (Limit("vram_used_mb", Comparator.LE, 7000),),
        ),
    )
    goal = replace(base, objective=Objective("power_w", Goal.MINIMIZE))
    assert "vram_used_mb" in (cpu_tune_blocker(limited) or "")
    assert "power_w" in (cpu_tune_blocker(goal) or "")
    assert cpu_tune_blocker(goal) == (
        "response 'power_w' needs a GPU sensor, which the CPU backend "
        "does not have"
    )


def test_gpu_responses_that_nothing_depends_on_are_allowed() -> None:
    """
    Let an experiment list GPU responses it does not optimize or limit.

    :returns: None. A pass means there is no reason to refuse (they are
        left out of the results because no sensor reads them).
    :rtype: None
    """
    listed = replace(
        cpu_friendly(), responses=("gen_tps", "vram_used_mb", "power_w")
    )
    assert cpu_tune_blocker(listed) is None


@pytest.mark.parametrize(
    "line",
    [
        "-fa on",
        "-ctk q8_0",
        "-ctv q8_0",
        "-ngl 10",
        "--n-gpu-layers=10",
        "--flash-attn=on",
        "--cache-type-k=q8_0",
    ],
)
def test_short_flags_and_the_equals_form_are_refused(line: str) -> None:
    """
    Refuse a level that sets a GPU flag in its short or `=` spelling.

    :param str line: The flag line of the level.
    :returns: None. A pass means the factor is refused.
    :rtype: None
    """
    factor = Factor(
        "gpu",
        FactorKind.CATEGORICAL,
        levels=(Level("a", (line,)), Level("b", ("--jinja",))),
    )
    reason = cpu_tune_blocker(replace(cpu_friendly(), factors=(factor,)))
    assert reason is not None
    assert "gpu" in reason


def test_an_empty_flag_line_has_no_flag_name() -> None:
    """
    Read a blank line as no flag instead of failing with an IndexError.

    :returns: None. A pass means blank text gives an empty name and the
        name of `--flag=value` is the flag.
    :rtype: None
    """
    assert flag_name("  ") == ""
    assert flag_name("--n-gpu-layers=10") == "--n-gpu-layers"


def test_a_tab_after_the_flag_name_still_marks_a_gpu_flag() -> None:
    """
    Read the name up to any whitespace, as the old `line.split()` did.

    :returns: None. A pass means `-ngl<TAB>10` names `-ngl` and a factor
        that sets it is seen as setting a GPU flag.
    :rtype: None
    """
    assert flag_name("-ngl\t10") == "-ngl"
    factor = Factor(
        "layers",
        FactorKind.CATEGORICAL,
        levels=(Level("a", ("-ngl\t10",)), Level("b", ("--jinja",))),
    )
    assert sets_gpu_flag(factor)


def test_the_gpu_responses_follow_the_catalog() -> None:
    """
    Every sensor response of the catalog, and the energy that is derived
    from it, is a GPU response; no request or computed one is.

    :returns: None. A pass means the sets are equal.
    :rtype: None
    """
    sensor = {r.name for r in RESPONSE_CATALOG if r.source is Source.SENSOR}
    assert set(GPU_RESPONSES) == sensor | {"energy_j_per_token"}
