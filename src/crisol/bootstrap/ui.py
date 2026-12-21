"""Wiring of the ui command.

The file is ordered constants, then functions.
"""

import time
import webbrowser
from pathlib import Path

from crisol.application.ui import (
    UI_HOST,
    UI_PORT,
    UiController,
    UiReadiness,
)
from crisol.infrastructure.compose.commands import (
    capture_stdout,
    port_in_use,
    run_command,
)
from crisol.infrastructure.compose.probes import http_status


def build_ui_controller(compose_file: Path) -> UiController:
    """
    Create the `UiController` with the real docker, browser and probe.

    :param Path compose_file: The Compose file to drive.
    :returns: The controller.
    :rtype: UiController
    """
    return UiController(
        run=run_command,
        open_url=webbrowser.open,
        port_busy=lambda: port_in_use(UI_HOST, UI_PORT),
        compose_file=compose_file,
        file_exists=Path.is_file,
        capture=capture_stdout,
    )


def build_ui_readiness() -> UiReadiness:
    """
    Create the `UiReadiness` with the real HTTP probe and sleep.

    :returns: The readiness helper.
    :rtype: UiReadiness
    """
    return UiReadiness(probe=http_status, sleep=time.sleep)
