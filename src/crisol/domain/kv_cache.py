"""KV cache element sizes, shared by the fit check and the tuner.

Bytes per element are exact fractions, so the math stays integer.

The file is ordered constants, then functions.
"""

# Bytes per element as (numerator, denominator), by llama.cpp type name.
CACHE_TYPE_BYTES = {
    "f32": (4, 1),
    "f16": (2, 1),
    "bf16": (2, 1),
    "q8_0": (34, 32),
    "q5_1": (24, 32),
    "q5_0": (22, 32),
    "q4_1": (20, 32),
    "q4_0": (18, 32),
    "iq4_nl": (18, 32),
}


def side_bytes(elements: int, cache_type: str) -> int:
    """
    Convert a count of cache elements to bytes.

    :param int elements: The number of elements.
    :param str cache_type: The llama.cpp cache type name.
    :returns: elements * bytes per element, rounded down.
    :rtype: int
    :raises ValueError: If the cache type is unknown.
    """
    if cache_type not in CACHE_TYPE_BYTES:
        raise ValueError(f"unknown cache type: {cache_type}")
    numerator, denominator = CACHE_TYPE_BYTES[cache_type]
    return elements * numerator // denominator
