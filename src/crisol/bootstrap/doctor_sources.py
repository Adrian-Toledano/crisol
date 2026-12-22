"""Wiring of the optional sources the doctor reads.

The file is ordered constants, then functions.
"""

from functools import partial

from crisol.application.doctor.deep_checks import DeepProbes
from crisol.application.doctor.editor_checks import ServedSource
from crisol.application.doctor.model_checks import EnvSource, FilesSource
from crisol.application.doctor.ui_checks import TagSource
from crisol.application.ui import UrlProbe
from crisol.bootstrap.models import build_model_store
from crisol.config.settings import Settings
from crisol.infrastructure.compose.probes import http_status, read_env_file
from crisol.infrastructure.llamaswap.deep_probes import (
    DEFAULT_TIMEOUT_SECONDS,
    run_deep_probes,
)
from crisol.infrastructure.llamaswap.served_models import read_served_models


def build_ui_probe(settings: Settings) -> UrlProbe | None:
    """
    Create the URL probe the settings ask for.

    :param Settings settings: Supplies `runtime`.
    :returns: The HTTP probe for "llamaswap", else None (not wired).
    :rtype: UrlProbe | None
    """
    if settings.runtime == "llamaswap":
        return http_status
    return None


def build_image_tags(settings: Settings) -> TagSource | None:
    """
    Create the reader of the Compose image tags the settings ask for.

    :param Settings settings: Supplies `runtime` and `llama_swap_config`.
    :returns: A reader of the `.env` next to the llama-swap config for
        "llamaswap", else None (not wired).
    :rtype: TagSource | None
    """
    return build_compose_env(settings)


def build_model_files(settings: Settings) -> FilesSource | None:
    """
    Create the lister of model files the settings ask for.

    :param Settings settings: Supplies `runtime` and the store settings.
    :returns: The store's `files` for "llamaswap", else None (not wired).
    :rtype: FilesSource | None
    """
    if settings.runtime == "llamaswap":
        return build_model_store(settings).files
    return None


def build_compose_env(settings: Settings) -> EnvSource | None:
    """
    Create the reader of the `.env` next to the llama-swap config.

    :param Settings settings: Supplies `runtime` and `llama_swap_config`.
    :returns: A reader of that `.env` for "llamaswap", else None (not
        wired).
    :rtype: EnvSource | None
    """
    if settings.runtime == "llamaswap":
        env_file = settings.llama_swap_config.with_name(".env")
        return lambda: read_env_file(env_file)
    return None


def build_served_models(settings: Settings) -> ServedSource | None:
    """
    Create the reader of the engine's `/v1/models` entries.

    :param Settings settings: Supplies `runtime` and `base_url`.
    :returns: A reader against `base_url` for "llamaswap", else None (not
        wired).
    :rtype: ServedSource | None
    """
    if settings.runtime == "llamaswap":
        base_url = settings.base_url
        return lambda: read_served_models(base_url)
    return None


def build_deep_probes(settings: Settings) -> DeepProbes | None:
    """
    Create the runner of the deep editor probes.

    :param Settings settings: Supplies `runtime` and `base_url`.
    :returns: The runner bound to `base_url` and the probe timeout for
        "llamaswap", else None (not wired).
    :rtype: DeepProbes | None
    """
    if settings.runtime == "llamaswap":
        return partial(
            run_deep_probes,
            settings.base_url,
            timeout_seconds=DEFAULT_TIMEOUT_SECONDS,
        )
    return None
