"""Ports: the interfaces the domain asks the outside world to implement.

A port is a `typing.Protocol`. Implementations do not inherit from it. Each
port is added in the phase that first uses it (plan section 0, P4).
"""

from collections.abc import Iterator
from typing import Protocol, runtime_checkable

from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult
from crisol.domain.hardware import HardwareProfile
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    RunningModel,
)


@runtime_checkable
class LLMProvider(Protocol):
    """
    Inference only: send a conversation, get the next reply. Since: 0.1.

    Invariants:

    - `chat()` and the concatenated deltas of `stream_chat()` for the same
      request are the same text (asserted with a deterministic fake or seed).
    - Thinking text is carried in `reasoning` (on the result and on chunks)
      and never appears in the reply text.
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
    - `ram_total_mb` is 0 when the RAM size cannot be read.

    Crisol supports a single GPU. `gpus` is a tuple so multi-GPU support
    can be added later (see docs/backlog.md); callers use gpus[0].
    """

    def detect(self) -> HardwareProfile:
        """
        Inspect the machine.

        :returns: The GPUs found (possibly none) and the total RAM (0 if it
            cannot be read).
        :rtype: HardwareProfile
        """
        ...


@runtime_checkable
class ModelRuntime(Protocol):
    """
    Which models the inference engine has and which it keeps loaded.

    The only engine-specific port. Since: 0.2.

    Invariants:

    - `is_reachable()` never raises.
    - Every other method raises `ProviderUnavailable` when the engine cannot
      be reached. Raw library errors never escape.
    - `running()` is a subset of `available()`.
    - `unload(id)` and `unload_all()` are idempotent: unloading a model that
      is not running, or unloading with nothing running, succeeds. After
      `unload_all()`, `running() == []`.
    - `unload(id)` of an id the engine does not know raises `ModelNotFound`,
      as `LLMProvider` does. Idempotence covers known models only, so a typo
      is reported instead of silently ignored.
    """

    def is_reachable(self) -> bool:
        """
        Tell whether the engine answers.

        :returns: True when it answers within a short time (2 seconds), False
            for any failure. It never raises.
        :rtype: bool
        """
        ...

    def available(self) -> list[str]:
        """
        List the models the engine can serve.

        :returns: Their ids.
        :rtype: list[str]
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...

    def running(self) -> list[RunningModel]:
        """
        List the models that are loaded now.

        :returns: The loaded models, empty when none is.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...

    def unload(self, model_id: str) -> None:
        """
        Unload one model, freeing its memory.

        :param str model_id: The id of a model the engine knows.
        :returns: Nothing.
        :rtype: None
        :raises ModelNotFound: If the engine does not know the id.
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...

    def unload_all(self) -> None:
        """
        Unload every model.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...


@runtime_checkable
class ModelConfigSource(Protocol):
    """
    Read which models the engine is configured to serve. Since: 0.2.

    Invariants:

    - Model ids are unique.
    - Each `ConfiguredModel.ttl` is the effective value: the engine's
      global default is already applied. None means it never unloads.
    - Each `ConfiguredModel.cmd` is the launch command with the source's
      macros already expanded, or None when the source does not know it.
      The same configuration always gives the same cmd.
    - Read-only: it never changes the configuration.
    - A source that is missing or invalid raises `ModelConfigError`. Raw
      library or file errors never escape.
    """

    def models(self) -> list[ConfiguredModel]:
        """
        Read the configured models.

        :returns: The models, in the order the source declares them.
        :rtype: list[ConfiguredModel]
        :raises ModelConfigError: If the source is missing or invalid.
        """
        ...
