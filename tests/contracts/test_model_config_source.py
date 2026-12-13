"""Contract tests for the ModelConfigSource port (plan section 3, Since 0.2).

Each test states one invariant from the port docstring and runs against every
implementation in `MODEL_CONFIG_FACTORIES`. The last test checks the repo's
own llama-swap file, which the doctor reads.

The file is ordered constants, then tests.
"""

from pathlib import Path

import pytest

from crisol.domain.errors import ModelConfigError
from crisol.domain.models import ConfiguredModel
from crisol.infrastructure.llamaswap.config_reader import LlamaSwapConfigReader
from tests.contracts.model_config_harness import (
    EXPECTED_MODELS,
    ModelConfigHarness,
)

pytestmark = pytest.mark.contract

DEPLOY_CONFIG = (
    Path(__file__).resolve().parents[2]
    / "deploy"
    / "runtime"
    / "llama-swap.yaml"
)


def test_models_returns_configured_models_with_effective_ttl(
    model_config_harness: ModelConfigHarness,
) -> None:
    """
    models() lists the models, with the global default already applied.

    :param ModelConfigHarness model_config_harness: The implementation
        under test.
    :returns: Nothing. Passes when the list equals the expected models.
    :rtype: None
    """
    models = model_config_harness.source.models()
    assert all(isinstance(model, ConfiguredModel) for model in models)
    assert tuple(models) == EXPECTED_MODELS


def test_model_ids_are_unique(
    model_config_harness: ModelConfigHarness,
) -> None:
    """
    No two configured models share an id.

    :param ModelConfigHarness model_config_harness: The implementation
        under test.
    :returns: Nothing. Passes when the ids contain no duplicate.
    :rtype: None
    """
    ids = [model.id for model in model_config_harness.source.models()]
    assert len(ids) == len(set(ids))


def test_reading_is_repeatable(
    model_config_harness: ModelConfigHarness,
) -> None:
    """
    Reading is read-only, so two calls give the same models.

    :param ModelConfigHarness model_config_harness: The implementation
        under test.
    :returns: Nothing. Passes when both calls are equal.
    :rtype: None
    """
    source = model_config_harness.source
    assert source.models() == source.models()


def test_a_missing_source_raises_model_config_error(
    model_config_harness: ModelConfigHarness,
) -> None:
    """
    A missing source raises the domain error, not a file error.

    :param ModelConfigHarness model_config_harness: The implementation
        under test.
    :returns: Nothing. Passes when models() raises ModelConfigError.
    :rtype: None
    """
    with pytest.raises(ModelConfigError):
        model_config_harness.missing.models()


def test_the_repo_llama_swap_file_reads_with_finite_ttls() -> None:
    """
    The deploy file the doctor reads is valid and no model never unloads.

    :returns: Nothing. Passes when it has models and each ttl is finite.
    :rtype: None
    """
    models = LlamaSwapConfigReader(DEPLOY_CONFIG).models()
    assert models
    assert all(model.ttl is not None for model in models)
