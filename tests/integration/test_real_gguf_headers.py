"""Read the headers of the real local GGUF files, read-only.

The test is `slow`: `make check` and CI skip it. Run it with
`uv run pytest -m slow tests/integration/test_real_gguf_headers.py`. It
reads only the metadata of files under `~/models` and skips a file that is
absent. The facts are those of the model cards, checked against the files.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.infrastructure.gguf.reader import read_gguf_header

pytestmark = pytest.mark.slow

MODELS = Path.home() / "models"
# file, layers, heads, KV heads, head dimension
EXPECTED = [
    ("Qwen3-1.7B-Q8_0.gguf", 28, 16, 8, 128),
    ("Qwen3-8B-Q4_K_M.gguf", 36, 32, 8, 128),
]


@pytest.mark.parametrize(("name", "layers", "heads", "kv", "dim"), EXPECTED)
def test_real_header_matches_the_model_card(
    name: str, layers: int, heads: int, kv: int, dim: int
) -> None:
    """
    A real Qwen3 header gives the documented attention geometry.

    :param str name: The file under `~/models`.
    :param int layers: The expected layer count.
    :param int heads: The expected attention heads.
    :param int kv: The expected KV heads in every layer.
    :param int dim: The expected K and V head dimension.
    :returns: Nothing. Passes when the geometry matches the model card.
    :rtype: None
    """
    path = MODELS / name
    if not path.is_file():
        pytest.skip(f"{path} is not present")
    header = read_gguf_header(path)
    assert header.architecture == "qwen3"
    assert header.block_count == layers
    assert header.head_count == heads
    assert header.kv_heads_per_layer == (kv,) * layers
    assert (header.key_length, header.value_length) == (dim, dim)
    assert header.file_size_bytes == path.stat().st_size
