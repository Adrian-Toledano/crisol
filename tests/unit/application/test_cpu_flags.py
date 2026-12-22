"""Tests for the CPU runner flags (ADR-0039).

The rewrite is pure text work: no GPU, no Docker, no server.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import yaml

from crisol.application.cpu_flags import cpu_base, cpu_line
from crisol.application.llama_swap_config import generate_llama_swap_config
from crisol.domain.models import ModelRole, ModelSpec, SharedSettings
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

ROOT = Path(__file__).resolve().parents[3]
CUDA_BASE = (
    "/app/llama-server --host 127.0.0.1 --port ${PORT} "
    "--n-gpu-layers 99 --flash-attn on --cache-type-k q8_0 "
    "--cache-type-v q8_0 --parallel 1 --jinja --threads 6"
)
GPU_ONLY_FLAGS = ("--flash-attn", "--cache-type-k", "--cache-type-v")


def test_cpu_base_keeps_no_gpu_assumption() -> None:
    """
    The CPU base offloads no layers and drops flash attention and the q8
    KV cache, and keeps everything else.

    :returns: None; a pass means the exact CPU base text.
    :rtype: None
    """
    assert cpu_base(CUDA_BASE) == (
        "/app/llama-server --host 127.0.0.1 --port ${PORT} "
        "--n-gpu-layers 0 --parallel 1 --jinja --threads 6"
    )


def test_cpu_base_adds_the_missing_layer_and_thread_flags() -> None:
    """
    A base with neither flag gets `--n-gpu-layers 0` and `--threads`.

    :returns: None; a pass means both flags are present once.
    :rtype: None
    """
    words = cpu_base("/app/llama-server --jinja").split()
    assert words.count("--n-gpu-layers") == 1
    assert words[words.index("--n-gpu-layers") + 1] == "0"
    assert words.count("--threads") == 1


def test_cpu_line_drops_gpu_flags_and_zeroes_layers() -> None:
    """
    A model's own flag line loses the GPU-only flags and any layer count.

    :returns: None; a pass means unrelated flags stay and GPU ones go.
    :rtype: None
    """
    gpu_line = "--flash-attn on --cache-type-k q4_0 --jinja"
    assert cpu_line(gpu_line) == "--jinja"
    assert cpu_line("--n-gpu-layers 20") == "--n-gpu-layers 0"
    assert cpu_line("--n-cpu-moe 4") == "--n-cpu-moe 4"


def test_cuda_output_is_byte_identical_to_the_default() -> None:
    """
    Asking for `cuda` gives the same text as not asking, and it matches the
    committed runtime file in structure.

    :returns: None; a pass means the texts are equal and the structures match.
    :rtype: None
    """
    registry = YamlModelRegistry(ROOT / "config" / "models.yaml")
    specs, shared = registry.list(), registry.shared
    default = generate_llama_swap_config(specs, shared)
    assert generate_llama_swap_config(specs, shared, "cuda") == default
    runtime = (ROOT / "deploy" / "runtime" / "llama-swap.yaml").read_text()
    assert yaml.safe_load(default) == yaml.safe_load(runtime)


def test_cpu_config_has_cpu_flags_in_every_command() -> None:
    """
    With `cpu` the macro and every model flag line carry no GPU flag, and
    the macro offloads zero layers.

    :returns: None; a pass means no GPU-only flag appears in the text.
    :rtype: None
    """
    spec = ModelSpec(
        "m",
        "m",
        frozenset({ModelRole.CHAT}),
        4096,
        file="M.gguf",
        flags=("--flash-attn on",),
    )
    shared = SharedSettings(base=CUDA_BASE)
    text = generate_llama_swap_config((spec,), shared, "cpu")
    document = yaml.safe_load(text)
    assert "--n-gpu-layers 0" in document["macros"]["base"]
    for flag in GPU_ONLY_FLAGS:
        assert flag not in text
