"""Tests for the llama-swap config generator (ADR-0024, ADR-0027).

The generator is pure: specs and shared settings in, YAML text out.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path
from typing import Any

import pytest
import yaml

from crisol.application.llama_swap_config import generate_llama_swap_config
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

ROOT = Path(__file__).resolve().parents[3]
SHARED = SharedSettings(base="/app/llama-server --x\n", ttl=60)


def make_spec(
    runtime_id: str = "m-1b-q4",
    context_length: int | None = 4096,
    file: str | None = "M.gguf",
    flags: tuple[str, ...] = (),
    presets: tuple[Preset, ...] = (),
    ttl: int | None = None,
) -> ModelSpec:
    """
    Build a base spec.

    :param str runtime_id: The model id.
    :param int | None context_length: The context.
    :param str | None file: The GGUF name.
    :param tuple[str, ...] flags: Extra flags.
    :param tuple[Preset, ...] presets: The presets.
    :param int | None ttl: The model ttl.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        runtime_id,
        runtime_id,
        frozenset({ModelRole.CHAT}),
        context_length,
        file=file,
        flags=flags,
        presets=presets,
        ttl=ttl,
    )


def generate(
    *specs: ModelSpec, shared: SharedSettings = SHARED
) -> dict[str, Any]:
    """
    Generate the config and parse it back.

    :param ModelSpec specs: The base specs.
    :param SharedSettings shared: The shared settings.
    :returns: The parsed document.
    :rtype: dict[str, Any]
    """
    text = generate_llama_swap_config(specs, shared)
    document: dict[str, Any] = yaml.safe_load(text)
    return document


def test_one_entry_per_model_and_preset_in_order() -> None:
    """
    Each base model and each preset becomes one entry, in file order.

    :returns: Nothing. Passes when the keys are base, preset, next base.
    :rtype: None
    """
    long = Preset("long", (), 8192)
    document = generate(make_spec(presets=(long,)), make_spec("n-2b-q8"))
    assert list(document["models"]) == ["m-1b-q4", "m-1b-q4:long", "n-2b-q8"]


def test_cmd_has_base_model_context_then_flags() -> None:
    """
    The cmd is the macro, the model file, the context, then extra flags.

    :returns: Nothing. Passes when the lines are exactly that.
    :rtype: None
    """
    document = generate(make_spec(flags=("--n-cpu-moe 28",)))
    assert document["models"]["m-1b-q4"]["cmd"] == (
        "${base}\n--model /models/M.gguf\n--ctx-size 4096\n--n-cpu-moe 28\n"
    )


def test_preset_flags_follow_base_flags_and_context_is_replaced() -> None:
    """
    A preset appends its flags and replaces the context.

    :returns: Nothing. Passes when the preset cmd shows both.
    :rtype: None
    """
    preset = Preset("long", ("--b",), 8192)
    document = generate(make_spec(flags=("--a",), presets=(preset,)))
    cmd = document["models"]["m-1b-q4:long"]["cmd"]
    assert cmd.splitlines()[2:] == ["--ctx-size 8192", "--a", "--b"]


def test_ttl_precedence_preset_then_model_then_shared() -> None:
    """
    The ttl comes from the preset, else the model, else the shared one.

    :returns: Nothing. Passes when the three entries show 5, 7 and 60.
    :rtype: None
    """
    presets = (Preset("a", (), None, 5), Preset("b", (), None))
    models = generate(make_spec(presets=presets, ttl=7))["models"]
    assert models["m-1b-q4:a"]["ttl"] == 5
    assert models["m-1b-q4:b"]["ttl"] == 7
    assert generate(make_spec())["models"]["m-1b-q4"]["ttl"] == 60


def test_no_ttl_anywhere_omits_the_key() -> None:
    """
    With no ttl at any level the entry has no ttl key.

    :returns: Nothing. Passes when `ttl` is absent.
    :rtype: None
    """
    document = generate(make_spec(), shared=SharedSettings(base="b\n"))
    assert "ttl" not in document["models"]["m-1b-q4"]


def test_shared_values_and_no_groups() -> None:
    """
    The macro and the health timeout come from shared; no groups.

    :returns: Nothing. Passes when they are written and groups is absent.
    :rtype: None
    """
    shared = SharedSettings(base="/x --y\n", health_check_timeout=300)
    document = generate(make_spec(), shared=shared)
    assert document["macros"] == {"base": "/x --y\n"}
    assert document["healthCheckTimeout"] == 300
    assert "groups" not in document


def test_model_without_file_has_no_model_flag() -> None:
    """
    A model with no file still gets an entry, without `--model`.

    :returns: Nothing. Passes when the cmd has no `--model` line.
    :rtype: None
    """
    cmd = generate(make_spec(file=None))["models"]["m-1b-q4"]["cmd"]
    assert cmd == "${base}\n--ctx-size 4096\n"


def test_missing_context_is_an_error() -> None:
    """
    A model with no context length cannot get an explicit `--ctx-size`.

    :returns: Nothing. Passes when ValueError names the model.
    :rtype: None
    """
    with pytest.raises(ValueError, match="m-1b-q4"):
        generate_llama_swap_config((make_spec(context_length=None),), SHARED)


def test_missing_base_macro_is_an_error() -> None:
    """
    Without `shared.base` the `${base}` reference would dangle.

    :returns: Nothing. Passes when ValueError names `base`.
    :rtype: None
    """
    with pytest.raises(ValueError, match="base"):
        generate_llama_swap_config((make_spec(),), SharedSettings())


def test_output_starts_with_generated_header_and_is_deterministic() -> None:
    """
    The text opens with a do-not-edit comment and repeats byte for byte.

    :returns: Nothing. Passes when the header is there and two runs match.
    :rtype: None
    """
    first = generate_llama_swap_config((make_spec(),), SHARED)
    again = generate_llama_swap_config((make_spec(),), SHARED)
    assert first == again
    assert first.startswith("# Generated from config/models.yaml")
    assert "do not edit" in first.splitlines()[0].lower()
    assert first.splitlines()[1].startswith("# Change config/models.yaml")
    assert "    cmd: |\n" in first


def test_cmd_values_hold_no_comments() -> None:
    """
    No cmd or macro value contains a `#` line.

    :returns: Nothing. Passes when no line of those values starts with `#`.
    :rtype: None
    """
    document = generate(make_spec(presets=(Preset("p", ("--a",), None),)))
    values = [m["cmd"] for m in document["models"].values()]
    values.append(document["macros"]["base"])
    assert not any("#" in value for value in values)


def test_generated_config_equals_the_current_runtime_file() -> None:
    """
    Golden: models.yaml generates the same structure as the hand file.

    :returns: Nothing. Passes when the parsed documents are equal.
    :rtype: None
    """
    registry = YamlModelRegistry(ROOT / "config" / "models.yaml")
    text = generate_llama_swap_config(registry.list(), registry.shared)
    current = (ROOT / "deploy/runtime/llama-swap.yaml").read_text()
    assert yaml.safe_load(text) == yaml.safe_load(current)


def test_models_keep_the_order_of_the_registry_not_alphabetical() -> None:
    """
    The entries are written in file order, whatever the names are.

    :returns: Nothing. Passes when `z-` comes before `a-`.
    :rtype: None
    """
    document = generate(make_spec("z-1b-q4"), make_spec("a-1b-q4"))
    assert list(document["models"]) == ["z-1b-q4", "a-1b-q4"]


def test_a_long_shared_base_stays_on_one_line() -> None:
    """
    A launch macro longer than 80 characters is not folded.

    :returns: Nothing. Passes when the macro is one line of the text.
    :rtype: None
    """
    base = "/app/llama-server " + " ".join(f"--flag-{n}" for n in range(30))
    text = generate_llama_swap_config(
        (make_spec(),), SharedSettings(base=base)
    )
    assert f"  base: {base}\n" in text
