"""What a contract test needs to know about one ModelConfigSource.

Each implementation describes itself with a `ModelConfigHarness` and is
listed in `MODEL_CONFIG_FACTORIES` so the contract suite picks it up.

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from crisol.domain.models import ConfiguredModel
from crisol.domain.ports import ModelConfigSource
from crisol.infrastructure.fakes import FakeModelConfigSource
from crisol.infrastructure.llamaswap.config_reader import LlamaSwapConfigReader

FIXTURES = Path(__file__).parent.parent / "fixtures"
EXPECTED_MODELS = (
    ConfiguredModel(
        "explicit",
        timedelta(seconds=900),
        "llama-server --port ${PORT} --model /models/a.gguf",
    ),
    ConfiguredModel(
        "inherits",
        timedelta(seconds=600),
        "llama-server --port ${PORT} --threads 6 --model /models/b.gguf",
    ),
    ConfiguredModel(
        "never",
        None,
        "llama-server --port ${PORT} --model /models/c.gguf",
    ),
)


@dataclass(frozen=True, slots=True)
class ModelConfigHarness:
    """
    One implementation of `ModelConfigSource`, ready for the contract tests.

    :ivar ModelConfigSource source: A readable source that holds
        `EXPECTED_MODELS`.
    :ivar ModelConfigSource missing: A source of the same kind whose
        underlying file or data is missing.
    """

    source: ModelConfigSource
    missing: ModelConfigSource


@dataclass(frozen=True, slots=True)
class ModelConfigFactory:
    """
    A named way to build a `ModelConfigHarness`.

    :ivar str name: Label shown in the test ids.
    :ivar Callable[[], ModelConfigHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs real infrastructure.
    """

    name: str
    build: Callable[[], ModelConfigHarness]
    slow: bool = False


def build_fake_harness() -> ModelConfigHarness:
    """
    Describe FakeModelConfigSource.

    :returns: A harness whose fake holds the expected models.
    :rtype: ModelConfigHarness
    """
    return ModelConfigHarness(
        FakeModelConfigSource(EXPECTED_MODELS),
        FakeModelConfigSource(readable=False),
    )


def build_reader_harness() -> ModelConfigHarness:
    """
    Describe LlamaSwapConfigReader over the fixture file.

    :returns: A harness whose reader parses `llamaswap_config.yaml`.
    :rtype: ModelConfigHarness
    """
    return ModelConfigHarness(
        LlamaSwapConfigReader(FIXTURES / "llamaswap_config.yaml"),
        LlamaSwapConfigReader(FIXTURES / "no_such_file.yaml"),
    )


MODEL_CONFIG_FACTORIES: list[ModelConfigFactory] = [
    ModelConfigFactory("fake", build_fake_harness),
    ModelConfigFactory("llamaswap-reader", build_reader_harness),
]
