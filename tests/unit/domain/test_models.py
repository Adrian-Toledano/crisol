"""Tests for the model entities and the registry error of the domain layer.

A `ModelSpec` is project-level metadata about a model: the alias people use,
the id the inference server knows it by, and the jobs it is meant for.

The file is ordered constants, functions, then tests.
"""

from collections.abc import Callable
from dataclasses import FrozenInstanceError

import pytest

import crisol.domain
from crisol.domain.errors import NoModelForRole
from crisol.domain.models import ModelRole, ModelSpec

CHAT_ONLY = frozenset({ModelRole.CHAT})
MODEL_NAMES_EXPORTED_BY_DOMAIN = ("ModelRole", "ModelSpec", "NoModelForRole")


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
        alias="chat-dense",
        runtime_id="qwen3-8b-q4",
        roles=CHAT_ONLY,
        context_length=16384,
    )
    assert spec.alias == "chat-dense"
    assert spec.runtime_id == "qwen3-8b-q4"
    assert spec.roles == CHAT_ONLY
    assert spec.context_length == 16384


def test_model_spec_context_length_may_be_unknown() -> None:
    """
    The context length is optional, because not every model declares one.

    :returns: Nothing. Passes when None is accepted and kept.
    :rtype: None
    """
    spec = ModelSpec("chat-dense", "qwen3", CHAT_ONLY, context_length=None)
    assert spec.context_length is None


def test_model_spec_cannot_be_modified_after_creation() -> None:
    """
    Assigning to a field of a spec raises, so specs are immutable.

    :returns: Nothing. Passes when the assignment raises FrozenInstanceError.
    :rtype: None
    """
    spec = ModelSpec("chat-dense", "qwen3", CHAT_ONLY, None)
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
    for name in MODEL_NAMES_EXPORTED_BY_DOMAIN:
        assert name in crisol.domain.__all__
        assert hasattr(crisol.domain, name)
