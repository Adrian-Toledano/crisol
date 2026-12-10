"""Ports: the interfaces the domain asks the outside world to implement.

A port is a `typing.Protocol`. Implementations do not inherit from it. Each
port is added in the phase that first uses it (plan section 0, P4).
"""

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import ModelRole, ModelSpec


@runtime_checkable
class LLMProvider(Protocol):
    """
    Inference only: send a conversation, get the next reply. Since: 0.1.

    Invariants:

    - `chat()` and the concatenated deltas of `stream_chat()` for the same
      request are the same text (asserted with a deterministic fake or seed).
    - `stream_chat()` yields at least one chunk, and exactly the last chunk
      has `done=True`.
    - An unknown model raises `ModelNotFound`. An unreachable server raises
      `ProviderUnavailable`. Raw library errors never escape.
    - Engine-agnostic: it speaks the OpenAI chat-completions contract only.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Generate the whole reply and return it.

        :param ChatRequest request: The conversation and options.
        :returns: The complete reply.
        :rtype: ChatResult
        :raises ModelNotFound: If the model is unknown to the server.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises InvalidRequest: If the server rejects the request.
        :raises ProviderError: For any other provider failure.
        """
        ...

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Generate the reply piece by piece.

        :param ChatRequest request: The conversation and options.
        :returns: Chunks in order. The last one has `done=True` and may carry
            usage and timings.
        :rtype: Iterator[ChatChunk]
        :raises ModelNotFound: If the model is unknown to the server.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises InvalidRequest: If the server rejects the request.
        :raises ProviderError: For any other provider failure.
        """
        ...


@runtime_checkable
class ModelRegistry(Protocol):
    """
    Project-level model metadata: aliases, roles, policy. Since: 0.1.

    Read-only until Phase 4.

    Invariants:

    - Aliases are unique.
    - `get()` of an unknown alias raises `ModelNotFound`.
    - `default_for(role)` returns a listed spec whose roles contain `role`,
      the first one in `list()` order. If no spec has the role, it raises
      `NoModelForRole`.
    """

    def get(self, alias: str) -> ModelSpec:
        """
        Find a model by its alias.

        :param str alias: The alias to look up.
        :returns: The spec with that alias.
        :rtype: ModelSpec
        :raises ModelNotFound: If no spec has that alias.
        """
        ...

    def list(self) -> tuple[ModelSpec, ...]:
        """
        List every registered model.

        :returns: The specs, in registration order.
        :rtype: tuple[ModelSpec, ...]
        """
        ...

    def default_for(self, role: ModelRole) -> ModelSpec:
        """
        Find the default model for a job.

        :param ModelRole role: The job.
        :returns: The first listed spec whose roles contain `role`.
        :rtype: ModelSpec
        :raises NoModelForRole: If no spec has that role.
        """
        ...


@runtime_checkable
class HardwareDetector(Protocol):
    """
    Read what GPUs and RAM the machine has. Since: 0.2.

    Invariants:

    - It never raises because a tool or driver is missing or fails: it
      returns `gpus=()` instead.
    - Detection is read-only and takes under 2 seconds.
    - GPU indexes are unique and `0 <= vram_used_mb <= vram_total_mb`.
    """

    def detect(self) -> HardwareProfile:
        """
        Inspect the machine.

        :returns: The GPUs found (possibly none) and the total RAM.
        :rtype: HardwareProfile
        """
        ...
