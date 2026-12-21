"""Model file wiring: store, catalog, editors and the edit tools.

The file is ordered constants, then functions.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from crisol.application.editor_entries import EditorSource
from crisol.application.model_apply import ApplyTools
from crisol.application.model_catalog import ModelCatalog
from crisol.application.model_edit import (
    COMPOSE_FILE_NAME,
    ConfigWrite,
    EditTools,
    ModelEditError,
)
from crisol.application.model_pull import HeaderParser
from crisol.application.model_remove import RemoveTools
from crisol.application.safe_write import SafeWriter
from crisol.bootstrap.ports import build_fake_registry, build_runtime
from crisol.config.settings import Settings
from crisol.domain.hardware import HardwareProfile as HardwareProfile
from crisol.domain.models import (
    ConfiguredModel as ConfiguredModel,
)
from crisol.domain.models import (
    ModelRole as ModelRole,
)
from crisol.domain.models import (
    SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration,
    ModelStore,
)
from crisol.infrastructure.compose.commands import (
    run_captured,
)
from crisol.infrastructure.editors.continue_editor import ContinueIntegration
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration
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
from crisol.infrastructure.fakes.model_store import FakeModelStore
from crisol.infrastructure.files.atomic_write import write_if_changed
from crisol.infrastructure.files.safe_write import safe_write
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head,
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
    ConfigInvalid,
    Validation,
    compose_target,
    write_validated,
)
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from crisol.infrastructure.openai_compat.provider import (
    OpenAICompatProvider as OpenAICompatProvider,
)
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry
from crisol.infrastructure.registry.yaml_writer import (
    delete_entry,
    parse_models_text,
    splice_entry,
)

LLAMA_SWAP_SERVICE = "llama-swap"


def build_model_store(settings: Settings) -> ModelStore:
    """
    Create the `ModelStore` the settings ask for. There is no fallback.

    Building the hub store does not import `huggingface_hub`; if the library
    is missing, the first use raises an error with the install command.

    :param Settings settings: Supplies `model_download`, `models_dir` and
        `hf_token`.
    :returns: `HttpModelStore` for "http", `HubModelStore` for "hub", else
        the in-memory fake.
    :rtype: ModelStore
    """
    token = settings.hf_token
    secret = token.get_secret_value() if token else None
    if settings.model_download == "http":
        return HttpModelStore(settings.models_dir, token=secret)
    if settings.model_download == "hub":
        return HubModelStore(settings.models_dir, token=secret)
    return FakeModelStore()


def build_header_parser() -> HeaderParser:
    """
    Give the function that reads a GGUF header from a file's first bytes.

    It is a plain function, not an adapter, but it lives in the
    infrastructure layer, so entrypoints get it from here.

    :returns: `parse_gguf_head`.
    :rtype: HeaderParser
    """
    return parse_gguf_head


def build_model_catalog(settings: Settings) -> ModelCatalog:
    """
    Read the models and the shared settings the `model` commands show.

    :param Settings settings: Supplies `registry` and `models_file`.
    :returns: The models of `models_file` and its `shared` block for
        "yaml"; for the fake registry, its one model and empty shared
        settings.
    :rtype: ModelCatalog
    :raises ConfigError: If `registry` is "yaml" and the file is missing or
        invalid.
    """
    if settings.registry == "yaml":
        registry = YamlModelRegistry(settings.models_file)
        return ModelCatalog(registry.list(), registry.shared)
    return ModelCatalog(build_fake_registry(settings).list(), SharedSettings())


def build_safe_writer() -> SafeWriter:
    """
    Give the routine that edits a user's file safely.

    :returns: The safe write: backup, checked temp file, race guard and an
        atomic swap (see `infrastructure.files.safe_write`).
    :rtype: SafeWriter
    """
    return safe_write


def build_editors() -> Mapping[str, EditorIntegration]:
    """
    Give the editor integrations by name.

    :returns: The Continue and Copilot adapters, keyed by their `name`.
    :rtype: Mapping[str, EditorIntegration]
    """
    adapters: tuple[EditorIntegration, ...] = (
        ContinueIntegration(),
        CopilotIntegration(),
    )
    return {adapter.name: adapter for adapter in adapters}


def build_editor_source(settings: Settings) -> EditorSource:
    """
    Read the models and shared settings the editor configs are made from.

    :param Settings settings: Supplies `registry` and `models_file`.
    :returns: The registry and the shared settings of `models_file` for
        "yaml"; for the fake registry, its one model and empty shared
        settings.
    :rtype: EditorSource
    :raises ConfigError: If `registry` is "yaml" and the file is missing or
        invalid.
    """
    if settings.registry == "yaml":
        registry = YamlModelRegistry(settings.models_file)
        return EditorSource(registry, registry.shared)
    return EditorSource(build_fake_registry(settings), SharedSettings())


def build_edit_tools(settings: Settings) -> EditTools:
    """
    Wire the file work behind `model add` and `model set`.

    The tools read and write `models_file` (whatever `registry` is) and
    write `llama_swap_config`, validated inside the running container
    when there is one.

    :param Settings settings: Supplies `models_file` and
        `llama_swap_config`.
    :returns: The tools.
    :rtype: EditTools
    """
    path = settings.models_file

    def read_models() -> str:
        # newline="" keeps CRLF, which `join_lines` needs to see.
        with path.open(encoding="utf-8", newline="") as handle:
            return handle.read()

    def write_models(text: str) -> None:
        write_if_changed(path, text)

    return EditTools(
        read_text=read_models,
        parse=lambda text: parse_models_text(path, text),
        splice=splice_entry,
        write_config=build_config_writer(settings.llama_swap_config),
        write_models=write_models,
    )


def build_remove_tools(settings: Settings) -> RemoveTools:
    """
    Wire the work behind `model remove`.

    :param Settings settings: Supplies the edit tools, the runtime and
        the model store.
    :returns: The tools: the edit tools, the entry deleter, the loaded
        ids of the runtime, and the files of the store.
    :rtype: RemoveTools
    """
    store = build_model_store(settings)

    def file_names() -> tuple[str, ...]:
        return tuple(file.name for file in store.files())

    return RemoveTools(
        edit=build_edit_tools(settings),
        delete_entry=delete_entry,
        running_ids=build_running_ids(settings),
        file_names=file_names,
        remove_file=store.remove,
    )


def build_apply_tools(settings: Settings) -> ApplyTools:
    """
    Wire the work behind `model apply` and the check in `model list`.

    :param Settings settings: Supplies the edit tools, the runtime and
        `llama_swap_config`.
    :returns: The tools: the edit tools, a reader of the config file and
        the loaded ids of the runtime.
    :rtype: ApplyTools
    """
    path = settings.llama_swap_config

    def read_config() -> str | None:
        try:
            # newline="" keeps CRLF so the comparison is byte-exact.
            with path.open(encoding="utf-8", newline="") as handle:
                return handle.read()
        except FileNotFoundError:
            return None

    return ApplyTools(
        edit=build_edit_tools(settings),
        read_config=read_config,
        running_ids=build_running_ids(settings),
    )


def build_running_ids(settings: Settings) -> Callable[[], list[str]]:
    """
    Create the function that lists the ids loaded in the runtime.

    :param Settings settings: Supplies the runtime.
    :returns: A function that raises `ProviderError` when the runtime
        cannot be asked.
    :rtype: Callable[[], list[str]]
    """
    runtime = build_runtime(settings)

    def running_ids() -> list[str]:
        return [model.id for model in runtime.running()]

    return running_ids


def build_config_writer(live: Path) -> Callable[[str], ConfigWrite]:
    """
    Create the function that validates and writes the llama-swap config.

    :param Path live: The config file in use. The Compose file is the one
        next to it, so the check does not depend on the working directory.
    :returns: A function from the candidate text to what happened. It
        raises `ModelEditError` when llama-swap rejects the text; the file
        is then unchanged. It writes anyway when no container can check
        it (`allow_unvalidated`).
    :rtype: Callable[[str], ConfigWrite]
    """
    compose_file = live.with_name(COMPOSE_FILE_NAME)
    target = compose_target(compose_file, LLAMA_SWAP_SERVICE)

    def write(text: str) -> ConfigWrite:
        try:
            outcome = write_validated(live, text, target, run_captured)
        except ConfigInvalid as error:
            raise ModelEditError(
                f"llama-swap rejected the generated config: {error}. "
                "Nothing was changed"
            ) from error
        validated = outcome.validation is Validation.VALID
        return ConfigWrite(outcome.written, validated)

    return write
