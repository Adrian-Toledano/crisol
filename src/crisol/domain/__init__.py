"""Domain layer: entities and ports. Standard library only (ADR-0002).

This package re-exports the public API. Everything in `__all__` is a stability
surface: changing it is a breaking change.
"""

from crisol.domain.chat import (
    ChatChunk,
    ChatRequest,
    ChatResult,
    GenerationOptions,
    Message,
    Role,
    Timings,
    Usage,
)
from crisol.domain.errors import (
    InvalidRequest,
    ModelNotFound,
    NoModelForRole,
    ProviderError,
    ProviderUnavailable,
)
from crisol.domain.models import ModelRole, ModelSpec
from crisol.domain.ports import LLMProvider, ModelRegistry

__all__ = [
    "ChatChunk",
    "ChatRequest",
    "ChatResult",
    "GenerationOptions",
    "InvalidRequest",
    "LLMProvider",
    "Message",
    "ModelNotFound",
    "ModelRegistry",
    "ModelRole",
    "ModelSpec",
    "NoModelForRole",
    "ProviderError",
    "ProviderUnavailable",
    "Role",
    "Timings",
    "Usage",
]
