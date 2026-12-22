"""The container: every port the entrypoints use, wired.

The file is ordered classes, then functions.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from crisol.application.doctor.deep_checks import DeepProbes
from crisol.application.doctor.editor_checks import ServedSource
from crisol.application.doctor.model_checks import EnvSource, FilesSource
from crisol.application.doctor.ui_checks import TagSource
from crisol.application.editor_entries import EditorSource
from crisol.application.ui import UrlProbe
from crisol.bootstrap.doctor_sources import (
    build_compose_env,
    build_deep_probes,
    build_image_tags,
    build_model_files,
    build_served_models,
    build_ui_probe,
)
from crisol.bootstrap.models import build_editor_source
from crisol.bootstrap.ports import (
    build_hardware,
    build_model_config_source,
    build_provider,
    build_registry,
    build_runtime,
)
from crisol.config.settings import Settings
from crisol.domain.ports import (
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
)
from crisol.infrastructure.files.atomic_write import write_if_changed


@dataclass(frozen=True, slots=True)
class Container:
    """
    The wired objects the entrypoints use. Later phases add fields.

    :ivar LLMProvider provider: The engine that answers chat requests.
    :ivar ModelRegistry registry: The catalog of models and their roles.
    :ivar ModelRuntime runtime: Which models the engine has and keeps loaded.
    :ivar HardwareDetector hardware: Reports the GPUs and RAM of the machine.
    :ivar ModelConfigSource model_config: Reads which models the engine is
        configured to serve, and their ttl.
    :ivar UrlProbe | None ui_probe: Asks a URL for its HTTP status (the
        doctor's Open WebUI check). None (the default) means not wired: the
        check is skipped, never a healthy PASS.
    :ivar TagSource | None image_tags: Reads the Compose `.env` values
        (the doctor's image-pinned check). None (the default) means not wired.
    :ivar FilesSource | None model_files: Lists the model files on disk (the
        doctor's model-files check). None (the default) means not wired.
    :ivar EnvSource | None compose_env: Reads the `.env` next to the
        llama-swap config (the doctor's models-folder check). None (the
        default) means not wired.
    :ivar ServedSource | None served_models: Reads the engine's
        `/v1/models` entries (the doctor's editor checks). None (the
        default) means not wired.
    :ivar DeepProbes | None deep_probes: Runs the deep editor probes
        (`doctor --deep`). None (the default) means not wired.
    :ivar EditorSource | None editor_source: The registry and shared
        settings the editor checks compare the entries with. None (the
        default) means the registry with empty shared settings.
    :ivar Callable[[Path, str], object] write_file: Replaces a file with
        the text, atomically (the bench CSV migration uses it).
    """

    provider: LLMProvider
    registry: ModelRegistry
    runtime: ModelRuntime
    hardware: HardwareDetector
    model_config: ModelConfigSource
    ui_probe: UrlProbe | None = None
    image_tags: TagSource | None = None
    model_files: FilesSource | None = None
    compose_env: EnvSource | None = None
    served_models: ServedSource | None = None
    editor_source: EditorSource | None = None
    deep_probes: DeepProbes | None = None
    write_file: Callable[[Path, str], object] = write_if_changed


def build_container(settings: Settings) -> Container:
    """
    Create the adapters the settings ask for and wire them together.

    :param Settings settings: The validated user settings.
    :returns: The container with every port wired.
    :rtype: Container
    """
    return Container(
        provider=build_provider(settings),
        registry=build_registry(settings),
        runtime=build_runtime(settings),
        hardware=build_hardware(settings),
        model_config=build_model_config_source(settings),
        ui_probe=build_ui_probe(settings),
        image_tags=build_image_tags(settings),
        model_files=build_model_files(settings),
        compose_env=build_compose_env(settings),
        served_models=build_served_models(settings),
        editor_source=build_editor_source(settings),
        deep_probes=build_deep_probes(settings),
    )
