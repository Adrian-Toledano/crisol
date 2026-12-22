"""Tests for the tune checks of the CPU backend (ADR-0039).

Pure checks on an experiment: no GPU, no Docker, no server.

The file is ordered constants, functions, then tests.
"""

from dataclasses import replace

from crisol.application.tuning.cpu_backend import cpu_tune_blocker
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
)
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
