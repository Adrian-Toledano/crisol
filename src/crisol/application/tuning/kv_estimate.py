"""KV cache size from the GGUF header, the cache types and the context.

Formula (exact integer math, bytes):

    heads = sum(kv heads of every layer)
    K bytes = heads * key_length * context * bytes per element of K
    V bytes = heads * value_length * context * bytes per element of V
    KV bytes = K bytes + V bytes

The K and V types are independent (`--cache-type-k`, `--cache-type-v`).
Bytes per element are exact fractions: f16 2, q8_0 34/32, q4_0 18/32.

Spike S5 checked this formula against the "KV buffer size" line of the
load log (exact). The server allocates the context rounded up to 256, so
callers pass `padded_context(size)`; `kv_bytes` itself takes the size as
given.

The file holds functions only.
"""

from crisol.domain.gguf import GgufHeader
from crisol.domain.kv_cache import side_bytes


def kv_bytes(
    header: GgufHeader, k_type: str, v_type: str, context_length: int
) -> int:
    """
    Compute the KV cache size for a context.

    :param GgufHeader header: The model's attention geometry.
    :param str k_type: The K cache type, such as `"f16"`.
    :param str v_type: The V cache type.
    :param int context_length: The `--ctx-size`, at least 1.
    :returns: The K plus V size in bytes.
    :rtype: int
    :raises ValueError: If the context is below 1 or a type is unknown.
    """
    if context_length < 1:
        raise ValueError("context_length must be at least 1")
    heads = sum(header.kv_heads_per_layer)
    k_elements = heads * header.key_length * context_length
    v_elements = heads * header.value_length * context_length
    return side_bytes(k_elements, k_type) + side_bytes(v_elements, v_type)


def kv_bytes_per_token(header: GgufHeader, k_type: str, v_type: str) -> int:
    """
    Compute the KV cache bytes one token of context costs.

    :param GgufHeader header: The model's attention geometry.
    :param str k_type: The K cache type.
    :param str v_type: The V cache type.
    :returns: Bytes for a context of 1 token.
    :rtype: int
    :raises ValueError: If a type is unknown.
    """
    return kv_bytes(header, k_type, v_type, 1)
