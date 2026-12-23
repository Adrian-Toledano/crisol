"""Tests for the composition root, the only place that builds adapters.

The settings choose between fake and real adapters; nothing here touches
the network (the real adapters connect lazily).

The file is ordered functions, then tests.
"""

import dataclasses
import functools
import os
import re
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from crisol import bootstrap
from crisol.application.model_edit import ConfigWrite
from crisol.bootstrap import (
    Container,
    build_container,
    build_editor_source,
    build_model_catalog,
    build_model_store,
    build_safe_writer,
    build_ui_controller,
)
from crisol.config.settings import Settings
from crisol.domain.chat import ChatRequest, ChatResult, Message, Role
from crisol.domain.errors import (
    ConfigError,
    ModelConfigError,
    ModelStoreError,
    SourceUnavailable,
)
from crisol.domain.hardware import HardwareProfile
from crisol.domain.model_files import ModelSource
from crisol.domain.models import ModelRole, RunningModel, SharedSettings
from crisol.domain.ports import (
    HardwareDetector,
    LLMProvider,
    ModelConfigSource,
    ModelRegistry,
    ModelRuntime,
)
from crisol.infrastructure.compose.commands import run_command
from crisol.infrastructure.compose.probes import http_status
from crisol.infrastructure.fakes import (
    FakeHardware,
    FakeModelConfigSource,
    FakeRuntime,
)
from crisol.infrastructure.fakes.model_store import FakeModelStore
from crisol.infrastructure.files.atomic_write import write_if_changed
from crisol.infrastructure.hardware.nvidia_smi import NvidiaSmiDetector
from crisol.infrastructure.llamaswap.config_reader import (
    LlamaSwapConfigReader,
)
from crisol.infrastructure.llamaswap.deep_probes import (
    DEFAULT_TIMEOUT_SECONDS,
)
from crisol.infrastructure.llamaswap.runtime import LlamaSwapRuntime
from crisol.infrastructure.llamaswap.validate import (
    ContainerTarget,
    ExecRunner,
    Validation,
    WriteOutcome,
)
from crisol.infrastructure.modelstore.http_store import HttpModelStore
from crisol.infrastructure.modelstore.hub_store import HubModelStore
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)
from crisol.infrastructure.openai_compat.provider import OpenAICompatProvider
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry
from tests.unit.bootstrap_support import patch_bootstrap


def build_default_container() -> Container:
    """
    Build the container from the default settings (all fakes).

    :returns: The container `build_container` makes for `Settings()`.
    :rtype: Container
    """
    return build_container(Settings())


def test_default_settings_build_a_container_of_ports() -> None:
    """
    The container holds objects that satisfy the domain ports.

    :returns: Nothing. Passes when provider and registry match their ports.
    :rtype: None
    """
    container = build_default_container()
    assert isinstance(container.provider, LLMProvider)
    assert isinstance(container.registry, ModelRegistry)


def test_registry_contains_the_configured_default_model() -> None:
    """
    The alias named in `default_model` resolves in the registry it builds.

    :returns: Nothing. Passes when `get` returns a spec with that alias.
    :rtype: None
    """
    settings = Settings(default_model="my-alias")
    container = build_container(settings)
    assert container.registry.get("my-alias").alias == "my-alias"


@pytest.mark.parametrize("role", list(ModelRole))
def test_every_role_has_a_default_model(role: ModelRole) -> None:
    """
    With the fakes, each role resolves, so later phases can ask for any.

    :param ModelRole role: One role, supplied by the parametrize table.
    :returns: Nothing. Passes when `default_for` returns a spec.
    :rtype: None
    """
    container = build_default_container()
    assert role in container.registry.default_for(role).roles


def test_provider_answers_for_the_registry_default_model() -> None:
    """
    The provider knows the model id the registry hands out.

    The registry and the provider are built separately, so this guards
    against them disagreeing about the id.

    :returns: Nothing. Passes when chat() returns a ChatResult, not an error.
    :rtype: None
    """
    container = build_default_container()
    spec = container.registry.get(Settings().default_model)
    request = ChatRequest(
        model=spec.runtime_id, messages=(Message(Role.USER, "hi"),)
    )
    assert isinstance(container.provider.chat(request), ChatResult)


def test_openai_compat_setting_builds_the_http_provider() -> None:
    """
    `provider: openai_compat` wires the provider that talks HTTP.

    Building it opens no connection, so no server is needed.

    :returns: Nothing. Passes when the container holds an
        `OpenAICompatProvider`.
    :rtype: None
    """
    container = build_container(Settings(provider="openai_compat"))
    assert isinstance(container.provider, OpenAICompatProvider)


def test_real_server_registry_uses_the_alias_as_the_server_model_name() -> (
    None
):
    """
    llama-swap names its models by the same string as their alias.

    With a real server the registry must not hand out the fake model id,
    which the server does not know.

    :returns: Nothing. Passes when the default model's runtime id equals the
        configured alias.
    :rtype: None
    """
    settings = Settings(provider="openai_compat", default_model="my-alias")
    spec = build_container(settings).registry.get("my-alias")
    assert spec.runtime_id == "my-alias"


def test_default_container_has_a_fake_runtime() -> None:
    """
    With the default settings the runtime is the fake, and it is a port.

    :returns: Nothing. Passes when the runtime is a FakeRuntime ModelRuntime.
    :rtype: None
    """
    runtime = build_default_container().runtime
    assert isinstance(runtime, ModelRuntime)
    assert isinstance(runtime, FakeRuntime)


def test_llamaswap_runtime_setting_builds_the_llamaswap_adapter() -> None:
    """
    `runtime: llamaswap` wires LlamaSwapRuntime, without any network call.

    :returns: Nothing. Passes when the runtime is a LlamaSwapRuntime.
    :rtype: None
    """
    container = build_container(Settings(runtime="llamaswap"))
    assert isinstance(container.runtime, LlamaSwapRuntime)


def test_fake_runtime_setting_serves_the_fake_model() -> None:
    """
    `runtime: fake` wires a FakeRuntime that offers the fake model id.

    :returns: Nothing. Passes when available() is ["fake-model"].
    :rtype: None
    """
    runtime = build_container(Settings(runtime="fake")).runtime
    assert runtime.available() == ["fake-model"]


def test_llamaswap_runtime_uses_the_configured_base_url() -> None:
    """
    The llama-swap runtime is built from `settings.base_url`.

    :returns: Nothing. Passes when its URL root is the configured host.
    :rtype: None
    """
    settings = Settings(runtime="llamaswap", base_url="http://h:9/v1")
    runtime = build_container(settings).runtime
    assert isinstance(runtime, LlamaSwapRuntime)
    assert runtime._root == "http://h:9"


def test_container_cannot_be_modified_after_creation() -> None:
    """
    The container is frozen, so wiring cannot change after startup.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    container = build_default_container()
    with pytest.raises(dataclasses.FrozenInstanceError):
        container.provider = container.provider  # type: ignore[misc]


def test_default_container_has_a_fake_detector_without_gpus() -> None:
    """
    With the default settings no GPU tool is called.

    :returns: Nothing. Passes when it is a FakeHardware that reports no GPU
        and no RAM.
    :rtype: None
    """
    hardware = build_default_container().hardware
    assert isinstance(hardware, HardwareDetector)
    assert isinstance(hardware, FakeHardware)
    assert hardware.detect() == HardwareProfile((), 0)


def test_nvidia_smi_setting_builds_the_nvidia_smi_detector() -> None:
    """
    `hardware: nvidia-smi` wires NvidiaSmiDetector (nothing runs yet).

    :returns: Nothing. Passes when the detector is a NvidiaSmiDetector.
    :rtype: None
    """
    container = build_container(Settings(hardware="nvidia-smi"))
    assert isinstance(container.hardware, NvidiaSmiDetector)


def test_default_container_has_a_fake_model_config_with_a_finite_ttl() -> None:
    """
    With the fake runtime the config source is a fake that names its model.

    :returns: Nothing. Passes when the fake lists the fake model, finite.
    :rtype: None
    """
    source = build_default_container().model_config
    assert isinstance(source, ModelConfigSource)
    assert isinstance(source, FakeModelConfigSource)
    models = source.models()
    assert [model.id for model in models] == ["fake-model"]
    assert models[0].ttl is not None


def test_llamaswap_runtime_builds_the_reader_with_the_configured_path(
    tmp_path: Path,
) -> None:
    """
    `runtime: llamaswap` reads the file named by `llama_swap_config`.

    The file does not exist: building must not fail, reading would.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the reader is a LlamaSwapConfigReader and
        reading it fails naming that path.
    :rtype: None
    """
    path = tmp_path / "ls.yaml"
    settings = Settings(runtime="llamaswap", llama_swap_config=path)
    source = build_container(settings).model_config
    assert isinstance(source, LlamaSwapConfigReader)
    with pytest.raises(ModelConfigError, match=re.escape(str(path))):
        source.models()


def test_yaml_registry_setting_reads_the_models_file(tmp_path: Path) -> None:
    """
    `registry: yaml` builds the registry from `models_file`.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when the container's registry is a
        `YamlModelRegistry` that holds the file's alias.
    :rtype: None
    """
    models = tmp_path / "models.yaml"
    models.write_text("models:\n  - {alias: z, id: id-z, roles: [chat]}\n")
    container = build_container(Settings(registry="yaml", models_file=models))
    assert isinstance(container.registry, YamlModelRegistry)
    assert container.registry.get("z").runtime_id == "id-z"


def test_yaml_registry_with_a_missing_file_raises_config_error(
    tmp_path: Path,
) -> None:
    """
    A models file that does not exist stops the build with the file named.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. Passes when ConfigError names the file.
    :rtype: None
    """
    settings = Settings(registry="yaml", models_file=tmp_path / "gone.yaml")
    with pytest.raises(ConfigError, match=r"gone.yaml"):
        build_container(settings)


def test_the_default_registry_is_not_read_from_a_file() -> None:
    """
    With the default `registry: fake`, no file is read, so a missing
    `models_file` does no harm.

    :returns: Nothing. Passes when the build succeeds.
    :rtype: None
    """
    settings = Settings(models_file=Path("/nonexistent/models.yaml"))
    assert not isinstance(
        build_container(settings).registry, YamlModelRegistry
    )


def test_ui_controller_uses_the_real_docker_and_browser() -> None:
    """
    The controller runs commands with `run_command` and opens `webbrowser`.

    :returns: Nothing. Passes when the functions and file are the ones
        given or the real ones.
    :rtype: None
    """
    compose = Path("some/compose.yaml")
    controller = build_ui_controller(compose)
    assert controller.run is run_command
    assert controller.open_url is webbrowser.open
    assert controller.compose_file == compose


def test_ui_controller_file_check_is_a_file_check(tmp_path: Path) -> None:
    """
    The file check is true for a file only.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when a file is True and a directory and a
        missing path are False.
    :rtype: None
    """
    file = tmp_path / "compose.yaml"
    file.write_text("services: {}")
    check = build_ui_controller(file).file_exists
    assert check(file) is True
    assert check(tmp_path) is False
    assert check(tmp_path / "missing.yaml") is False


def test_ui_controller_probes_loopback_port_3001(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The port probe asks `port_in_use` about 127.0.0.1:3001.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the probe was called once with that
        address and its answer is returned.
    :rtype: None
    """
    calls: list[tuple[str, int]] = []

    def record(host: str, port: int) -> bool:
        calls.append((host, port))
        return True

    patch_bootstrap(monkeypatch, "port_in_use", record)
    controller = build_ui_controller(Path("compose.yaml"))
    assert controller.port_busy() is True
    assert calls == [("127.0.0.1", 3001)]


def test_default_container_has_no_ui_checks_inputs() -> None:
    """
    With the fake runtime the UI probe and tag source are not wired.

    :returns: Nothing. Passes when both are None, so the doctor cannot
        report a healthy UI that nothing probed.
    :rtype: None
    """
    container = build_default_container()
    assert container.ui_probe is None
    assert container.image_tags is None


def test_container_carries_the_atomic_file_writer() -> None:
    """
    The container hands the CLI the shared atomic writer, so the bench CSV
    migration does not carry its own copy.

    :returns: Nothing. Passes when `write_file` is `write_if_changed`.
    :rtype: None
    """
    assert build_default_container().write_file is write_if_changed


def test_container_defaults_for_ui_checks_are_not_wired() -> None:
    """
    A container built without the UI inputs does not look healthy.

    :returns: Nothing. Passes when both fields default to None.
    :rtype: None
    """
    base = build_default_container()
    bare = Container(
        provider=base.provider,
        registry=base.registry,
        runtime=base.runtime,
        hardware=base.hardware,
        model_config=base.model_config,
    )
    assert bare.ui_probe is None
    assert bare.image_tags is None
    assert bare.model_files is None
    assert bare.compose_env is None


def test_llamaswap_runtime_wires_the_real_probe_and_env_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    With the llama-swap runtime the container uses the real functions.

    :param Path tmp_path: A scratch directory used as the working one.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the probe is `http_status` and the tag
        source reads `deploy/runtime/.env` under the working directory.
    :rtype: None
    """
    env = tmp_path / "deploy" / "runtime" / ".env"
    env.parent.mkdir(parents=True)
    env.write_text("OPEN_WEBUI_TAG=v9.9.9\n")
    monkeypatch.chdir(tmp_path)
    container = build_container(Settings(runtime="llamaswap"))
    assert container.ui_probe is http_status
    assert container.image_tags is not None
    assert container.image_tags() == {"OPEN_WEBUI_TAG": "v9.9.9"}


def test_llamaswap_runtime_wires_the_model_file_sources(
    tmp_path: Path,
) -> None:
    """
    The doctor's model checks read the store and the `.env` next to the
    configured llama-swap config.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the listing shows the GGUF in
        `models_dir` and the env reader returns the sibling `.env`.
    :rtype: None
    """
    models = tmp_path / "models"
    models.mkdir()
    (models / "a.gguf").write_bytes(b"x")
    config = tmp_path / "runtime" / "llama-swap.yaml"
    config.parent.mkdir()
    (config.parent / ".env").write_text("MODELS_DIR=/m\n")
    container = build_container(
        Settings(
            runtime="llamaswap", models_dir=models, llama_swap_config=config
        )
    )
    assert container.model_files is not None
    assert [f.name for f in container.model_files()] == ["a.gguf"]
    assert container.compose_env is not None
    assert container.compose_env() == {"MODELS_DIR": "/m"}


def test_image_tags_and_folder_check_read_the_same_env(
    tmp_path: Path,
) -> None:
    """
    The image tags and the models folder come from one `.env`: the one
    next to the configured llama-swap config.

    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when both readers return the same values
        from the sibling `.env`, not from the working directory's.
    :rtype: None
    """
    config = tmp_path / "runtime" / "llama-swap.yaml"
    config.parent.mkdir()
    (config.parent / ".env").write_text("MODELS_DIR=/m\nLLAMA_SWAP_TAG=v1\n")
    container = build_container(
        Settings(runtime="llamaswap", llama_swap_config=config)
    )
    assert container.image_tags is not None
    assert container.compose_env is not None
    expected = {"MODELS_DIR": "/m", "LLAMA_SWAP_TAG": "v1"}
    assert container.image_tags() == expected
    assert container.compose_env() == expected


def test_default_settings_build_the_http_model_store(tmp_path: Path) -> None:
    """
    With no choice made, the downloader is `HttpModelStore` on `models_dir`.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the class and directory are as expected.
    :rtype: None
    """
    store = build_model_store(Settings(models_dir=tmp_path))
    assert isinstance(store, HttpModelStore)
    assert store.directory == tmp_path


def test_hub_and_fake_choices_build_their_own_store(tmp_path: Path) -> None:
    """
    "hub" builds `HubModelStore` and "fake" builds `FakeModelStore`.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when each value builds its own class.
    :rtype: None
    """
    hub = build_model_store(
        Settings(model_download="hub", models_dir=tmp_path)
    )
    fake = build_model_store(Settings(model_download="fake"))
    assert isinstance(hub, HubModelStore)
    assert hub.directory == tmp_path
    assert isinstance(fake, FakeModelStore)


def test_the_modelscope_provider_builds_the_modelscope_store(
    tmp_path: Path,
) -> None:
    """
    `model_provider: modelscope` builds `ModelScopeModelStore`, and an
    explicit provider argument beats the setting both ways.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when each choice builds its own class.
    :rtype: None
    """
    settings = Settings(model_provider="modelscope", models_dir=tmp_path)
    scoped = build_model_store(settings)
    assert isinstance(scoped, ModelScopeModelStore)
    assert scoped.directory == tmp_path
    assert isinstance(
        build_model_store(settings, "huggingface"), HttpModelStore
    )
    plain = Settings(models_dir=tmp_path)
    assert isinstance(
        build_model_store(plain, "modelscope"), ModelScopeModelStore
    )


def test_the_fake_downloader_wins_over_the_provider() -> None:
    """
    `model_download: fake` stays in memory whichever provider is asked.

    :returns: Nothing. Passes when a fake is built for ModelScope too.
    :rtype: None
    """
    settings = Settings(model_download="fake", model_provider="modelscope")
    assert isinstance(build_model_store(settings), FakeModelStore)


def test_hf_base_url_points_the_http_store_at_a_mirror(
    tmp_path: Path,
) -> None:
    """
    `hf_base_url` is the hub URL of the HTTP store (for example hf-mirror).

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the store sends its requests to it.
    :rtype: None
    """
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(404)

    settings = Settings(
        models_dir=tmp_path, hf_base_url="https://hf-mirror.test/"
    )
    store = build_model_store(settings)
    assert isinstance(store, HttpModelStore)
    store._link.client.close()
    store._link = dataclasses.replace(
        store._link,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(SourceUnavailable):
        store.inspect(ModelSource("a/b", "f.gguf"))
    assert seen == ["https://hf-mirror.test/a/b/resolve/main/f.gguf"]


def test_importing_bootstrap_does_not_import_huggingface_hub() -> None:
    """
    The optional library is not loaded by importing bootstrap or by building
    the hub store.

    :returns: Nothing. Passes when a fresh interpreter has no such module.
    :rtype: None
    """
    code = (
        "import sys\n"
        "from crisol.bootstrap import build_model_store\n"
        "from crisol.config.settings import Settings\n"
        "build_model_store(Settings(model_download='hub'))\n"
        "raise SystemExit('huggingface_hub' in sys.modules)\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], check=False, timeout=60
    )
    assert result.returncode == 0


def test_hub_without_the_library_fails_with_the_hint_not_a_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    "hub" with the library missing raises the install hint at first use; it
    never silently downloads over HTTP.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when the first use raises the hint.
    :rtype: None
    """
    monkeypatch.setitem(sys.modules, "huggingface_hub", None)
    store = build_model_store(
        Settings(model_download="hub", models_dir=tmp_path)
    )
    source = ModelSource("owner/repo", "model.gguf")
    with pytest.raises(ModelStoreError, match=r"crisol-ai\[hf\]"):
        store.inspect(source)


def test_the_hf_token_never_appears_in_a_store_repr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The token reaches both real stores but not their repr or str.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when neither text holds the token.
    :rtype: None
    """
    monkeypatch.setenv("HF_TOKEN", "hf_secret_value")
    both = (
        Settings(model_download="http", models_dir=tmp_path),
        Settings(model_download="hub", models_dir=tmp_path),
    )
    for settings in both:
        store = build_model_store(settings)
        assert "hf_secret_value" not in repr(store)
        assert "hf_secret_value" not in str(store)


def test_model_catalog_reads_the_yaml_file_and_its_shared_block(
    tmp_path: Path,
) -> None:
    """
    With `registry: yaml` the catalog holds the file's models and shared.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the runtime ids and shared ttl match.
    :rtype: None
    """
    path = tmp_path / "models.yaml"
    path.write_text(
        "shared: {ttl: 77}\nmodels:\n  - {alias: a, id: a, roles: [chat]}\n",
        encoding="utf-8",
    )
    settings = Settings(registry="yaml", models_file=path)
    catalog = build_model_catalog(settings)
    assert [spec.runtime_id for spec in catalog.specs] == ["a"]
    assert catalog.shared.ttl == 77


def test_model_catalog_of_the_fake_registry_has_no_shared_values() -> None:
    """
    With the fake registry the catalog has its one model and empty shared.

    :returns: Nothing. Passes when one spec and a blank shared are built.
    :rtype: None
    """
    catalog = build_model_catalog(Settings())
    assert len(catalog.specs) == 1
    assert catalog.shared == SharedSettings()


def test_editor_source_reads_the_yaml_file_and_its_base(
    tmp_path: Path,
) -> None:
    """
    With `registry: yaml` the source holds the file's models and base.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the runtime ids and the base command
        match the file.
    :rtype: None
    """
    path = tmp_path / "models.yaml"
    path.write_text(
        "shared: {base: /app/llama-server --jinja}\n"
        "models:\n  - {alias: a, id: a, roles: [chat]}\n",
        encoding="utf-8",
    )
    settings = Settings(registry="yaml", models_file=path)
    source = build_editor_source(settings)
    assert [spec.runtime_id for spec in source.registry.list()] == ["a"]
    assert source.shared.base == "/app/llama-server --jinja"


def test_editor_source_of_the_fake_registry_has_no_shared_values() -> None:
    """
    With the fake registry the source has its one model and empty shared.

    :returns: Nothing. Passes when one spec and a blank shared are built.
    :rtype: None
    """
    source = build_editor_source(Settings())
    assert len(source.registry.list()) == 1
    assert source.shared == SharedSettings()


def test_config_writer_validates_through_the_compose_file_next_to_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The compose file is found from the config's folder, not from the
    directory the command runs in.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: A scratch directory.
    :returns: Nothing. Passes when the validation command names the
        compose file next to the live config, though cwd is elsewhere.
    :rtype: None
    """
    runtime = tmp_path / "runtime"
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    seen: list[ContainerTarget] = []

    def record(
        _live: Path,
        _text: str,
        target: ContainerTarget,
        _run: ExecRunner,
    ) -> WriteOutcome:
        seen.append(target)
        return WriteOutcome(True, Validation.VALID)

    patch_bootstrap(monkeypatch, "write_validated", record)
    write = bootstrap.build_config_writer(runtime / "llama-swap.yaml")
    assert write("text") == ConfigWrite(written=True, validated=True)
    assert str(runtime / "compose.yaml") in seen[0].probe


def test_both_real_stores_get_the_hf_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `HF_TOKEN` is handed to the http store and to the hub store.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when each constructor got the token text,
        and a store built without a token got None.
    :rtype: None
    """
    seen: dict[str, str | None] = {}

    def recorder(name: str) -> Callable[..., FakeModelStore]:
        def build(*_args: object, **kwargs: str | None) -> FakeModelStore:
            seen[name] = kwargs.get("token")
            return FakeModelStore()

        return build

    patch_bootstrap(monkeypatch, "HttpModelStore", recorder("http"))
    patch_bootstrap(monkeypatch, "HubModelStore", recorder("hub"))
    monkeypatch.setenv("HF_TOKEN", "hf_secret_value")
    for choice in ("http", "hub"):
        build_model_store(Settings(model_download=choice, models_dir=tmp_path))
    assert seen == {"http": "hf_secret_value", "hub": "hf_secret_value"}
    monkeypatch.delenv("HF_TOKEN")
    build_model_store(Settings(model_download="http", models_dir=tmp_path))
    assert seen["http"] is None


def test_an_unchanged_models_file_is_not_rewritten(tmp_path: Path) -> None:
    """
    Writing the same text leaves the file, and its mtime, alone.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the mtime is the old one after writing
        the same text, and a different text does change the file.
    :rtype: None
    """
    path = tmp_path / "models.yaml"
    path.write_text("models: []\n", encoding="utf-8")
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    tools = bootstrap.build_edit_tools(Settings(models_file=path))
    tools.write_models("models: []\n")
    assert path.stat().st_mtime_ns == 1_000_000_000
    tools.write_models("models: [a]\n")
    assert path.read_text(encoding="utf-8") == "models: [a]\n"
    assert path.stat().st_mtime_ns != 1_000_000_000


def test_apply_tools_read_the_config_file_as_it_is(tmp_path: Path) -> None:
    """
    `read_config` gives the exact text on disk, or None when it is missing.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when a missing file gives None, a file gives
        its text with the line endings kept, and `running_ids` is empty
        for the fake runtime.
    :rtype: None
    """
    path = tmp_path / "llama-swap.yaml"
    tools = bootstrap.build_apply_tools(Settings(llama_swap_config=path))
    assert tools.read_config() is None
    path.write_bytes(b"a: 1\r\nb: 2\r\n")
    assert tools.read_config() == "a: 1\r\nb: 2\r\n"
    assert tools.running_ids() == []


def test_running_ids_lists_every_loaded_model(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `running_ids` returns the id of each model the runtime has loaded.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when two loaded models give both ids, in
        order.
    :rtype: None
    """
    loaded = [RunningModel("model-a", "ready", None)]
    loaded.append(RunningModel("model-b", "ready", None))
    runtime = FakeRuntime(available=["model-a", "model-b"], running=loaded)
    patch_bootstrap(monkeypatch, "build_runtime", lambda _s: runtime)
    assert bootstrap.build_running_ids(Settings())() == ["model-a", "model-b"]


def test_build_safe_writer_gives_the_working_routine(tmp_path: Path) -> None:
    """
    The writer from the composition root edits a file with a backup.

    :param Path tmp_path: A scratch directory.
    :returns: None; a pass means the file changed and a backup was made.
    :rtype: None
    """
    target = tmp_path / "f.txt"
    target.write_text("old")
    wrote, backup = build_safe_writer()(
        target, lambda _old: "new", lambda _new, _old: None, ""
    )
    assert wrote is True
    assert target.read_text() == "new"
    assert backup is not None
    assert backup.read_text() == "old"


def test_fake_runtime_wires_no_model_list_reader() -> None:
    """
    With the fake runtime nothing reads `/v1/models`.

    :returns: Nothing. Passes when the reader is None (the editor checks
        are skipped, never a healthy PASS) and the source is built.
    :rtype: None
    """
    container = build_default_container()
    assert container.served_models is None
    assert container.editor_source is not None


def test_llamaswap_runtime_wires_the_model_list_reader() -> None:
    """
    With the llama-swap runtime the reader is a callable.

    :returns: Nothing. Passes when the reader is wired (it is not called:
        that would reach the network).
    :rtype: None
    """
    container = build_container(Settings(runtime="llamaswap"))
    assert callable(container.served_models)


def test_deep_probes_are_wired_only_for_llamaswap() -> None:
    """
    The deep runner is None for the fake runtime and a callable otherwise.

    :returns: None; a pass means None, then a callable (not called: that
        would reach the network).
    :rtype: None
    """
    assert build_default_container().deep_probes is None
    container = build_container(Settings(runtime="llamaswap"))
    assert callable(container.deep_probes)


def test_the_model_list_reader_uses_the_configured_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The reader is bound to `base_url`, read lazily when it is called.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means the real reader is called once, with the
        configured URL and nothing else.
    :rtype: None
    """
    calls: list[tuple[object, ...]] = []

    def reader(*args: object) -> list[object]:
        """
        Record the call.

        :param object args: What the reader was called with.
        :returns: No entries.
        :rtype: list[object]
        """
        calls.append(args)
        return []

    patch_bootstrap(monkeypatch, "read_served_models", reader)
    settings = Settings(runtime="llamaswap", base_url="http://x.test:9/v1")
    container = build_container(settings)
    assert container.served_models is not None
    assert container.served_models() == []
    assert calls == [("http://x.test:9/v1",)]


def test_the_deep_runner_is_bound_to_the_base_url_and_the_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The deep runner is the probe function with the URL and timeout set.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: None; a pass means a partial of the real function holding
        the configured URL and the shared 300 s timeout.
    :rtype: None
    """

    def runner(*_args: object, **_kwargs: object) -> tuple[()]:
        """
        Stand in for the real runner.

        :param object _args: Ignored.
        :param object _kwargs: Ignored.
        :returns: No results.
        :rtype: tuple[()]
        """
        return ()

    patch_bootstrap(monkeypatch, "run_deep_probes", runner)
    settings = Settings(runtime="llamaswap", base_url="http://x.test:9/v1")
    probes = build_container(settings).deep_probes
    assert isinstance(probes, functools.partial)
    assert probes.func is runner
    assert probes.args == ("http://x.test:9/v1",)
    assert probes.keywords == {"timeout_seconds": DEFAULT_TIMEOUT_SECONDS}
    assert DEFAULT_TIMEOUT_SECONDS == 300.0


def test_recover_tools_use_the_compose_file_next_to_the_config() -> None:
    """
    The recover tools get the real docker runner and the sibling file.

    :returns: None. A pass means the Compose file sits next to the
        llama-swap config, the runner is `run_command` and nothing ran.
    :rtype: None
    """
    settings = Settings(llama_swap_config=Path("/srv/crisol/llama-swap.yaml"))
    tools = bootstrap.build_recover_tools(settings)
    assert tools.compose_file == Path("/srv/crisol/compose.yaml")
    assert tools.run is run_command
    assert tools.file_exists is Path.is_file


def test_route_policy_reads_the_block_of_the_models_file(
    tmp_path: Path,
) -> None:
    """
    `registry: yaml` reads the `routing:` block from `models_file`.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. A pass means the policy has the file's default.
    :rtype: None
    """
    models = tmp_path / "models.yaml"
    models.write_text(
        "models:\n  - {alias: z, id: id-z, roles: [chat]}\n"
        "routing:\n  default: z\n"
    )
    policy = bootstrap.build_route_policy(
        Settings(registry="yaml", models_file=models)
    )
    assert policy is not None
    assert policy.default == "z"


def test_route_policy_is_none_without_a_block_or_with_the_fake_registry(
    tmp_path: Path,
) -> None:
    """
    No `routing:` block, or no models file at all, means no policy.

    :param Path tmp_path: Pytest fixture, an empty directory.
    :returns: Nothing. A pass means both cases give None.
    :rtype: None
    """
    models = tmp_path / "models.yaml"
    models.write_text("models:\n  - {alias: z, id: id-z, roles: [chat]}\n")
    without_block = Settings(registry="yaml", models_file=models)
    assert bootstrap.build_route_policy(without_block) is None
    assert bootstrap.build_route_policy(Settings()) is None


def test_cpu_backend_with_nvidia_smi_detects_no_gpu_but_ram() -> None:
    """
    With `backend: cpu` the nvidia-smi detector never asks about a GPU.

    :returns: Nothing. Passes when the profile has no GPU and RAM.
    :rtype: None
    """
    cpu = build_container(Settings(hardware="nvidia-smi", backend="cpu"))
    assert isinstance(cpu.hardware, NvidiaSmiDetector)
    profile = cpu.hardware.detect()
    assert profile.gpus == ()
    assert profile.ram_total_mb > 0


def test_the_hf_token_goes_only_to_hugging_face_hosts(
    tmp_path: Path,
) -> None:
    """
    A custom `hf_base_url` host never receives the Hugging Face token.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the token reaches huggingface.co and
        a subdomain of it, and no other host.
    :rtype: None
    """
    token = "hf_secret_token_value"
    hosts = {
        None: token,
        "https://huggingface.co": token,
        "https://hub.huggingface.co": token,
        "https://hf-mirror.test": None,
        "https://nothuggingface.co": None,
        "https://huggingface.co.evil.test": None,
        "http://localhost:9000": None,
    }
    for url, expected in hosts.items():
        settings = Settings.model_validate(
            {"models_dir": tmp_path, "hf_base_url": url, "HF_TOKEN": token}
        )
        store = build_model_store(settings)
        assert isinstance(store, HttpModelStore)
        assert store._link.token == expected, url


def test_the_hub_downloader_gets_no_token_for_a_foreign_hf_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The library reads `HF_ENDPOINT` itself, so the token follows its host.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Sets `HF_ENDPOINT`.
    :returns: Nothing. Passes when the hub store keeps the token with no
        endpoint, a huggingface.co endpoint or a subdomain, and has none
        for any other host.
    :rtype: None
    """
    token = "hf_secret_token_value"
    endpoints = {
        None: token,
        "https://huggingface.co": token,
        "https://hub.huggingface.co": token,
        "https://hf-mirror.test": None,
        "https://huggingface.co.evil.test": None,
        "http://localhost:9000": None,
        "http://huggingface.co": None,
        "huggingface.co": None,
    }
    for endpoint, expected in endpoints.items():
        if endpoint is None:
            monkeypatch.delenv("HF_ENDPOINT", raising=False)
        else:
            monkeypatch.setenv("HF_ENDPOINT", endpoint)
        settings = Settings.model_validate(
            {
                "models_dir": tmp_path,
                "model_download": "hub",
                "HF_TOKEN": token,
            }
        )
        store = build_model_store(settings)
        assert isinstance(store, HubModelStore)
        assert store._token == expected, endpoint
