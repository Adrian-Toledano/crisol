"""Tests for the model id grammar of the domain layer.

An id is `<base>` or `<base>:<preset>` (ADR-0027). Parsing is lenient about
the base shape; `is_canonical` is the strict check for new ids.

The file is ordered constants, functions, then tests.
"""

from dataclasses import FrozenInstanceError

import pytest

from crisol.domain.model_ids import (
    ModelId,
    base_of,
    full_id,
    join_id,
    split_id,
)

LENIENT_IDS = (
    "code-moe",
    "qwen3-8b-q4_k_m",
    "qwen3-8b-q4_k_m:long",
    "Qwen3.5-1.7B-Q8_0:Ctx.32k",
)
BAD_IDS = (
    "",
    ":long",
    "qwen3:",
    "a:b:c",
    "a:b:",
    "a b",
    "a@b",
    "a/b",
    "a:b/c",
    "a:b@c",
    "café",
    "a\n",
)
CANONICAL_BASES = (
    "qwen3-8b-q4_k_m",
    "qwen3.5-1.7b-q8_0",
    "llama3.1-70b-iq4_xs",
    "gemma3-27b-bf16",
    "qwen3-30b-a3b-q4_k_m",
    "x-30b-a1.5b-q4_k_m",
)
NON_CANONICAL_BASES = (
    "code-moe",
    "qwen3-8b",
    "qwen3-q4_k_m",
    "qwen3-8-q4_k_m",
    "qwen3-8b-q4-k-m",
    "qwen-coder-8b-q4_k_m",
    "Qwen3-8b-q4_k_m",
    "-8b-q4_k_m",
    "qwen3-8b-",
    "x-30b-a3b-a3b-q4_k_m",
    "x-8b-q4__k",
    "x-8b-_q4",
    "x-8b-q4_",
    "30ba3b",
    "x-b-q4",
    "x-8b-Q4_K_M",
    "x-8B-q4_k_m",
)


@pytest.mark.parametrize("text", LENIENT_IDS)
def test_parse_round_trips_through_str(text: str) -> None:
    """
    Lenient ids parse and format back to the same text.

    :param str text: An id text.
    :returns: Nothing. Passes when `str(ModelId.parse(text)) == text`.
    :rtype: None
    """
    assert str(ModelId.parse(text)) == text


def test_parse_splits_base_and_preset() -> None:
    """
    The part before the colon is the base, the part after is the preset.

    :returns: Nothing. Passes when both parts are split correctly.
    :rtype: None
    """
    parsed = ModelId.parse("qwen3-8b-q4_k_m:long")

    assert (parsed.base, parsed.preset) == ("qwen3-8b-q4_k_m", "long")


def test_parse_without_colon_has_no_preset() -> None:
    """
    A base id has a preset of None.

    :returns: Nothing. Passes when the preset is None.
    :rtype: None
    """
    assert ModelId.parse("code-moe").preset is None


@pytest.mark.parametrize("text", BAD_IDS)
def test_parse_rejects_bad_ids(text: str) -> None:
    """
    Empty parts, several colons and characters outside the set fail.

    :param str text: A malformed id text.
    :returns: Nothing. Passes when parse raises ValueError naming the id.
    :rtype: None
    """
    with pytest.raises(ValueError, match="model id"):
        ModelId.parse(text)


def test_constructor_validates_like_parse() -> None:
    """
    Building a ModelId directly applies the same rules as parse.

    :returns: Nothing. Passes when bad parts raise ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match=r"^preset must"):
        ModelId("code-moe", "a:b")
    with pytest.raises(ValueError, match=r"^preset must"):
        ModelId("code-moe", "")
    with pytest.raises(ValueError, match=r"^base must"):
        ModelId("", None)


def test_model_id_is_frozen_and_hashable() -> None:
    """
    A ModelId cannot be changed and equal ids are equal keys.

    :returns: Nothing. Passes when assignment fails and equal ids hash alike.
    :rtype: None
    """
    parsed = ModelId.parse("code-moe:long")

    with pytest.raises(FrozenInstanceError):
        parsed.base = "other"  # type: ignore[misc]
    assert {parsed: 1}[ModelId("code-moe", "long")] == 1


@pytest.mark.parametrize("base", CANONICAL_BASES)
def test_canonical_bases_are_accepted(base: str) -> None:
    """
    Bases shaped `<family>-<size>-<quant>` are canonical.

    :param str base: A canonical base id.
    :returns: Nothing. Passes when is_canonical is True, with or without a
        preset.
    :rtype: None
    """
    assert ModelId.parse(base).is_canonical()
    assert ModelId.parse(f"{base}:long").is_canonical()


@pytest.mark.parametrize("base", NON_CANONICAL_BASES)
def test_non_canonical_bases_are_rejected(base: str) -> None:
    """
    Bases that lack the family-size-quant shape are not canonical.

    :param str base: A base id that parses but is not canonical.
    :returns: Nothing. Passes when it parses and is_canonical is False.
    :rtype: None
    """
    assert not ModelId.parse(base).is_canonical()


def test_preset_shape_does_not_affect_canonical() -> None:
    """
    Only the base is checked; any allowed preset name is fine.

    :returns: Nothing. Passes when an odd preset keeps the id canonical.
    :rtype: None
    """
    assert ModelId.parse("qwen3-8b-q4_k_m:X.1_y-2").is_canonical()


def test_join_id_puts_one_colon_between_base_and_preset() -> None:
    """
    `join_id` writes the `<base>:<preset>` form.

    :returns: Nothing. Passes when the text is the base, a colon, the preset.
    :rtype: None
    """
    assert join_id("qwen3-8b-q4_k_m", "long") == "qwen3-8b-q4_k_m:long"


def test_base_of_takes_the_text_before_the_first_colon() -> None:
    """
    `base_of` drops the preset and leaves a bare base unchanged.

    :returns: Nothing. Passes when both forms give the base.
    :rtype: None
    """
    assert base_of("a-1b-q:long") == "a-1b-q"
    assert base_of("a-1b-q") == "a-1b-q"
    assert base_of("a:b:c") == "a"


def test_split_id_gives_base_and_preset_or_empty_preset() -> None:
    """
    `split_id` returns the base and the preset, empty for a bare base.

    :returns: Nothing. Passes when both forms split as expected.
    :rtype: None
    """
    assert split_id("a-1b-q:long") == ("a-1b-q", "long")
    assert split_id("a-1b-q") == ("a-1b-q", "")


def test_full_id_omits_the_separator_for_an_empty_preset() -> None:
    """
    `full_id` joins a base and a preset, or returns the bare base.

    :returns: Nothing. Passes when an empty preset leaves no colon.
    :rtype: None
    """
    assert full_id("a-1b-q", "long") == "a-1b-q:long"
    assert full_id("a-1b-q", "") == "a-1b-q"
