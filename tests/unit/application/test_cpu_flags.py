"""Tests for the CPU runner flags (ADR-0039).

The rewrite is pure text work: no GPU, no Docker, no server.

The file is ordered constants, functions, then tests.
"""

import shlex
from pathlib import Path

import pytest
import yaml

from crisol.application.cpu_flags import (
    DEFAULT_THREADS,
    cpu_base,
    cpu_line,
    split_flag_line,
)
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


@pytest.mark.parametrize(
    "spelling",
    ["--threads 4", "-t 4", "--threads=4", "-t=4"],
)
def test_cpu_base_keeps_a_threads_flag_in_any_spelling(spelling: str) -> None:
    """
    A base that already sets the threads, in any spelling, gets no second
    threads flag.

    :param str spelling: One spelling of the threads flag.
    :returns: None; a pass means the text is the base without GPU flags
        and carries no `--threads` default.
    :rtype: None
    """
    base = f"/app/llama-server {spelling} --flash-attn on --jinja"
    expected = f"/app/llama-server {spelling} --jinja --n-gpu-layers 0"
    assert cpu_base(base) == expected


def test_a_dropped_flag_takes_the_next_plain_word_as_its_value() -> None:
    """
    A dropped flag followed by a word that does not start with a dash
    drops that word too (its value); a flag or a `${...}` placeholder
    after it is kept.

    :returns: None; a pass means the value goes and the others stay.
    :rtype: None
    """
    assert cpu_line("--flash-attn on --jinja") == "--jinja"
    assert cpu_line("--cache-type-k q8_0 --jinja") == "--jinja"
    assert cpu_line("--flash-attn --jinja") == "--jinja"
    assert cpu_line("--flash-attn ${PORT}") == "${PORT}"
    assert cpu_line("-fa=on on") == "on"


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


def test_cuda_output_is_byte_identical_to_the_committed_file() -> None:
    """
    The CUDA text is the committed runtime file, byte for byte. That file
    was generated before the CPU backend existed (the text at Phase 12),
    so it does not depend on the code under test.

    :returns: None; a pass means the generated text equals the file text
        and asking for `cuda` equals not asking.
    :rtype: None
    """
    registry = YamlModelRegistry(ROOT / "config" / "models.yaml")
    specs, shared = registry.list(), registry.shared
    committed = (ROOT / "deploy" / "runtime" / "llama-swap.yaml").read_bytes()
    default = generate_llama_swap_config(specs, shared)
    assert default.encode("utf-8") == committed
    assert generate_llama_swap_config(specs, shared, "cuda") == default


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


def test_cpu_base_zeroes_the_short_layers_flag_without_adding_a_second() -> (
    None
):
    """
    A base that sets the layers with `-ngl` keeps one layers flag, at 0.

    :returns: None; a pass means no `--n-gpu-layers` was added and `-ngl`
        is followed by 0.
    :rtype: None
    """
    words = cpu_base("/app/llama-server -ngl 99 --threads 4").split()
    assert "--n-gpu-layers" not in words
    assert words[words.index("-ngl") + 1] == "0"


def test_cpu_base_zeroes_the_layers_flag_written_with_an_equals_sign() -> None:
    """
    A base with `--n-gpu-layers=99` or `-ngl=99` keeps one layers flag, at 0.

    :returns: None; a pass means the equals form is set to 0 and no second
        layers flag is added.
    :rtype: None
    """
    long_form = cpu_base("/app/llama-server --n-gpu-layers=99 --threads 4")
    assert "--n-gpu-layers=0" in long_form.split()
    assert long_form.count("--n-gpu-layers") == 1
    short_form = cpu_line("-ngl=99 --jinja")
    assert short_form.split() == ["-ngl=0", "--jinja"]


def test_quoted_arguments_stay_one_argument() -> None:
    """
    A value with a space keeps its quotes, in the base and in a line.

    :returns: None; a pass means a shell-style split of the result still
        has the value as one word, and `${PORT}` is left bare.
    :rtype: None
    """
    base = '/app/llama-server --port ${PORT} --alias "my  model" --jinja'
    words = shlex.split(cpu_base(base))
    assert words[words.index("--alias") + 1] == "my  model"
    assert "${PORT}" in cpu_base(base).split()
    line = shlex.split(cpu_line("--flash-attn on --alias 'a  b'"))
    assert line == ["--alias", "a  b"]


def test_cpu_base_adds_the_default_thread_count() -> None:
    """
    A base without `--threads` gets the default count, as a number.

    :returns: None; a pass means the value after `--threads` is the
        default thread count.
    :rtype: None
    """
    words = cpu_base("/app/llama-server --jinja").split()
    assert words[words.index("--threads") + 1] == str(DEFAULT_THREADS)


def test_a_dropped_flag_followed_by_a_flag_keeps_that_flag() -> None:
    """
    A GPU flag with no value does not eat the flag after it.

    :returns: None; a pass means only the GPU flag is gone.
    :rtype: None
    """
    assert cpu_line("--flash-attn --jinja") == "--jinja"


def test_only_the_value_of_a_dropped_flag_is_dropped() -> None:
    """
    The word after the value of a GPU flag is kept.

    :returns: None; a pass means the later word stays.
    :rtype: None
    """
    assert cpu_line("--flash-attn on extra") == "extra"


def test_short_gpu_flags_are_dropped_with_their_values() -> None:
    """
    The short spellings `-fa`, `-ctk` and `-ctv` go like the long ones.

    :returns: None; a pass means only the unrelated flag stays.
    :rtype: None
    """
    assert cpu_line("-fa on -ctk q8_0 -ctv q8_0 --jinja") == "--jinja"


def test_gpu_flags_in_the_equals_spelling_are_dropped() -> None:
    """
    A `--flag=value` word is dropped alone, and keeps the next word.

    :returns: None; a pass means no GPU flag and no value is left, and
        the following word is kept.
    :rtype: None
    """
    line = "--flash-attn=on --cache-type-k=q8_0 -ctv=a=b -fa=x=y=z keep"
    assert cpu_line(line) == "keep"


def test_a_layers_value_with_a_second_equals_sign_is_still_zeroed() -> None:
    """
    The flag name is what stands before the first `=`, so a value that
    holds another `=` does not hide the flag.

    :returns: None; a pass means the layers flag is recognized and zeroed
        and no second layers flag is added.
    :rtype: None
    """
    assert cpu_line("-ngl=a=b") == "-ngl=0"
    base = cpu_base("/app/llama-server -ngl=a=b --threads 6")
    assert base == "/app/llama-server -ngl=0 --threads 6"


def test_a_threads_value_with_a_second_equals_sign_is_a_threads_flag() -> None:
    """
    The flag name is what stands before the first `=`, so a threads value
    that holds another `=` still counts as the threads flag.

    :returns: None; a pass means no default `--threads` is added.
    :rtype: None
    """
    base = cpu_base("/app/llama-server --threads=a=b --n-gpu-layers 0")
    assert base == "/app/llama-server --threads=a=b --n-gpu-layers 0"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("--ubatch-size 64", ("--ubatch-size", "64")),
        ("  -ub=64 ", ("-ub", "64")),
        ("--a b c", ("--a", "b c")),
        ("--bare", ("--bare", "")),
        ("-ngl\t10", ("-ngl", "10")),
        ("-ngl \t 10 ", ("-ngl", "10")),
        ("-ub=64\tx", ("-ub", "64 x")),
        ("-ub=64 extra", ("-ub", "64 extra")),
        ("--x=a=b c", ("--x", "a=b c")),
        ("--x= y", ("--x", "y")),
        ("   ", ("", "")),
    ],
)
def test_a_flag_line_splits_in_either_spelling(
    line: str, expected: tuple[str, str]
) -> None:
    """
    The name ends at the first whitespace or `=`; the rest is the value.

    :param str line: A flag line.
    :param tuple[str, str] expected: The name and the value.
    :returns: None; a pass means the pair matches.
    :rtype: None
    """
    assert split_flag_line(line) == expected
