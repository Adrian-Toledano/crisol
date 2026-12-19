"""Tests for merging rendered Continue models into an existing config.

The file is ordered constants, functions, then tests.
"""

from typing import Any

import pytest
import yaml

from crisol.domain.editors import InvalidEditorConfig
from crisol.infrastructure.editors.continue_editor import (
    merge_continue_config,
    rendered_names,
    validate_continue_write,
)

NEW_ONLY = {
    "name": "Crisol",
    "version": "1.2.3",
    "schema": "v1",
    "models": [
        {"name": "A", "model": "a-new"},
        {"name": "B", "model": "b-new"},
    ],
}
USER_CONFIG = (
    "# my own notes\n"
    "name: Mine\n"
    "version: 0.0.1\n"
    "rules:\n"
    "  - be brief\n"
    "models:\n"
    "  - name: A\n"
    "    model: a-old\n"
    "  - name: Z\n"
    "    model: z-old\n"
)


def rendered() -> str:
    """
    Dump the example document with a header comment, like the renderer.

    :returns: The YAML text.
    :rtype: str
    """
    return "# header\n" + yaml.safe_dump(NEW_ONLY, sort_keys=False)


def models_of(text: str) -> list[dict[str, Any]]:
    """
    Read the `models` list of a text.

    :param str text: YAML text.
    :returns: The items.
    :rtype: list[dict[str, Any]]
    """
    return list(yaml.safe_load(text)["models"])


def test_empty_existing_text_takes_every_entry() -> None:
    """
    Check an empty file gets all entries and no header comment.

    :returns: Nothing; a pass means both names are added and none skipped.
    :rtype: None
    """
    result = merge_continue_config("", rendered(), replace=False)
    assert result.added == ("A", "B")
    assert result.skipped == ()
    assert result.replaced == ()
    assert result.dropped == 0
    assert result.changed is True
    assert [m["name"] for m in models_of(result.text)] == ["A", "B"]
    assert "# header" not in result.text


def test_other_keys_and_models_are_kept() -> None:
    """
    Check the user's keys and models stay and only new names are added.

    :returns: Nothing; a pass means keys, order and old items are intact.
    :rtype: None
    """
    result = merge_continue_config(USER_CONFIG, rendered(), replace=False)
    document = yaml.safe_load(result.text)
    assert document["name"] == "Mine"
    assert document["version"] == "0.0.1"
    assert document["rules"] == ["be brief"]
    assert result.added == ("B",)
    assert result.skipped == ("A",)
    assert models_of(result.text) == [
        {"name": "A", "model": "a-old"},
        {"name": "Z", "model": "z-old"},
        {"name": "B", "model": "b-new"},
    ]


def test_replace_swaps_a_same_name_item_in_place() -> None:
    """
    Check replace puts the new item where the old one was.

    :returns: Nothing; a pass means A is new, order is kept, B is added.
    :rtype: None
    """
    result = merge_continue_config(USER_CONFIG, rendered(), replace=True)
    assert result.replaced == ("A",)
    assert result.added == ("B",)
    assert result.skipped == ()
    assert models_of(result.text) == [
        {"name": "A", "model": "a-new"},
        {"name": "Z", "model": "z-old"},
        {"name": "B", "model": "b-new"},
    ]


def test_a_file_without_models_gets_the_list() -> None:
    """
    Check a mapping with no `models` key gets one.

    :returns: Nothing; a pass means the other key stays.
    :rtype: None
    """
    result = merge_continue_config("name: Mine\n", rendered(), False)
    document = yaml.safe_load(result.text)
    assert document["name"] == "Mine"
    assert result.added == ("A", "B")


def test_models_null_counts_as_empty() -> None:
    """
    Check `models:` with no value is treated as an empty list.

    :returns: Nothing; a pass means both entries are added.
    :rtype: None
    """
    result = merge_continue_config("models:\n", rendered(), False)
    assert result.added == ("A", "B")


@pytest.mark.parametrize(
    "existing",
    ["models: [unclosed\n", "models: nope\n", "- a\n- b\n", "key: : :\n"],
)
def test_invalid_existing_text_raises(existing: str) -> None:
    """
    Check bad YAML, a non-list `models` or a non-mapping root is refused.

    :param str existing: The bad file text.
    :returns: Nothing; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    with pytest.raises(InvalidEditorConfig):
        merge_continue_config(existing, rendered(), replace=False)


def test_items_without_a_name_are_kept() -> None:
    """
    Check a user item with no name is left alone.

    :returns: Nothing; a pass means it stays and the entries are added.
    :rtype: None
    """
    existing = "models:\n  - provider: openai\n"
    result = merge_continue_config(existing, rendered(), replace=False)
    assert models_of(result.text)[0] == {"provider": "openai"}
    assert result.added == ("A", "B")


def test_rendered_names_lists_the_names_in_order() -> None:
    """
    The names of the rendered models are read without the caller parsing.

    :returns: None; a pass means ("A", "B") comes back.
    :rtype: None
    """
    assert rendered_names(rendered()) == ("A", "B")


def test_a_good_merge_passes_the_check() -> None:
    """
    The check accepts what the merge wrote, with and without replace.

    :returns: None; a pass means no exception.
    :rtype: None
    """
    for replace in (False, True):
        result = merge_continue_config(USER_CONFIG, rendered(), replace)
        validate_continue_write(result.text, USER_CONFIG, rendered())


def test_the_check_accepts_a_new_file_written_as_rendered() -> None:
    """
    A missing file is written as the rendered text; the blank is "".

    :returns: None; a pass means no exception.
    :rtype: None
    """
    validate_continue_write(rendered(), "", rendered())


@pytest.mark.parametrize(
    "mutate",
    [
        lambda doc: {**doc, "rules": ["changed"]},
        lambda doc: {k: v for k, v in doc.items() if k != "rules"},
        lambda doc: {**doc, "models": doc["models"][:-1]},
        lambda doc: {**doc, "models": doc["models"][1:]},
        lambda doc: {
            **doc,
            "models": [{**doc["models"][-1], "model": "other"}],
        },
    ],
)
def test_the_check_catches_a_bad_write(mutate: Any) -> None:
    """
    The check raises when a key or another model changed, or ours is gone.

    :param Any mutate: Turns the good document into a broken one.
    :returns: None; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    good = yaml.safe_load(
        merge_continue_config(USER_CONFIG, rendered(), False).text
    )
    broken = yaml.safe_dump(mutate(good), sort_keys=False)
    with pytest.raises(InvalidEditorConfig):
        validate_continue_write(broken, USER_CONFIG, rendered())


@pytest.mark.parametrize("text", ["- a\n- b\n", "just text", "a: [", ""])
def test_the_check_refuses_text_that_is_not_a_mapping(text: str) -> None:
    """
    The check raises for a written text that is not a YAML mapping.

    :param str text: The written text.
    :returns: None; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    with pytest.raises(InvalidEditorConfig):
        validate_continue_write(text, USER_CONFIG, rendered())


UNORDERED_CONFIG = (
    "zeta: 1\n"
    "name: Café ñ\n"
    "alpha: 2\n"
    "models:\n"
    "  - name: Z\n"
    "    model: z-old\n"
    "    note: café\n"
)
LONG_VALUE = "word " * 60


def test_the_merge_keeps_the_key_order_and_non_ascii_text() -> None:
    """
    The merged text keeps the user's key order and writes real characters.

    :returns: None; a pass means the top-level keys are in the original
        order, the accents are not escaped and the models are in order.
    :rtype: None
    """
    result = merge_continue_config(UNORDERED_CONFIG, rendered(), False)
    assert list(yaml.safe_load(result.text)) == [
        "zeta",
        "name",
        "alpha",
        "models",
    ]
    assert "name: Café ñ\n" in result.text
    assert "note: café\n" in result.text
    assert [m["name"] for m in models_of(result.text)] == ["Z", "A", "B"]


def test_a_long_value_is_not_wrapped() -> None:
    """
    A long string stays on one line.

    :returns: None; a pass means the value is on a single line.
    :rtype: None
    """
    existing = f"models:\n  - name: Z\n    note: {LONG_VALUE.strip()}\n"
    result = merge_continue_config(existing, rendered(), False)
    assert f"note: {LONG_VALUE.strip()}\n" in result.text


def test_a_model_that_is_not_an_object_is_kept_and_passes_the_check() -> None:
    """
    A string among the models is kept and the check does not crash on it.

    :returns: None; a pass means the string is still there and no error.
    :rtype: None
    """
    existing = "models:\n  - just a string\n  - name: Z\n    model: z\n"
    result = merge_continue_config(existing, rendered(), False)
    assert "just a string" in list[Any](yaml.safe_load(result.text)["models"])
    validate_continue_write(result.text, existing, rendered())


def test_the_check_catches_a_changed_or_lost_other_model() -> None:
    """
    A changed model that is not ours and a lost plain string both fail.

    :returns: None; a pass means InvalidEditorConfig for each case.
    :rtype: None
    """
    existing = "models:\n  - just a string\n  - name: Z\n    model: z\n"
    good = yaml.safe_load(
        merge_continue_config(existing, rendered(), False).text
    )
    changed = {
        **good,
        "models": [
            good["models"][0],
            {"name": "Z", "model": "other"},
            *good["models"][2:],
        ],
    }
    lost = {**good, "models": good["models"][1:]}
    for broken in (changed, lost):
        with pytest.raises(InvalidEditorConfig, match=r"^another model"):
            validate_continue_write(
                yaml.safe_dump(broken, sort_keys=False), existing, rendered()
            )


def test_each_check_failure_has_its_own_message() -> None:
    """
    Each refusal says what is wrong, in the words the CLI prints.

    :returns: None; a pass means the exact message for each case.
    :rtype: None
    """
    good = yaml.safe_load(
        merge_continue_config(USER_CONFIG, rendered(), False).text
    )
    cases = (
        (
            {**good, "models": good["models"][:-1]},
            "some Crisol models are missing",
        ),
        ({**good, "rules": ["x"]}, "another key differs from the original"),
        (
            {
                **good,
                "models": [
                    good["models"][0],
                    {"name": "Z", "model": "q"},
                    good["models"][2],
                ],
            },
            "another model differs from the original",
        ),
    )
    for broken, message in cases:
        with pytest.raises(InvalidEditorConfig) as raised:
            validate_continue_write(
                yaml.safe_dump(broken, sort_keys=False),
                USER_CONFIG,
                rendered(),
            )
        assert str(raised.value) == message


def test_each_refused_file_has_its_own_message() -> None:
    """
    Unusable existing text is refused with a message that says why.

    :returns: None; a pass means each message starts as documented.
    :rtype: None
    """
    cases = (
        ("a: [", r"^not valid YAML \(.+"),
        ("- a\n", "^the top level is not a mapping$"),
        ("models: 3\n", "^'models' is not a list$"),
    )
    for text, pattern in cases:
        with pytest.raises(InvalidEditorConfig, match=pattern):
            merge_continue_config(text, rendered(), False)
