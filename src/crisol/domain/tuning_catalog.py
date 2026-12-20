"""The response catalog: every output a tuning experiment may pick.

The user lists response names in the experiment file; the names must be in
this catalog. Noise classes come from the Phase 6 spikes where they were
measured and from the Phase 7 research otherwise (docs/research/
phase-7-parameters.md section 2).
"""

from crisol.domain.tuning import (
    Goal,
    NoiseClass,
    Response,
    Source,
    Summary,
)

RESPONSE_CATALOG = (
    Response(
        "gen_tps",
        "Generation speed",
        "tok/s",
        Goal.MAXIMIZE,
        Source.REQUEST,
        NoiseClass.LOW,
        Summary.MEDIAN,
    ),
    Response(
        "prompt_tps",
        "Prompt speed",
        "tok/s",
        Goal.MAXIMIZE,
        Source.REQUEST,
        NoiseClass.LOW,
        Summary.MEDIAN,
    ),
    Response(
        "ttft_s",
        "Time to first token",
        "s",
        Goal.MINIMIZE,
        Source.REQUEST,
        NoiseClass.LOW,
        Summary.MEDIAN,
    ),
    Response(
        "load_s",
        "Model load time",
        "s",
        Goal.MINIMIZE,
        Source.REQUEST,
        NoiseClass.MEDIUM,
        Summary.NONE,
    ),
    Response(
        "vram_used_mb",
        "VRAM used",
        "MiB",
        Goal.MINIMIZE,
        Source.SENSOR,
        NoiseClass.LOW,
        Summary.MAX,
    ),
    Response(
        "vram_free_mb",
        "VRAM free",
        "MiB",
        Goal.MAXIMIZE,
        Source.SENSOR,
        NoiseClass.LOW,
        Summary.MAX,
    ),
    Response(
        "kv_cache_est_mb",
        "KV cache (estimated)",
        "MiB",
        Goal.MINIMIZE,
        Source.COMPUTED,
        NoiseClass.NONE,
        Summary.NONE,
    ),
    Response(
        "extra_ctx_tokens",
        "Extra context tokens that fit (estimated)",
        "tokens",
        Goal.MAXIMIZE,
        Source.COMPUTED,
        NoiseClass.NONE,
        Summary.NONE,
    ),
    Response(
        "power_w",
        "GPU power",
        "W",
        Goal.MINIMIZE,
        Source.SENSOR,
        NoiseClass.MEDIUM,
        Summary.MEAN,
    ),
    Response(
        "gpu_temp_c",
        "GPU temperature",
        "C",
        Goal.MINIMIZE,
        Source.SENSOR,
        NoiseClass.LOW,
        Summary.MAX,
    ),
    Response(
        "gpu_clock_mhz",
        "GPU SM clock",
        "MHz",
        Goal.MAXIMIZE,
        Source.SENSOR,
        NoiseClass.MEDIUM,
        Summary.MEAN,
    ),
    Response(
        "throttle_share",
        "Share of samples with a throttle reason",
        "fraction",
        Goal.MINIMIZE,
        Source.SENSOR,
        NoiseClass.MEDIUM,
        Summary.MEAN,
    ),
    Response(
        "energy_j_per_token",
        "Energy per generated token",
        "J/token",
        Goal.MINIMIZE,
        Source.DERIVED,
        NoiseClass.MEDIUM,
        Summary.NONE,
    ),
)


def response_names() -> tuple[str, ...]:
    """
    List the catalog names.

    :returns: The names in catalog order.
    :rtype: tuple[str, ...]
    """
    return tuple(response.name for response in RESPONSE_CATALOG)


def response_by_name(name: str) -> Response:
    """
    Find a catalog entry.

    :param str name: The response name.
    :returns: The entry with that name.
    :rtype: Response
    :raises ValueError: If the name is not in the catalog. The message
        lists the known names.
    """
    for response in RESPONSE_CATALOG:
        if response.name == name:
            return response
    raise ValueError(f"unknown response {name!r}; known: {response_names()}")
