"""Tests for the shape of the domain ports.

A port is a `Protocol`. Its behavior is checked by a contract test written
against every implementation (tests/contracts). The tests here only check what
a Protocol can promise by itself: its method names and its documentation.

The file is ordered classes, then functions, then tests.
"""

from collections.abc import Iterator
from typing import Any

import pytest

import crisol.domain
from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult
from crisol.domain.models import ModelRole, ModelSpec
from crisol.domain.ports import (
    GpuSensor,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
    ModelStore,
)
from crisol.domain.tuning_runs import GpuReading


class CompleteProvider:
    """
    A class with both LLMProvider methods and no relation to the port.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Not implemented, only the shape matters here.

        :param ChatRequest request: Ignored.
        :returns: Never returns.
        :rtype: ChatResult
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Not implemented, only the shape matters here.

        :param ChatRequest request: Ignored.
        :returns: Never returns.
        :rtype: Iterator[ChatChunk]
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError


class ChatOnlyProvider:
    """
    A class that has `chat` but no `stream_chat`.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Not implemented, only the shape matters here.

        :param ChatRequest request: Ignored.
        :returns: Never returns.
        :rtype: ChatResult
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError


class CompleteRegistry:
    """
    A class with all three ModelRegistry methods and no link to the port.
    """

    def get(self, alias: str) -> ModelSpec:
        """
        Not implemented, only the shape matters here.

        :param str alias: Ignored.
        :returns: Never returns.
        :rtype: ModelSpec
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError

    def list(self) -> tuple[ModelSpec, ...]:
        """
        Not implemented, only the shape matters here.

        :returns: Never returns.
        :rtype: tuple[ModelSpec, ...]
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError

    def default_for(self, role: ModelRole) -> ModelSpec:
        """
        Not implemented, only the shape matters here.

        :param ModelRole role: Ignored.
        :returns: Never returns.
        :rtype: ModelSpec
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError


class PartialRegistry:
    """
    A class that has `get` and `list` but no `default_for`.
    """

    def get(self, alias: str) -> ModelSpec:
        """
        Not implemented, only the shape matters here.

        :param str alias: Ignored.
        :returns: Never returns.
        :rtype: ModelSpec
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError

    def list(self) -> tuple[ModelSpec, ...]:
        """
        Not implemented, only the shape matters here.

        :returns: Never returns.
        :rtype: tuple[ModelSpec, ...]
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError


class ReadingSensor:
    """
    A class with `read` and no relation to the GpuSensor port.
    """

    def read(self) -> GpuReading | None:
        """
        Not implemented, only the shape matters here.

        :returns: Never returns.
        :rtype: GpuReading | None
        :raises NotImplementedError: Always.
        """
        raise NotImplementedError


def test_class_with_chat_and_stream_chat_is_an_llm_provider() -> None:
    """
    Any class with the two methods satisfies the port, with no inheritance.

    :returns: Nothing. Passes when isinstance accepts the complete class.
    :rtype: None
    """
    assert isinstance(CompleteProvider(), LLMProvider)


def test_class_missing_stream_chat_is_not_an_llm_provider() -> None:
    """
    A class that lacks one of the two methods does not satisfy the port.

    :returns: Nothing. Passes when isinstance rejects the partial class.
    :rtype: None
    """
    assert not isinstance(ChatOnlyProvider(), LLMProvider)


@pytest.mark.parametrize(
    "port",
    [
        LLMProvider,
        ModelRegistry,
        ModelRuntime,
        ModelConfigSource,
        ModelStore,
        GpuSensor,
    ],
)
@pytest.mark.parametrize("required_text", ["Invariants", "Since:"])
def test_port_documents_its_invariants_and_version(
    port: Any,
    required_text: str,
) -> None:
    """
    Every port docstring lists its invariants and a Since version (CLAUDE.md).

    :param Any port: A port class, supplied by the parametrize table.
    :param str required_text: A phrase the docstring must contain, supplied by
        the parametrize table.
    :returns: Nothing. Passes when the phrase is in the docstring.
    :rtype: None
    """
    assert port.__doc__ is not None
    assert required_text in port.__doc__


def test_class_with_get_list_and_default_for_is_a_model_registry() -> None:
    """
    Any class with get, list and default_for satisfies the registry port.

    :returns: Nothing. Passes when isinstance accepts the complete class.
    :rtype: None
    """
    assert isinstance(CompleteRegistry(), ModelRegistry)


def test_class_missing_default_for_is_not_a_model_registry() -> None:
    """
    A class that lacks one of the three methods does not satisfy the port.

    :returns: Nothing. Passes when isinstance rejects the partial class.
    :rtype: None
    """
    assert not isinstance(PartialRegistry(), ModelRegistry)


def test_llm_provider_is_exported_from_the_domain_package() -> None:
    """
    The domain package re-exports the port as its public API.

    :returns: Nothing. Passes when the name is in `__all__` and importable.
    :rtype: None
    """
    assert "LLMProvider" in crisol.domain.__all__
    assert crisol.domain.LLMProvider is LLMProvider


def test_model_registry_is_exported_from_the_domain_package() -> None:
    """
    The domain package re-exports the registry port as its public API.

    :returns: Nothing. Passes when the name is in `__all__` and importable.
    :rtype: None
    """
    assert "ModelRegistry" in crisol.domain.__all__
    assert crisol.domain.ModelRegistry is ModelRegistry


def test_model_store_requires_its_five_methods() -> None:
    """
    A class with `files`, `inspect`, `read_head`, `download` and `remove` is
    a store, and one missing a method is not.

    :returns: Nothing. Passes when only the class with all five matches.
    :rtype: None
    """

    class Full:
        files = inspect = read_head = staticmethod(lambda: None)
        download = remove = staticmethod(lambda: None)

    class NoReadHead:
        files = inspect = download = remove = staticmethod(lambda: None)

    assert isinstance(Full(), ModelStore)
    assert not isinstance(NoReadHead(), ModelStore)


def test_class_with_read_is_a_gpu_sensor() -> None:
    """
    Any class with `read` satisfies the GpuSensor port.

    :returns: Nothing. Passes when isinstance accepts it and rejects an
        object without `read`.
    :rtype: None
    """
    assert isinstance(ReadingSensor(), GpuSensor)
    assert not isinstance(object(), GpuSensor)
