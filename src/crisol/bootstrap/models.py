"""Model file wiring: store, catalog, editors and the edit tools.

The file is ordered constants, then functions.
"""

import os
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
from crisol.config.hub_url import is_hugging_face_url
from crisol.config.settings import Settings
from crisol.domain.model_files import MODELSCOPE
from crisol.domain.models import (
    SharedSettings,
)
from crisol.domain.ports import (
    EditorIntegration,
    ModelStore,
)
from crisol.domain.routing import RoutePolicy
from crisol.infrastructure.compose.commands import (
    run_captured,
)
from crisol.infrastructure.editors.continue_editor import ContinueIntegration
from crisol.infrastructure.editors.copilot_editor import CopilotIntegration
from crisol.infrastructure.fakes.model_store import FakeModelStore
from crisol.infrastructure.files.atomic_write import write_if_changed
from crisol.infrastructure.files.safe_write import safe_write
from crisol.infrastructure.gguf.reader import (
    parse_gguf_head,
)
from crisol.infrastructure.llamaswap.validate import (
    ConfigInvalid,
    Validation,
    compose_target,
    write_validated,
)
from crisol.infrastructure.modelstore.http_store import (
    DEFAULT_BASE_URL,
    HttpModelStore,
)
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)
from crisol.infrastructure.registry.routing_reader import read_route_policy
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry
from crisol.infrastructure.registry.yaml_writer import (
    delete_entry,
    parse_models_text,
    splice_entry,
)

LLAMA_SWAP_SERVICE = "llama-swap"


def build_model_store(
    settings: Settings, provider: str | None = None
) -> ModelStore:
    """
    Create the `ModelStore` the settings ask for. There is no fallback.

    Building the hub store does not import `huggingface_hub`; if the library
    is missing, the first use raises an error with the install command.

    :param Settings settings: Supplies `model_download`, `model_provider`,
        `hf_base_url`, `models_dir` and `hf_token`. The token goes to the
        "http" store only when `hf_base_url` is huggingface.co or a
        subdomain, and to the "hub" store only when the `HF_ENDPOINT`
        environment variable is unset or points there; a custom hub never
        receives it.
    :param str | None provider: "huggingface" or "modelscope" to override
        `settings.model_provider`, or None to use it.
    :returns: The in-memory fake for "fake". Else `ModelScopeModelStore`
        for the ModelScope provider; for Hugging Face, `HttpModelStore`
        for "http" (at `hf_base_url` when set) and `HubModelStore` for
        "hub".
    :rtype: ModelStore
    """
    if settings.model_download == "fake":
        return FakeModelStore()
    if (provider or settings.model_provider) == MODELSCOPE:
        return ModelScopeModelStore(settings.models_dir)
    token = settings.hf_token
    secret = token.get_secret_value() if token else None
    if settings.model_download == "hub":
        return HubModelStore(
            settings.models_dir, token=_hub_library_token(secret)
        )
    base_url = settings.hf_base_url or DEFAULT_BASE_URL
    if not is_hugging_face_url(base_url):
        secret = None
    return HttpModelStore(settings.models_dir, base_url, token=secret)


def _hub_library_token(secret: str | None) -> str | None:
    """
    Keep the token only if the library will send it to Hugging Face.

    The `huggingface_hub` library reads `HF_ENDPOINT` from the
    environment, which `hf_base_url` does not guard.

    :param str | None secret: The token, or None.
    :returns: The token, or None when `HF_ENDPOINT` is set to a host that
        is not https on huggingface.co or one of its subdomains. The
        store checks the library's own cached endpoint again.
    :rtype: str | None
    """
    endpoint = os.environ.get("HF_ENDPOINT")
    if endpoint and not is_hugging_face_url(endpoint):
        return None
    return secret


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


def build_route_policy(settings: Settings) -> RoutePolicy | None:
    """
    Read the routing policy the `model route` dry run applies.

    :param Settings settings: Supplies `registry` and `models_file`.
    :returns: The `routing:` block of `models_file` for "yaml"; None when
        the file has no block, and for the fake registry, which has no file.
    :rtype: RoutePolicy | None
    :raises ConfigError: If `registry` is "yaml" and the file or the block
        is invalid.
    """
    if settings.registry != "yaml":
        return None
    return read_route_policy(settings.models_file)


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
        backend=settings.backend,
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
