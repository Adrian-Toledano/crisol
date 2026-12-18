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
    ChecksumMismatch,
    InvalidRequest,
    ModelFileNotFound,
    ModelNotFound,
    ModelStoreError,
    NoModelForRole,
    ProviderError,
    ProviderUnavailable,
    SourceUnavailable,
)
from crisol.domain.model_files import (
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
)
from crisol.domain.model_ids import ModelId
from crisol.domain.models import ModelRole, ModelSpec, Preset, SharedSettings
from crisol.domain.ports import LLMProvider, ModelRegistry, ModelStore

__all__ = [
    "ChatChunk",
    "ChatRequest",
    "ChatResult",
    "ChecksumMismatch",
    "GenerationOptions",
    "InvalidRequest",
    "LLMProvider",
    "Message",
    "ModelFile",
    "ModelFileNotFound",
    "ModelId",
    "ModelNotFound",
    "ModelRegistry",
    "ModelRole",
    "ModelSource",
    "ModelSpec",
    "ModelStore",
    "ModelStoreError",
    "NoModelForRole",
    "Preset",
    "Progress",
    "ProviderError",
    "ProviderUnavailable",
    "RemoteFile",
    "Role",
    "SharedSettings",
    "SourceUnavailable",
    "Timings",
    "Usage",
]
