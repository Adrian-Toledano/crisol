"""Tests for the editor model entries built from the registry.

The file is ordered constants, classes, functions, then tests.
"""

import pytest

from crisol.application.editor_entries import (
    build_entry,
    display_name,
    editor_entries,
)
from crisol.domain.editors import EditorEntry
from crisol.domain.errors import ModelNotFound
from crisol.domain.models import (
    EditorRole,
    ModelCapability,
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)
from crisol.infrastructure.fakes.registry import InMemoryRegistry

SHARED = SharedSettings(base="/app/llama-server --jinja")
NO_JINJA = SharedSettings(base="/app/llama-server --parallel 1")
CHAT = frozenset({ModelRole.CHAT})
LONG = Preset("long", ("--temp 0.1",), 32768)
NO_TEMPLATE = Preset("raw", ("--no-jinja",), None)


def make(alias: str = "qwen3-8b-q4_k_m", **fields: object) -> ModelSpec:
    """
    Build a spec with a context length of 8192 unless overridden.

    :param str alias: The alias, also used as the runtime id.
    :param object fields: Other `ModelSpec` fields.
    :returns: The spec.
    :rtype: ModelSpec
    """
    values: dict[str, object] = {"context_length": 8192, **fields}
    return ModelSpec(alias, alias, CHAT, **values)  # type: ignore[arg-type]


def entries_of(
    specs: tuple[ModelSpec, ...],
    shared: SharedSettings = SHARED,
    models: tuple[str, ...] = (),
    include_presets: bool = False,
) -> tuple[tuple[str, str], ...]:
    """
    Build entries and keep their name and id.

    :param tuple[ModelSpec, ...] specs: The registry specs.
    :param SharedSettings shared: The shared settings.
    :param tuple[str, ...] models: The model filter.
    :param bool include_presets: Whether presets are listed.
    :returns: Pairs of display name and model id.
    :rtype: tuple[tuple[str, str], ...]
    """
    found = editor_entries(
        InMemoryRegistry(specs), shared, models, include_presets
    )
    return tuple((entry.name, entry.model_id) for entry in found)


def one(spec: ModelSpec, shared: SharedSettings = SHARED) -> EditorEntry:
    """
    Build the entries of one spec and return the first.

    :param ModelSpec spec: The spec.
    :param SharedSettings shared: The shared settings.
    :returns: The first entry.
    :rtype: EditorEntry
    """
    return editor_entries(InMemoryRegistry((spec,)), shared)[0]


def test_default_roles_have_no_autocomplete() -> None:
    """
    A model gets chat, edit and apply by default.

    :returns: Nothing. Passes when those three roles come back.
    :rtype: None
    """
    assert one(make()).roles == (
        EditorRole.CHAT,
        EditorRole.EDIT,
        EditorRole.APPLY,
    )


def test_autocomplete_only_when_the_model_lists_it() -> None:
    """
    A model that lists autocomplete gets it; the rest do not.

    :returns: Nothing. Passes when only the marked model has it.
    :rtype: None
    """
    marked = make(
        "code-1b-q8_0",
        editor_roles=(EditorRole.CHAT, EditorRole.AUTOCOMPLETE),
    )
    found = editor_entries(InMemoryRegistry((make(), marked)), SHARED)
    assert EditorRole.AUTOCOMPLETE not in found[0].roles
    assert EditorRole.AUTOCOMPLETE in found[1].roles


def test_entry_carries_id_and_context() -> None:
    """
    The entry has the runtime id and the context length.

    :returns: Nothing. Passes when both match the spec.
    :rtype: None
    """
    entry = one(make(context_length=4096))
    assert entry.model_id == "qwen3-8b-q4_k_m"
    assert entry.context_length == 4096


def test_presets_are_off_by_default() -> None:
    """
    Presets are not listed unless asked for.

    :returns: Nothing. Passes when only the base is listed.
    :rtype: None
    """
    spec = make(presets=(LONG,))
    assert entries_of((spec,)) == (("Qwen3 8B", "qwen3-8b-q4_k_m"),)


def test_presets_follow_their_base_when_asked() -> None:
    """
    With presets on, each follows its base with a flat readable name.

    :returns: Nothing. Passes when the order, names and ids match.
    :rtype: None
    """
    first = make(presets=(LONG,))
    second = make("code-1b-q8_0")
    assert entries_of((first, second), include_presets=True) == (
        ("Qwen3 8B", "qwen3-8b-q4_k_m"),
        ("Qwen3 8B · long", "qwen3-8b-q4_k_m:long"),
        ("Code 1B", "code-1b-q8_0"),
    )


def test_preset_context_is_its_own_override() -> None:
    """
    A preset reports its own context; one without an override inherits.

    :returns: Nothing. Passes when both contexts are right.
    :rtype: None
    """
    spec = make(presets=(LONG, NO_TEMPLATE))
    found = editor_entries(
        InMemoryRegistry((spec,)), SHARED, include_presets=True
    )
    assert [entry.context_length for entry in found] == [8192, 32768, 8192]


def test_tool_use_derived_from_jinja_in_the_base() -> None:
    """
    `--jinja` in the shared base gives tool_use; its absence does not.

    :returns: Nothing. Passes when the capability follows the flag.
    :rtype: None
    """
    assert one(make()).capabilities == (ModelCapability.TOOL_USE,)
    assert one(make(), NO_JINJA).capabilities == ()


def test_tool_use_derived_from_model_flags() -> None:
    """
    `--jinja` in the model flags counts when the base lacks it.

    :returns: Nothing. Passes when tool_use is derived.
    :rtype: None
    """
    spec = make(flags=("--jinja",))
    assert one(spec, NO_JINJA).capabilities == (ModelCapability.TOOL_USE,)


def test_preset_flags_take_part_in_the_derivation() -> None:
    """
    A preset that adds `--jinja` gets tool_use; its base does not.

    :returns: Nothing. Passes when only the preset has it.
    :rtype: None
    """
    spec = make(presets=(Preset("tools", ("--jinja",), None),))
    found = editor_entries(
        InMemoryRegistry((spec,)), NO_JINJA, include_presets=True
    )
    assert found[0].capabilities == ()
    assert found[1].capabilities == (ModelCapability.TOOL_USE,)


def test_explicit_empty_capabilities_opt_out() -> None:
    """
    An explicit empty tuple means none, even with `--jinja`.

    :returns: Nothing. Passes when no capability is listed.
    :rtype: None
    """
    assert one(make(capabilities=())).capabilities == ()


def test_explicit_capabilities_are_used_as_given() -> None:
    """
    An explicit list wins over the derivation.

    :returns: Nothing. Passes when the list is kept without `--jinja`.
    :rtype: None
    """
    spec = make(capabilities=(ModelCapability.TOOL_USE,))
    assert one(spec, NO_JINJA).capabilities == (ModelCapability.TOOL_USE,)


def test_filter_by_alias_and_runtime_id() -> None:
    """
    The filter accepts an alias or a runtime id and keeps order.

    :returns: Nothing. Passes when only the named models are listed.
    :rtype: None
    """
    first = ModelSpec("small", "qwen3-1b-q8_0", CHAT, 8192)
    second = make("code-1b-q8_0")
    third = make("phi4-4b-q4_k_m")
    names = ("phi4-4b-q4_k_m", "small")
    found = entries_of((first, second, third), models=names)
    assert [model_id for _, model_id in found] == [
        "qwen3-1b-q8_0",
        "phi4-4b-q4_k_m",
    ]


def test_unknown_filter_name_is_an_error() -> None:
    """
    An unknown model name raises, naming it.

    :returns: Nothing. Passes when ModelNotFound is raised.
    :rtype: None
    """
    with pytest.raises(ModelNotFound, match="nope"):
        entries_of((make(),), models=("nope",))


def test_empty_registry_is_an_error() -> None:
    """
    A registry with no models raises a clear error.

    :returns: Nothing. Passes when ValueError mentions the registry.
    :rtype: None
    """
    with pytest.raises(ValueError, match="no models"):
        entries_of(())


def test_missing_context_length_is_an_error() -> None:
    """
    A model without a context length cannot be listed.

    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="context_length"):
        entries_of((make(context_length=None),))


@pytest.mark.parametrize(
    ("model_id", "expected"),
    [
        ("qwen3-8b-q4_k_m", "Qwen3 8B"),
        ("qwen3.5-1.7b-q8_0", "Qwen3.5 1.7B"),
        ("qwen3-30b-a3b-q4_k_m", "Qwen3 30B-A3B"),
        ("code-moe", "code-moe"),
        ("Qwen3-8B-Q4", "Qwen3-8B-Q4"),
    ],
)
def test_display_name_rule(model_id: str, expected: str) -> None:
    """
    A canonical id gives family and size; others keep their id.

    :param str model_id: The runtime id.
    :param str expected: The display name.
    :returns: Nothing. Passes when the name matches.
    :rtype: None
    """
    assert display_name(model_id) == expected


def test_same_display_name_appends_the_quant() -> None:
    """
    Two models that would share a name get the quant appended.

    :returns: Nothing. Passes when both names differ by quant.
    :rtype: None
    """
    specs = (make("qwen3-8b-q4_k_m"), make("qwen3-8b-q8_0"))
    names = [name for name, _ in entries_of(specs)]
    assert names == ["Qwen3 8B Q4_K_M", "Qwen3 8B Q8_0"]


def test_collision_names_do_not_depend_on_the_filter() -> None:
    """
    Filtering to one of two clashing models keeps its long name.

    :returns: Nothing. Passes when the quant is still appended.
    :rtype: None
    """
    specs = (make("qwen3-8b-q4_k_m"), make("qwen3-8b-q8_0"))
    found = entries_of(specs, models=("qwen3-8b-q8_0",))
    assert found == (("Qwen3 8B Q8_0", "qwen3-8b-q8_0"),)


def test_include_presets_defaults_to_off_in_the_function() -> None:
    """
    Called without the argument, the function lists no presets.

    :returns: Nothing. Passes when only the base entry comes back.
    :rtype: None
    """
    spec = make(presets=(LONG,))
    found = editor_entries(InMemoryRegistry((spec,)), SHARED)
    assert [entry.model_id for entry in found] == [spec.runtime_id]


def test_presets_with_a_named_model_keep_only_that_base_presets() -> None:
    """
    Naming a model with presets on lists its presets, not the others'.

    :returns: Nothing. Passes when the other base and its preset are out.
    :rtype: None
    """
    first = make(presets=(LONG,))
    second = make("code-1b-q8_0", presets=(LONG,))
    found = entries_of(
        (first, second), models=("code-1b-q8_0",), include_presets=True
    )
    assert [model_id for _, model_id in found] == [
        "code-1b-q8_0",
        "code-1b-q8_0:long",
    ]


def test_a_named_preset_with_presets_on_keeps_its_base_presets() -> None:
    """
    `base:preset` plus presets on lists that preset, not other bases'.

    :returns: Nothing. Passes when only the named preset is listed, as the
        base itself is not named and no other base leaks in.
    :rtype: None
    """
    first = make(presets=(LONG, NO_TEMPLATE))
    second = make("code-1b-q8_0", presets=(LONG,))
    found = entries_of(
        (first, second),
        models=("qwen3-8b-q4_k_m:long",),
        include_presets=True,
    )
    assert [model_id for _, model_id in found] == ["qwen3-8b-q4_k_m:long"]


def test_build_entry_without_a_context_length_names_the_model() -> None:
    """
    The entry builder itself refuses a spec with no context length.

    :returns: Nothing. Passes when ValueError names the model and field.
    :rtype: None
    """
    bare = ModelSpec("a", "a", CHAT, None)
    with pytest.raises(ValueError, match="a: context_length is required"):
        build_entry(bare, bare, {"a": "a"}, SHARED)
