"""Tests for the shape of the domain ports.

A port is a `Protocol`. Its behavior is checked by a contract test written
against every implementation (tests/contracts). The tests here only check what
a Protocol can promise by itself: its method names and its documentation.

The file is ordered classes, then functions, then tests.
"""

from collections.abc import Iterator

import pytest

import crisol.domain
from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult
from crisol.domain.ports import LLMProvider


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


@pytest.mark.parametrize("required_text", ["Invariants", "Since:"])
def test_llm_provider_documents_its_invariants_and_version(
    required_text: str,
) -> None:
    """
    The port docstring lists its invariants and a Since version (CLAUDE.md).

    :param str required_text: A phrase the docstring must contain, supplied by
        the parametrize table.
    :returns: Nothing. Passes when the phrase is in the docstring.
    :rtype: None
    """
    assert LLMProvider.__doc__ is not None
    assert required_text in LLMProvider.__doc__


def test_llm_provider_is_exported_from_the_domain_package() -> None:
    """
    The domain package re-exports the port as its public API.

    :returns: Nothing. Passes when the name is in `__all__` and importable.
    :rtype: None
    """
    assert "LLMProvider" in crisol.domain.__all__
    assert crisol.domain.LLMProvider is LLMProvider
