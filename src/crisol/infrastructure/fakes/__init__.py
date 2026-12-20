"""Fakes: working stand-ins for the real adapters.

They live in `src/` and not in `tests/` so that `--provider fake` works for
demos and onboarding without a GPU (plan section 0).
"""

from crisol.infrastructure.fakes.gpu_sensor import FakeGpuSensor
from crisol.infrastructure.fakes.hardware import FakeHardware
from crisol.infrastructure.fakes.llm_provider import FakeLLMProvider
from crisol.infrastructure.fakes.model_config import FakeModelConfigSource
from crisol.infrastructure.fakes.registry import InMemoryRegistry
from crisol.infrastructure.fakes.runtime import FakeRuntime
from crisol.infrastructure.fakes.ui import (
    RecordingOpener,
    RecordingProbe,
    RecordingRunner,
    fake_pinned_tags,
)

__all__ = [
    "FakeGpuSensor",
    "FakeHardware",
    "FakeLLMProvider",
    "FakeModelConfigSource",
    "FakeRuntime",
    "InMemoryRegistry",
    "RecordingOpener",
    "RecordingProbe",
    "RecordingRunner",
    "fake_pinned_tags",
]
