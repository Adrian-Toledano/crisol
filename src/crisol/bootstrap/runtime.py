"""Wiring of the runtime command.

The file is ordered constants, then functions.
"""

from pathlib import Path

from crisol.application.model_edit import COMPOSE_FILE_NAME
from crisol.application.runtime_control import RuntimeTools
from crisol.application.runtime_recover import RecoverTools
from crisol.bootstrap.ports import build_hardware, build_runtime
from crisol.config.settings import Settings
from crisol.infrastructure.compose.commands import run_command


def build_runtime_tools(settings: Settings) -> RuntimeTools:
    """
    Create what `crisol runtime` needs: the runtime and the hardware.

    :param Settings settings: Supplies `runtime`, `base_url`, `hardware`,
        `backend`.
    :returns: The pair.
    :rtype: RuntimeTools
    """
    return RuntimeTools(
        build_runtime(settings),
        build_hardware(settings),
        settings.backend,
    )


def build_recover_tools(settings: Settings) -> RecoverTools:
    """
    Create what `crisol runtime recover` needs.

    The Compose file sits next to the llama-swap config, as the
    orphaned-GPU hint assumes.

    :param Settings settings: Supplies `runtime`, `base_url` and
        `llama_swap_config`.
    :returns: The runtime, the real docker runner and the Compose file.
    :rtype: RecoverTools
    """
    compose_file = settings.llama_swap_config.with_name(COMPOSE_FILE_NAME)
    return RecoverTools(
        build_runtime(settings), run_command, compose_file, Path.is_file
    )
