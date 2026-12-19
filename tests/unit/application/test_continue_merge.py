"""Tests for merging rendered Continue models into an existing config.

The file is ordered constants, functions, then tests.
"""

from typing import Any

import pytest
import yaml

from crisol.application.continue_merge import (
    InvalidContinueConfig,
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
    :returns: Nothing; a pass means InvalidContinueConfig is raised.
    :rtype: None
    """
    with pytest.raises(InvalidContinueConfig):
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
    :returns: None; a pass means InvalidContinueConfig is raised.
    :rtype: None
    """
    good = yaml.safe_load(
        merge_continue_config(USER_CONFIG, rendered(), False).text
    )
    broken = yaml.safe_dump(mutate(good), sort_keys=False)
    with pytest.raises(InvalidContinueConfig):
        validate_continue_write(broken, USER_CONFIG, rendered())


@pytest.mark.parametrize("text", ["- a\n- b\n", "just text", "a: [", ""])
def test_the_check_refuses_text_that_is_not_a_mapping(text: str) -> None:
    """
    The check raises for a written text that is not a YAML mapping.

    :param str text: The written text.
    :returns: None; a pass means InvalidContinueConfig is raised.
    :rtype: None
    """
    with pytest.raises(InvalidContinueConfig):
        validate_continue_write(text, USER_CONFIG, rendered())
