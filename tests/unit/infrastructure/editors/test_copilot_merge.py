"""Tests for merging a rendered Copilot group into chatLanguageModels.json.

The file is ordered constants, functions, then tests.
"""

import json
from typing import Any

import pytest

from crisol.domain.editors import InvalidEditorConfig
from crisol.infrastructure.editors.copilot_editor import (
    merge_copilot_config,
    validate_copilot_write,
)

KEY_REFERENCE = "${input:chat.lm.secret.-302051a9}"
OTHER_GROUP = {
    "name": "Mine",
    "vendor": "customendpoint",
    "apiKey": "${input:chat.lm.secret.1}",
    "models": [{"id": "x", "name": "X", "url": "http://x/v1"}],
}
NAMED_ELSEWHERE = {"name": "Crisol", "vendor": "other", "models": []}
INCOMING_MODELS = [
    {"id": "a", "name": "A", "url": "http://h/v1", "toolCalling": True},
    {"id": "b", "name": "B", "url": "http://h/v1", "toolCalling": False},
]
INCOMING = [
    {
        "name": "Crisol",
        "vendor": "customendpoint",
        "apiType": "chat-completions",
        "models": INCOMING_MODELS,
    }
]
PLACEHOLDER = {"id": "", "name": "", "url": "", "toolCalling": True}
OLD_A = {"id": "a", "name": "A old", "url": "http://old/v1"}


def dumped(document: Any) -> str:
    """
    Write a document as the tab-indented JSON VS Code keeps.

    :param Any document: The value.
    :returns: The text.
    :rtype: str
    """
    return json.dumps(document, indent="\t") + "\n"


def crisol_group(models: list[Any]) -> dict[str, Any]:
    """
    Build an existing Crisol group with a key reference.

    :param list[dict[str, Any]] models: Its models.
    :returns: The group.
    :rtype: dict[str, Any]
    """
    return {
        "name": "Crisol",
        "vendor": "customendpoint",
        "apiKey": KEY_REFERENCE,
        "apiType": "chat-completions",
        "models": models,
    }


def merged(existing: Any, replace: bool = False) -> Any:
    """
    Merge the incoming group into a document.

    :param Any existing: The existing document value.
    :param bool replace: Whether same-id models are replaced.
    :returns: The merge result.
    :rtype: Any
    """
    return merge_copilot_config(dumped(existing), dumped(INCOMING), replace)


def test_empty_array_gets_the_group() -> None:
    """
    An empty array gets the rendered group, without a key.

    :returns: None; a pass means the group is the only item, no apiKey, and
        both names are added.
    :rtype: None
    """
    result = merged([])
    assert json.loads(result.text) == INCOMING
    assert result.added == ("A", "B")
    assert result.changed is True


def test_other_groups_are_untouched_and_ours_is_appended() -> None:
    """
    A file without our group keeps its groups and gets ours after them.

    :returns: None; a pass means the old group is equal and ours is last.
    :rtype: None
    """
    result = merged([OTHER_GROUP, NAMED_ELSEWHERE])
    document = json.loads(result.text)
    assert document == [OTHER_GROUP, NAMED_ELSEWHERE, *INCOMING]


def test_existing_group_keeps_its_fields_and_adds_models() -> None:
    """
    Our group keeps its key reference and own fields; missing ids are added.

    :returns: None; a pass means the apiKey stays and the ids are a, b, c.
    :rtype: None
    """
    own = {"id": "c", "name": "C", "url": "http://c/v1"}
    result = merged([crisol_group([own])])
    group = json.loads(result.text)[0]
    assert group["apiKey"] == KEY_REFERENCE
    assert group["apiType"] == "chat-completions"
    assert [m["id"] for m in group["models"]] == ["c", "a", "b"]
    assert result.added == ("A", "B")


def test_placeholder_models_are_dropped() -> None:
    """
    A model with an empty id is removed from our group.

    :returns: None; a pass means no empty id remains and the drop is counted.
    :rtype: None
    """
    result = merged([crisol_group([PLACEHOLDER])])
    group = json.loads(result.text)[0]
    assert [m["id"] for m in group["models"]] == ["a", "b"]
    assert result.dropped == 1


def test_only_an_empty_string_id_is_a_placeholder() -> None:
    """
    A model with no id key or a null id is kept; only `""` is dropped.

    :returns: None; a pass means the two odd models stay first in the
        group, the empty id is gone and `dropped` is 1.
    :rtype: None
    """
    no_id = {"name": "No id"}
    null_id = {"id": None, "name": "Null id"}
    result = merged([crisol_group([no_id, null_id, PLACEHOLDER])])
    kept = json.loads(result.text)[0]["models"]
    assert kept[:2] == [no_id, null_id]
    assert result.dropped == 1


def test_a_placeholder_alone_is_a_change() -> None:
    """
    Dropping a placeholder counts as a change even with nothing to add.

    :returns: None; a pass means `changed` is true and nothing is added.
    :rtype: None
    """
    group = crisol_group([PLACEHOLDER, *INCOMING_MODELS])
    result = merged([group])
    assert result.added == ()
    assert result.changed is True


def test_same_id_is_skipped_unless_replace() -> None:
    """
    A same-id model is kept as it was; `replace` swaps it in place.

    :returns: None; a pass means skipped without replace, replaced with it,
        in the same position.
    :rtype: None
    """
    existing = [crisol_group([OLD_A])]
    kept = merged(existing)
    assert kept.skipped == ("A",)
    assert json.loads(kept.text)[0]["models"][0] == OLD_A
    swapped = merged(existing, replace=True)
    assert swapped.replaced == ("A",)
    assert json.loads(swapped.text)[0]["models"][0] == INCOMING_MODELS[0]


def test_nothing_to_do_is_unchanged() -> None:
    """
    A file that already has every model is not a change.

    :returns: None; a pass means `changed` is false and all are skipped.
    :rtype: None
    """
    result = merged([crisol_group(list(INCOMING_MODELS))])
    assert result.changed is False
    assert result.skipped == ("A", "B")


def test_output_is_tab_indented() -> None:
    """
    The new text is indented with tabs and ends in a newline.

    :returns: None; a pass means the second line starts with a tab.
    :rtype: None
    """
    text = merged([]).text
    assert text.splitlines()[1].startswith("\t{")
    assert text.endswith("\n")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "// comment\n[]\n",
        '[\n\t// note\n\t{"name": "x"}\n]\n',
        "[1, 2,]",
        "[NaN]",
        "{}",
        '{"name": "Crisol"}',
        "[1]",
    ],
)
def test_unusable_files_are_refused(text: str) -> None:
    """
    JSONC, bad JSON, a non-array or a non-group item raises.

    :param str text: The bad file text.
    :returns: None; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    with pytest.raises(InvalidEditorConfig):
        merge_copilot_config(text, dumped(INCOMING), False)


def test_a_group_with_models_that_is_not_a_list_is_refused() -> None:
    """
    Our group with a `models` that is not a list raises.

    :returns: None; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    group = {"name": "Crisol", "vendor": "customendpoint", "models": 3}
    with pytest.raises(InvalidEditorConfig):
        merged([group])


def test_validation_accepts_a_good_write() -> None:
    """
    The check passes for the merge's own output.

    :returns: None; a pass means nothing is raised.
    :rtype: None
    """
    existing = dumped([OTHER_GROUP, crisol_group([PLACEHOLDER, OLD_A])])
    result = merge_copilot_config(existing, dumped(INCOMING), True)
    validate_copilot_write(result.text, existing, dumped(INCOMING))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda doc: doc[1:],
        lambda doc: [{**doc[0], "name": "Changed"}, *doc[1:]],
        lambda doc: [*doc[:-1], {**doc[-1], "models": []}],
        lambda _doc: {"not": "an array"},
    ],
)
def test_validation_catches_a_bad_write(mutate: Any) -> None:
    """
    The check raises when another group changes, or ours loses its models.

    :param Any mutate: Turns the good document into a broken one.
    :returns: None; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    existing = dumped([OTHER_GROUP])
    good = json.loads(
        merge_copilot_config(existing, dumped(INCOMING), False).text
    )
    with pytest.raises(InvalidEditorConfig):
        validate_copilot_write(
            dumped(mutate(good)), existing, dumped(INCOMING)
        )


def test_validation_needs_every_rendered_id_not_just_one() -> None:
    """
    A written group that holds only one of two rendered ids is refused.

    :returns: None; a pass means InvalidEditorConfig says some Crisol
        models are missing.
    :rtype: None
    """
    written = dumped([OTHER_GROUP, crisol_group(INCOMING_MODELS[:1])])
    with pytest.raises(InvalidEditorConfig) as raised:
        validate_copilot_write(
            written, dumped([OTHER_GROUP]), dumped(INCOMING)
        )
    assert str(raised.value) == "some Crisol models are missing"


def test_validation_refuses_text_that_is_not_json() -> None:
    """
    The check raises for text that no longer parses.

    :returns: None; a pass means InvalidEditorConfig is raised.
    :rtype: None
    """
    with pytest.raises(InvalidEditorConfig):
        validate_copilot_write("[", "[]", dumped(INCOMING))


def test_a_group_with_non_object_models_is_kept_and_passes_the_check() -> None:
    """
    Strange items in our group's models are kept, not a crash.

    :returns: None; a pass means the merge keeps a string, a list and a
        model whose id is a list, and the check raises nothing.
    :rtype: None
    """
    strange = ["x", [1], {"id": ["unhashable"]}, 7]
    existing = dumped([crisol_group(strange)])
    result = merge_copilot_config(existing, dumped(INCOMING), False)
    kept = json.loads(result.text)[0]["models"]
    assert kept[: len(strange)] == strange
    validate_copilot_write(result.text, existing, dumped(INCOMING))


ACCENTED_MODELS = [
    {"id": "a", "name": "Café ñ", "url": "http://h/v1"},
]


def refusal(text: str) -> str:
    """
    Run the merge on a text and give the message of its refusal.

    :param str text: The existing file text.
    :returns: The message.
    :rtype: str
    """
    with pytest.raises(InvalidEditorConfig) as raised:
        merge_copilot_config(text, dumped(INCOMING), False)
    return str(raised.value)


def test_dropped_counts_every_placeholder_and_a_new_group_drops_none() -> None:
    """
    The number of placeholders removed is exact.

    :returns: None; a pass means 2 for two placeholders, 0 without any and
        0 when the group is new.
    :rtype: None
    """
    two = [PLACEHOLDER, OLD_A, PLACEHOLDER]
    assert merged([crisol_group(two)]).dropped == 2
    assert merged([crisol_group([OLD_A])]).dropped == 0
    assert merged([crisol_group([PLACEHOLDER])]).dropped == 1
    assert merged([]).dropped == 0
    assert merged([OTHER_GROUP]).dropped == 0


def test_a_group_without_models_gets_them_and_a_non_ascii_name_stays() -> None:
    """
    A group with no `models` key takes the new ones; accents are not escaped.

    :returns: None; a pass means both models added, and the text holds the
        real characters.
    :rtype: None
    """
    group = {"name": "Crisol", "vendor": "customendpoint"}
    result = merge_copilot_config(
        dumped([group]),
        dumped([{**INCOMING[0], "models": ACCENTED_MODELS}]),
        False,
    )
    assert result.added == ("Café ñ",)
    assert "Café ñ" in result.text
    assert "\\u" not in result.text


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[", r"^not strict JSON \(.+"),
        ('[{"a": NaN}]', r"^not strict JSON \(NaN is not valid JSON\)$"),
        ('[{"a": Infinity}]', "Infinity is not valid JSON"),
        ('[{"a": -Infinity}]', "-Infinity is not valid JSON"),
        ("{}", "^the top level is not an array$"),
        ("[1]", "^an item of the array is not an object$"),
        (
            '[{"name": "Crisol", "vendor": "customendpoint", "models": 3}]',
            "^'models' of the Crisol group is not a list$",
        ),
    ],
)
def test_each_refused_file_says_why(text: str, message: str) -> None:
    """
    Unusable text is refused with its own message, NaN included.

    :param str text: The existing file text.
    :param str message: A regular expression the message must match.
    :returns: None; a pass means InvalidEditorConfig with that message.
    :rtype: None
    """
    with pytest.raises(InvalidEditorConfig, match=message):
        merge_copilot_config(text, dumped(INCOMING), False)


@pytest.mark.parametrize(
    ("written", "message"),
    [
        ([OTHER_GROUP], "the Crisol group is missing"),
        ([OTHER_GROUP, crisol_group([])], "some Crisol models are missing"),
        (
            [OTHER_GROUP, {"name": "Crisol", "vendor": "customendpoint"}],
            "some Crisol models are missing",
        ),
        (
            [{**OTHER_GROUP, "apiKey": "x"}, crisol_group(INCOMING_MODELS)],
            "another group differs from the original",
        ),
    ],
)
def test_each_validation_failure_has_its_own_message(
    written: Any, message: str
) -> None:
    """
    Each way a write can be wrong raises its own message and no other.

    :param Any written: The broken document.
    :param str message: The exact message expected.
    :returns: None; a pass means InvalidEditorConfig with that message.
    :rtype: None
    """
    with pytest.raises(InvalidEditorConfig) as raised:
        validate_copilot_write(
            dumped(written), dumped([OTHER_GROUP]), dumped(INCOMING)
        )
    assert str(raised.value) == message
