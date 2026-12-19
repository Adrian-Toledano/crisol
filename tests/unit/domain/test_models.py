"""Tests for the model entities and the registry error of the domain layer.

A `ModelSpec` is project-level metadata about a model: the alias people use,
the id the inference server knows it by, and the jobs it is meant for.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import timedelta

import pytest

import crisol.domain
from crisol.domain.errors import NoModelForRole
from crisol.domain.models import (
    ConfiguredModel,
    EditorRole,
    ModelCapability,
    ModelRole,
    ModelSpec,
    Preset,
    RunningModel,
    SharedSettings,
)

CHAT_ONLY = frozenset({ModelRole.CHAT})


def make_spec(**extra: object) -> ModelSpec:
    """
    Build a spec with a base alias, a 8k context and one extra flag.

    :param object extra: Fields that replace the defaults.
    :returns: The spec.
    :rtype: ModelSpec
    """
    fields: dict[str, object] = {
        "alias": "a",
        "runtime_id": "id-a",
        "roles": CHAT_ONLY,
        "context_length": 8192,
        "file": "a.gguf",
        "flags": ("--flash-attn", "on"),
    }
    fields.update(extra)
    return ModelSpec(**fields)  # type: ignore[arg-type]


def test_model_role_values_are_lowercase_names() -> None:
    """
    The three roles serialize to lowercase strings, as written in YAML.

    :returns: Nothing. Passes when each role has its lowercase value.
    :rtype: None
    """
    assert ModelRole.CHAT.value == "chat"
    assert ModelRole.CODE.value == "code"
    assert ModelRole.CRITIC.value == "critic"


def test_model_spec_keeps_its_fields() -> None:
    """
    A spec exposes the alias, runtime id, roles and context length it got.

    :returns: Nothing. Passes when every attribute matches the inputs.
    :rtype: None
    """
    spec = ModelSpec(
        alias="qwen3-8b-q4_k_m",
        runtime_id="qwen3-8b-q4",
        roles=CHAT_ONLY,
        context_length=16384,
    )
    assert spec.alias == "qwen3-8b-q4_k_m"
    assert spec.runtime_id == "qwen3-8b-q4"
    assert spec.roles == CHAT_ONLY
    assert spec.context_length == 16384


def test_model_spec_context_length_may_be_unknown() -> None:
    """
    The context length is optional, because not every model declares one.

    :returns: Nothing. Passes when None is accepted and kept.
    :rtype: None
    """
    spec = ModelSpec(
        "qwen3-8b-q4_k_m", "qwen3", CHAT_ONLY, context_length=None
    )
    assert spec.context_length is None


def test_model_spec_cannot_be_modified_after_creation() -> None:
    """
    Assigning to a field of a spec raises, so specs are immutable.

    :returns: Nothing. Passes when the assignment raises FrozenInstanceError.
    :rtype: None
    """
    spec = ModelSpec("qwen3-8b-q4_k_m", "qwen3", CHAT_ONLY, None)
    with pytest.raises(FrozenInstanceError):
        spec.alias = "other"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("build_spec", "field_name"),
    [
        pytest.param(
            lambda: ModelSpec(" ", "qwen3", CHAT_ONLY, None),
            "alias",
            id="blank-alias",
        ),
        pytest.param(
            lambda: ModelSpec("chat", "", CHAT_ONLY, None),
            "runtime_id",
            id="blank-runtime-id",
        ),
        pytest.param(
            lambda: ModelSpec("chat", "qwen3", frozenset(), None),
            "roles",
            id="no-roles",
        ),
        pytest.param(
            lambda: ModelSpec("chat", "qwen3", CHAT_ONLY, 0),
            "context_length",
            id="zero-context",
        ),
        pytest.param(
            lambda: ModelSpec("chat", "qwen3", CHAT_ONLY, -1),
            "context_length",
            id="negative-context",
        ),
    ],
)
def test_model_spec_rejects_invalid_values(
    build_spec: Callable[[], ModelSpec], field_name: str
) -> None:
    """
    An invalid spec raises ValueError that names the bad field.

    :param Callable[[], ModelSpec] build_spec: Builds a spec with one invalid
        value, supplied by the parametrize table.
    :param str field_name: The field the error message must mention.
    :returns: Nothing. Passes when ValueError is raised and names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field_name):
        build_spec()


def test_no_model_for_role_remembers_the_role() -> None:
    """
    NoModelForRole keeps the role and names it in its message.

    :returns: Nothing. Passes when the role is an attribute and in the text.
    :rtype: None
    """
    error = NoModelForRole(ModelRole.CRITIC)
    assert error.role is ModelRole.CRITIC
    assert "critic" in str(error)


def test_model_entities_are_exported_from_the_domain_package() -> None:
    """
    The domain package re-exports the model entities and error.

    :returns: Nothing. Passes when each name is in `__all__` and importable.
    :rtype: None
    """
    exported_names = ("ModelRole", "ModelSpec", "NoModelForRole")
    for name in exported_names:
        assert name in crisol.domain.__all__
        assert hasattr(crisol.domain, name)


def test_running_model_keeps_its_fields() -> None:
    """
    A running model exposes the id, state and ttl it got.

    :returns: Nothing. Passes when every attribute matches the inputs.
    :rtype: None
    """
    ttl = timedelta(seconds=300)
    model = RunningModel(id="qwen3-8b-q4_k_m", state="ready", ttl=ttl)
    assert (model.id, model.state, model.ttl) == (
        "qwen3-8b-q4_k_m",
        "ready",
        ttl,
    )


def test_running_model_ttl_may_be_none() -> None:
    """
    None means the engine never unloads the model.

    :returns: Nothing. Passes when None is accepted and kept.
    :rtype: None
    """
    assert RunningModel("qwen3-8b-q4_k_m", "ready", None).ttl is None


@pytest.mark.parametrize(
    ("model_id", "ttl", "field"),
    [("  ", None, "id"), ("qwen3-8b-q4_k_m", timedelta(seconds=-1), "ttl")],
)
def test_running_model_rejects_invalid_values(
    model_id: str, ttl: timedelta | None, field: str
) -> None:
    """
    A blank id or a negative ttl is refused, naming the field.

    :param str model_id: The id to try, from the parametrize table.
    :param timedelta | None ttl: The ttl to try, from the table.
    :param str field: The field the message must name, from the table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        RunningModel(model_id, "ready", ttl)


@pytest.mark.parametrize("ttl", [None, timedelta(0), timedelta(seconds=900)])
def test_configured_model_keeps_its_id_and_ttl(ttl: timedelta | None) -> None:
    """
    A configured model stores the id and the effective ttl as given.

    :param timedelta | None ttl: The ttl to try, from the parametrize table.
    :returns: Nothing. Passes when both fields are kept.
    :rtype: None
    """
    model = ConfiguredModel(id="qwen3-8b-q4_k_m", ttl=ttl)
    assert (model.id, model.ttl) == ("qwen3-8b-q4_k_m", ttl)


@pytest.mark.parametrize(
    ("model_id", "ttl", "field"),
    [("  ", None, "id"), ("qwen3-8b-q4_k_m", timedelta(seconds=-1), "ttl")],
)
def test_configured_model_rejects_invalid_values(
    model_id: str, ttl: timedelta | None, field: str
) -> None:
    """
    A blank id or a negative ttl is refused, naming the field.

    :param str model_id: The id to try, from the parametrize table.
    :param timedelta | None ttl: The ttl to try, from the table.
    :param str field: The field the message must name, from the table.
    :returns: Nothing. Passes when ValueError names the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match=field):
        ConfiguredModel(model_id, ttl)


def test_configured_model_cmd_defaults_to_none_and_is_kept() -> None:
    """
    The launch command is optional and stored as given.

    :returns: Nothing. Passes when the default is None and a value is kept.
    :rtype: None
    """
    assert ConfiguredModel("a", None).cmd is None
    assert ConfiguredModel("a", None, "llama-server -m x").cmd == (
        "llama-server -m x"
    )


def test_configured_model_rejects_a_blank_cmd() -> None:
    """
    A blank launch command is refused, naming the field.

    :returns: Nothing. Passes when ValueError names `cmd`.
    :rtype: None
    """
    with pytest.raises(ValueError, match="cmd"):
        ConfiguredModel("a", None, "  \n")


def test_configured_model_cannot_be_modified() -> None:
    """
    A configured model is frozen.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    model = ConfiguredModel("qwen3-8b-q4_k_m", None)
    with pytest.raises(FrozenInstanceError):
        model.id = "other"  # type: ignore[misc]


def test_model_spec_optional_fields_default_to_empty() -> None:
    """
    A spec built with the four old fields has no file, source or presets.

    :returns: Nothing. Passes when the new fields are empty.
    :rtype: None
    """
    spec = ModelSpec("a", "id-a", CHAT_ONLY, None)
    assert spec.file is None
    assert spec.source is None
    assert spec.flags == ()
    assert spec.presets == ()


def test_preset_rejects_a_blank_name_and_a_bad_context() -> None:
    """
    A preset needs a name and, when it sets one, a context of at least 1.

    :returns: Nothing. Passes when both bad presets raise ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="name must not be blank"):
        Preset(" ", (), None)
    with pytest.raises(ValueError, match="context_length must be at least 1"):
        Preset("long", (), 0)


def test_with_preset_appends_flags_and_replaces_the_context() -> None:
    """
    The effective spec keeps the base fields, appends the preset flags
    after the base flags and takes the preset context.

    :returns: Nothing. Passes when the merged spec has the expected values.
    :rtype: None
    """
    preset = Preset("long", ("--cache-type-k", "q8_0"), 32768)
    spec = make_spec(presets=(preset,))
    merged = spec.with_preset("long")
    assert merged.alias == "a:long"
    assert merged.runtime_id == "id-a:long"
    assert merged.flags == ("--flash-attn", "on", "--cache-type-k", "q8_0")
    assert merged.context_length == 32768
    assert merged.file == "a.gguf"
    assert merged.roles == CHAT_ONLY
    assert merged.presets == ()


def test_with_preset_inherits_the_context_when_the_preset_has_none() -> None:
    """
    A preset without a context keeps the base context.

    :returns: Nothing. Passes when the context is the base one.
    :rtype: None
    """
    spec = make_spec(presets=(Preset("cpu", ("--n-cpu-moe", "8"), None),))
    assert spec.with_preset("cpu").context_length == 8192


def test_with_preset_of_an_unknown_name_raises_key_error() -> None:
    """
    Asking for a preset the spec does not have is an error naming it.

    :returns: Nothing. Passes when KeyError is raised.
    :rtype: None
    """
    with pytest.raises(KeyError, match="nope"):
        make_spec().with_preset("nope")


def test_ttl_defaults_to_none_and_must_be_at_least_one() -> None:
    """
    A spec and a preset have no ttl unless given, and reject a ttl below 1.

    :returns: Nothing. Passes when the default is None and bad values raise.
    :rtype: None
    """
    assert ModelSpec("a", "id-a", CHAT_ONLY, None).ttl is None
    assert Preset("long", (), None).ttl is None
    with pytest.raises(ValueError, match="ttl must be at least 1"):
        ModelSpec("a", "id-a", CHAT_ONLY, None, ttl=0)
    with pytest.raises(ValueError, match="ttl must be at least 1"):
        Preset("long", (), None, ttl=0)


def test_with_preset_takes_the_preset_ttl_or_inherits_the_base_one() -> None:
    """
    A preset ttl replaces the base ttl; without one the base ttl is kept.

    :returns: Nothing. Passes when both merged specs carry the right ttl.
    :rtype: None
    """
    presets = (Preset("short", (), None, ttl=60), Preset("same", (), None))
    spec = make_spec(ttl=900, presets=presets)
    assert spec.with_preset("short").ttl == 60
    assert spec.with_preset("same").ttl == 900


def test_effective_ttl_prefers_the_spec_over_the_shared_default() -> None:
    """
    The ttl of a spec (already merged with its preset) wins over the shared
    default, which applies only when the spec has none.

    :returns: Nothing. Passes when each case gives the expected value.
    :rtype: None
    """
    assert make_spec(ttl=900).effective_ttl(300) == 900
    assert make_spec().effective_ttl(300) == 300
    assert make_spec().effective_ttl(None) is None


def test_shared_settings_reject_non_positive_numbers() -> None:
    """
    The shared timeouts, when set, are at least 1 second.

    :returns: Nothing. Passes when each bad value raises ValueError.
    :rtype: None
    """
    with pytest.raises(ValueError, match="ttl must be at least 1"):
        SharedSettings(ttl=0)
    with pytest.raises(ValueError, match="health_check_timeout"):
        SharedSettings(health_check_timeout=0)
    assert SharedSettings() == SharedSettings(None, None, None)


def test_blank_shared_base_and_spec_file_are_rejected() -> None:
    """
    A blank shared `base` and a blank spec `file` are rejected, each alone.

    :returns: Nothing. Passes when both raise ValueError naming the field.
    :rtype: None
    """
    with pytest.raises(ValueError, match="base must not be blank"):
        SharedSettings(base="  ")
    with pytest.raises(ValueError, match="file must not be blank"):
        ModelSpec("a", "id-a", CHAT_ONLY, None, file=" ")


def test_with_preset_matches_the_whole_preset_name() -> None:
    """
    A prefix of a preset name is not that preset.

    :returns: Nothing. Passes when `fa` raises KeyError and `fast` works.
    :rtype: None
    """
    spec = make_spec(presets=(Preset("fast", (), None),))
    with pytest.raises(KeyError):
        spec.with_preset("fa")
    assert spec.with_preset("fast").runtime_id.endswith(":fast")


def test_with_preset_does_not_match_a_longer_name() -> None:
    """
    The name asked for must be the preset's whole name.

    :returns: Nothing. Passes when `fastest` raises KeyError though the
        preset `fast` exists.
    :rtype: None
    """
    spec = make_spec(presets=(Preset("fast", (), None),))
    with pytest.raises(KeyError):
        spec.with_preset("fastest")


def test_editor_role_and_capability_values_match_continue_names() -> None:
    """
    The editor roles and the capability serialize as Continue writes them.

    :returns: Nothing. Passes when each member has its Continue value.
    :rtype: None
    """
    assert [role.value for role in EditorRole] == [
        "chat",
        "edit",
        "apply",
        "autocomplete",
    ]
    assert ModelCapability.TOOL_USE.value == "tool_use"


def test_editor_fields_default_to_chat_edit_apply_and_no_capability() -> None:
    """
    A spec that sets neither field gets the default editor roles.

    :returns: Nothing. Passes when the roles are chat, edit, apply in that
        order and the capabilities are None (derive them).
    :rtype: None
    """
    spec = make_spec()
    assert spec.editor_roles == (
        EditorRole.CHAT,
        EditorRole.EDIT,
        EditorRole.APPLY,
    )
    assert spec.capabilities is None


def test_empty_capabilities_are_an_explicit_opt_out() -> None:
    """
    An empty tuple is valid and stays distinct from None.

    :returns: Nothing. Passes when () is kept and is not None.
    :rtype: None
    """
    spec = make_spec(capabilities=())
    assert spec.capabilities == ()
    assert spec.capabilities is not None


def test_editor_fields_keep_the_given_values_apart_from_roles() -> None:
    """
    Editor roles and capabilities are kept and do not touch `roles`.

    :returns: Nothing. Passes when the fields hold the given tuples and
        `roles` is unchanged.
    :rtype: None
    """
    spec = make_spec(
        editor_roles=(EditorRole.AUTOCOMPLETE,),
        capabilities=(ModelCapability.TOOL_USE,),
    )
    assert spec.editor_roles == (EditorRole.AUTOCOMPLETE,)
    assert spec.capabilities == (ModelCapability.TOOL_USE,)
    assert spec.roles == CHAT_ONLY


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"editor_roles": ()}, "editor_roles must not be empty"),
        (
            {"editor_roles": (EditorRole.CHAT, EditorRole.CHAT)},
            "editor_roles must not repeat a role",
        ),
        (
            {
                "capabilities": (
                    ModelCapability.TOOL_USE,
                    ModelCapability.TOOL_USE,
                )
            },
            "capabilities must not repeat a capability",
        ),
    ],
)
def test_editor_fields_reject_empty_roles_and_duplicates(
    fields: dict[str, object], message: str
) -> None:
    """
    Empty editor roles and repeated values are errors naming the field.

    :param dict[str, object] fields: The editor fields to set.
    :param str message: The expected error message.
    :returns: Nothing. Passes when ValueError carries the message.
    :rtype: None
    """
    with pytest.raises(ValueError, match=message):
        make_spec(**fields)


def test_with_preset_inherits_editor_roles_and_capabilities() -> None:
    """
    A merged preset spec keeps the base model's editor fields.

    :returns: Nothing. Passes when both fields equal the base ones.
    :rtype: None
    """
    spec = make_spec(
        editor_roles=(EditorRole.CHAT,),
        capabilities=(ModelCapability.TOOL_USE,),
        presets=(Preset("fast", (), None),),
    )
    merged = spec.with_preset("fast")
    assert merged.editor_roles == (EditorRole.CHAT,)
    assert merged.capabilities == (ModelCapability.TOOL_USE,)
