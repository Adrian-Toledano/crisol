"""Wiring of the runtime command.

The file is ordered constants, then functions.
"""

from crisol.application.runtime_control import RuntimeTools
from crisol.bootstrap.ports import build_hardware, build_runtime
from crisol.config.settings import Settings


def build_runtime_tools(settings: Settings) -> RuntimeTools:
    """
    Create what `crisol runtime` needs: the runtime and the hardware.

    :param Settings settings: Supplies `runtime`, `base_url`, `hardware`.
    :returns: The pair.
    :rtype: RuntimeTools
    """
    return RuntimeTools(build_runtime(settings), build_hardware(settings))
