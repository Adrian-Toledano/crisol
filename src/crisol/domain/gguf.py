"""What the header of a GGUF file says about a model's attention."""

from dataclasses import dataclass

POSITIVE_FIELDS = (
    "block_count",
    "head_count",
    "key_length",
    "value_length",
)


@dataclass(frozen=True, slots=True)
class GgufHeader:
    """
    The attention geometry read from a GGUF header, no tensors.

    :ivar str architecture: `general.architecture`, for example `qwen3`.
    :ivar int block_count: The number of layers, at least 1.
    :ivar int head_count: The attention heads (the largest value when the
        file gives one per layer), at least 1.
    :ivar tuple[int, ...] kv_heads_per_layer: KV heads of each layer, one
        entry per layer, none negative. A scalar in the file is repeated.
        A layer without attention (hybrid models) has 0.
    :ivar int key_length: The K head dimension, at least 1.
    :ivar int value_length: The V head dimension, at least 1.
    :ivar int context_length: The trained context length from the file.
    :ivar int file_size_bytes: The size of the whole file.
    """

    architecture: str
    block_count: int
    head_count: int
    kv_heads_per_layer: tuple[int, ...]
    key_length: int
    value_length: int
    context_length: int
    file_size_bytes: int

    def __post_init__(self) -> None:
        """
        Validate the header.

        :returns: Nothing.
        :rtype: None
        :raises ValueError: If a value is invalid. The message names the
            field.
        """
        for name in POSITIVE_FIELDS:
            if getattr(self, name) < 1:
                raise ValueError(f"{name} must be at least 1")
        if len(self.kv_heads_per_layer) != self.block_count:
            raise ValueError("kv_heads_per_layer must have one per layer")
        if min(self.kv_heads_per_layer) < 0:
            raise ValueError("kv_heads_per_layer must not be negative")

    @property
    def kv_elements_per_token(self) -> int:
        """
        Count the K and V elements the cache holds for one token.

        :returns: sum(kv heads) * (key_length + value_length).
        :rtype: int
        """
        heads = sum(self.kv_heads_per_layer)
        return heads * (self.key_length + self.value_length)
