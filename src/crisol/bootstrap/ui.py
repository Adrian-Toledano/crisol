"""Wiring of the ui command.

The file is ordered constants, then functions.
"""

import time
import webbrowser
from pathlib import Path

from crisol.application.model_apply import ApplyTools as ApplyTools
from crisol.application.model_catalog import ModelCatalog as ModelCatalog
from crisol.application.model_edit import (
    COMPOSE_FILE_NAME as COMPOSE_FILE_NAME,
)
from crisol.application.model_edit import (
    ConfigWrite as ConfigWrite,
)
from crisol.application.model_edit import (
    EditTools as EditTools,
)
from crisol.application.model_edit import (
    ModelEditError as ModelEditError,
)
from crisol.application.model_pull import HeaderParser as HeaderParser
from crisol.application.runtime_control import RuntimeTools as RuntimeTools
from crisol.application.safe_write import SafeWriter as SafeWriter
from crisol.application.ui import (
    UI_HOST,
    UI_PORT,
    UiController,
    UiReadiness,
)
from crisol.domain.hardware import HardwareProfile as HardwareProfile
from crisol.domain.models import (
    ConfiguredModel as ConfiguredModel,
)
from crisol.domain.models import (
    ModelRole as ModelRole,
)
from crisol.domain.models import (
    SharedSettings as SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration as EditorIntegration,
)
from crisol.domain.ports import (
    ModelStore as ModelStore,
)
from crisol.infrastructure.compose.commands import (
    capture_stdout,
    port_in_use,
    run_command,
)
from crisol.infrastructure.compose.commands import (
    run_captured as run_captured,
)
from crisol.infrastructure.compose.probes import http_status
from crisol.infrastructure.editors.continue_editor import (
    ContinueIntegration as ContinueIntegration,
)
from crisol.infrastructure.editors.copilot_editor import (
    CopilotIntegration as CopilotIntegration,
)
from crisol.infrastructure.fakes import (
    FakeHardware as FakeHardware,
)
from crisol.infrastructure.fakes import (
    FakeLLMProvider as FakeLLMProvider,
)
from crisol.infrastructure.fakes import (
    FakeModelConfigSource as FakeModelConfigSource,
)
from crisol.infrastructure.fakes import (
    FakeRuntime as FakeRuntime,
)
from crisol.infrastructure.fakes import (
    InMemoryRegistry as InMemoryRegistry,
)
from crisol.infrastructure.fakes.model_store import (
    FakeModelStore as FakeModelStore,
)
from crisol.infrastructure.files.safe_write import safe_write as safe_write
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head as parse_gguf_head,
)
from crisol.infrastructure.hardware.nvidia_smi import (
    NvidiaSmiDetector as NvidiaSmiDetector,
)
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader as LlamaSwapConfigReader,
)
from crisol.infrastructure.llamaswap.runtime import (
    LlamaSwapRuntime as LlamaSwapRuntime,
)
from crisol.infrastructure.llamaswap.validate import (
    ConfigInvalid as ConfigInvalid,
)
from crisol.infrastructure.llamaswap.validate import (
    Validation as Validation,
)
from crisol.infrastructure.llamaswap.validate import (
    compose_target as compose_target,
)
from crisol.infrastructure.llamaswap.validate import (
    write_validated as write_validated,
)
from crisol.infrastructure.modelstore.http_store import (
    HttpModelStore as HttpModelStore,
)
from crisol.infrastructure.modelstore.hub_store import (
    HubModelStore as HubModelStore,
)
from crisol.infrastructure.openai_compat.provider import (
    OpenAICompatProvider as OpenAICompatProvider,
)
from crisol.infrastructure.registry.yaml_registry import (
    YamlModelRegistry as YamlModelRegistry,
)
from crisol.infrastructure.registry.yaml_writer import (
    delete_entry as delete_entry,
)
from crisol.infrastructure.registry.yaml_writer import (
    parse_models_text as parse_models_text,
)
from crisol.infrastructure.registry.yaml_writer import (
    splice_entry as splice_entry,
)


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
