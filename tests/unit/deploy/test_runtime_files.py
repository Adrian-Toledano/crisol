"""Tests for the runtime files in `deploy/runtime/`.

The Compose file and `llama-swap.yaml` encode policy: the image is pinned,
the server listens on loopback only, and every model leaves the GPU when idle.
Nothing here starts Docker. The tests read the files and check that policy,
so a careless edit fails CI instead of surprising the GPU later.

The file is ordered constants, functions, then tests.
"""

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from crisol.application.doctor.server_checks import CPU_TAG_PATTERN
from crisol.application.ui import UI_HOST, UI_PORT
from crisol.config.settings import Settings
from crisol.domain.models import ModelRole
from crisol.infrastructure.registry.yaml_registry import load_specs

RUNTIME_DIR = Path(__file__).resolve().parents[3] / "deploy" / "runtime"
PINNED_TAG = re.compile(r"v\d+-cuda-b\d+")
WEBUI_TAG = re.compile(r"v\d+\.\d+\.\d+")
TASK_SWITCHES = (
    "ENABLE_TITLE_GENERATION",
    "ENABLE_TAGS_GENERATION",
    "ENABLE_FOLLOW_UP_GENERATION",
    "ENABLE_SEARCH_QUERY_GENERATION",
    "ENABLE_RETRIEVAL_QUERY_GENERATION",
    "ENABLE_AUTOCOMPLETE_GENERATION",
)
MODEL_FILE = re.compile(r"--model /models/\S+\.gguf")


def read_env_example() -> dict[str, str]:
    """
    Read `.env.example` as a name-to-value mapping.

    :returns: Every `NAME=value` line, ignoring blanks and comments.
    :rtype: dict[str, str]
    """
    values: dict[str, str] = {}
    for line in (RUNTIME_DIR / ".env.example").read_text().splitlines():
        text = line.strip()
        if text and not text.startswith("#"):
            name, _, value = text.partition("=")
            values[name] = value
    return values


def llama_swap_service() -> dict[str, Any]:
    """
    Return the `llama-swap` service of the Compose file.

    :returns: The service mapping.
    :rtype: dict[str, Any]
    """
    service = read_yaml("compose.yaml")["services"]["llama-swap"]
    assert isinstance(service, dict)
    return service


def open_webui_service() -> dict[str, Any]:
    """
    Return the `open-webui` service of the Compose file.

    :returns: The service mapping.
    :rtype: dict[str, Any]
    """
    service = read_yaml("compose.yaml")["services"]["open-webui"]
    assert isinstance(service, dict)
    return service


def read_yaml(name: str) -> dict[str, Any]:
    """
    Read a YAML file from `deploy/runtime/`.

    :param str name: The file name, for example "compose.yaml".
    :returns: The parsed top-level mapping.
    :rtype: dict[str, Any]
    """
    content = yaml.safe_load((RUNTIME_DIR / name).read_text())
    assert isinstance(content, dict)
    return content


def model_commands() -> dict[str, str]:
    """
    Return the launch command of every model in `llama-swap.yaml`.

    :returns: Model name to its `cmd` text.
    :rtype: dict[str, str]
    """
    models = read_yaml("llama-swap.yaml")["models"]
    return {name: entry["cmd"] for name, entry in models.items()}


def test_image_tag_comes_from_env_and_is_not_floating() -> None:
    """
    The image tag is a variable, and `.env.example` pins a versioned one.

    A floating tag such as `cuda` would change what runs without any commit.

    :returns: Nothing. Passes when the image uses `${LLAMA_SWAP_TAG}` and the
        example value looks like `v<release>-cuda-b<build>`.
    :rtype: None
    """
    image = llama_swap_service()["image"]
    assert image == "ghcr.io/mostlygeek/llama-swap:${LLAMA_SWAP_TAG}"
    tag = read_env_example()["LLAMA_SWAP_TAG"]
    assert PINNED_TAG.fullmatch(tag), tag


def test_models_directory_is_set_in_env_example() -> None:
    """
    `.env.example` tells the user to choose where the model files live.

    :returns: Nothing. Passes when `MODELS_DIR` is present.
    :rtype: None
    """
    assert "MODELS_DIR" in read_env_example()


def test_server_listens_on_loopback_only() -> None:
    """
    The server is not reachable from other machines.

    :returns: Nothing. Passes when `--listen` is `127.0.0.1:8080`.
    :rtype: None
    """
    command = llama_swap_service()["command"]
    listen_index = command.index("--listen")
    assert command[listen_index + 1] == "127.0.0.1:8080"


def test_server_restarts_unless_stopped() -> None:
    """
    The server comes back after a reboot, unless the user stopped it.

    :returns: Nothing. Passes when the restart policy is `unless-stopped`.
    :rtype: None
    """
    assert llama_swap_service()["restart"] == "unless-stopped"


def test_gpu_is_reserved_for_the_container() -> None:
    """
    The container may use the NVIDIA GPU.

    :returns: Nothing. Passes when a device reservation asks for the
        `nvidia` driver with the `gpu` capability.
    :rtype: None
    """
    resources = llama_swap_service()["deploy"]["resources"]
    devices = resources["reservations"]["devices"]
    assert any(
        device["driver"] == "nvidia" and "gpu" in device["capabilities"]
        for device in devices
    )


def test_llama_swap_uses_host_networking_and_all_gpus() -> None:
    """
    The server shares the host network and reserves every GPU.

    :returns: Nothing. Passes when `network_mode` is `host` and the nvidia
        reservation has count "all" and capabilities exactly ["gpu"].
    :rtype: None
    """
    service = llama_swap_service()
    assert service["network_mode"] == "host"
    resources = service["deploy"]["resources"]
    devices = resources["reservations"]["devices"]
    nvidia = [device for device in devices if device["driver"] == "nvidia"]
    assert len(nvidia) == 1
    assert str(nvidia[0]["count"]) == "all"
    assert nvidia[0]["capabilities"] == ["gpu"]


def test_models_and_config_are_mounted_read_only() -> None:
    """
    The container can read the model files and config but not change them.

    :returns: Nothing. Passes when both volumes end in `:ro`.
    :rtype: None
    """
    volumes = llama_swap_service()["volumes"]
    assert "${MODELS_DIR}:/models:ro" in volumes
    assert "./:/app/cfg:ro" in volumes
    assert not [path for path in volumes if "config.yaml" in path]


def test_config_directory_is_mounted_and_passed_to_the_server() -> None:
    """
    The directory is mounted, so a rename write reaches the watcher.

    :returns: Nothing. Passes when `--config` names the file inside the
        mounted directory and no single file is mounted for it.
    :rtype: None
    """
    command = llama_swap_service()["command"]
    assert command[command.index("--config") + 1] == (
        "/app/cfg/llama-swap.yaml"
    )


def test_every_model_leaves_the_gpu_when_idle() -> None:
    """
    Each model has a positive `ttl`, so its process is stopped when idle.

    Without a `ttl` the model stays loaded and keeps holding VRAM.

    :returns: Nothing. Passes when every model has an integer `ttl` > 0.
    :rtype: None
    """
    models = read_yaml("llama-swap.yaml")["models"]
    assert models
    for name, entry in models.items():
        ttl = entry.get("ttl")
        assert isinstance(ttl, int), name
        assert ttl > 0, name


def test_models_never_run_side_by_side() -> None:
    """
    No `groups` section, because groups allow models to share the GPU.

    :returns: Nothing. Passes when the file has no `groups` key.
    :rtype: None
    """
    assert "groups" not in read_yaml("llama-swap.yaml")


def test_no_comment_hides_inside_a_launch_command() -> None:
    """
    A `#` inside a `cmd` or macro would be passed to llama-server verbatim.

    :returns: Nothing. Passes when no command or macro text contains `#`.
    :rtype: None
    """
    config = read_yaml("llama-swap.yaml")
    texts = [*model_commands().values(), *config["macros"].values()]
    assert [text for text in texts if "#" in text] == []


def test_every_model_uses_the_shared_flags_and_a_gguf_file() -> None:
    """
    Each model starts from `${base}` and names a GGUF file and a context size.

    :returns: Nothing. Passes when every command has all three.
    :rtype: None
    """
    for name, command in model_commands().items():
        assert "${base}" in command, name
        assert MODEL_FILE.search(command), name
        assert "--ctx-size" in command, name


def test_shared_flags_bind_to_loopback_and_serve_one_request() -> None:
    """
    The llama-server processes listen on loopback and run one slot.

    :returns: Nothing. Passes when the `base` macro has `--host 127.0.0.1`
        and `--parallel 1`.
    :rtype: None
    """
    base = read_yaml("llama-swap.yaml")["macros"]["base"]
    assert "--host 127.0.0.1" in base
    assert "--parallel 1" in base


def test_the_dense_model_does_not_offload_experts() -> None:
    """
    `qwen3-8b-q4_k_m` stays fully in VRAM, so it has no `--n-cpu-moe`.

    :returns: Nothing. Passes when the flag is absent from its command.
    :rtype: None
    """
    assert "--n-cpu-moe" not in model_commands()["qwen3-8b-q4_k_m"]


def test_default_model_from_settings_exists_in_the_runtime_config() -> None:
    """
    The alias the app uses by default is a model the server can load.

    Keeps `Settings.default_model` and `llama-swap.yaml` from drifting apart.

    :returns: Nothing. Passes when the default alias is a model name.
    :rtype: None
    """
    assert Settings().default_model in model_commands()


def test_the_small_first_run_model_is_the_default_and_in_the_config() -> None:
    """
    The first-run default is the 1.7B Q8_0 file, and the 8B is opt-in.

    The default alias comes first among the chat models of
    `config/models.yaml`, and both models are served by `llama-swap.yaml`
    from the files the README tells the user to download.

    :returns: Nothing. Passes when the default, the registry order and the
        two launch commands agree.
    :rtype: None
    """
    small = "qwen3-1.7b-q8_0"
    big = "qwen3-8b-q4_k_m"
    commands = model_commands()
    specs = load_specs(RUNTIME_DIR.parents[1] / "config" / "models.yaml")
    chat = [spec.runtime_id for spec in specs if ModelRole.CHAT in spec.roles]
    assert Settings().default_model == small
    assert chat[:2] == [small, big]
    assert "--model /models/Qwen3-1.7B-Q8_0.gguf" in commands[small]
    assert "--model /models/Qwen3-8B-Q4_K_M.gguf" in commands[big]


def test_open_webui_image_is_pinned_from_env() -> None:
    """
    The Open WebUI tag is a variable and `.env.example` pins a release.

    A floating tag (`main`, `latest`, `cuda`) would change what runs
    without any commit (ADR-0015).

    :returns: Nothing. Passes when the image uses `${OPEN_WEBUI_TAG}` and
        the example value looks like `v<major>.<minor>.<patch>`.
    :rtype: None
    """
    image = open_webui_service()["image"]
    assert image == "ghcr.io/open-webui/open-webui:${OPEN_WEBUI_TAG}"
    tag = read_env_example()["OPEN_WEBUI_TAG"]
    assert WEBUI_TAG.fullmatch(tag), tag


def test_open_webui_listens_on_loopback_only() -> None:
    """
    The UI is not reachable from other machines.

    :returns: Nothing. Passes when the service uses host networking, binds
        `HOST=127.0.0.1` and publishes no ports.
    :rtype: None
    """
    service = open_webui_service()
    assert service["network_mode"] == "host"
    assert service["environment"]["HOST"] == "127.0.0.1"
    assert "ports" not in service


def test_open_webui_talks_only_to_llama_swap() -> None:
    """
    The only connection is llama-swap's OpenAI endpoint; Ollama is off.

    :returns: Nothing. Passes when the base URL is the llama-swap loopback
        address and the Ollama API is disabled.
    :rtype: None
    """
    environment = open_webui_service()["environment"]
    assert environment["OPENAI_API_BASE_URL"] == "http://127.0.0.1:8080/v1"
    assert str(environment["ENABLE_OLLAMA_API"]).lower() == "false"


def test_open_webui_telemetry_is_off() -> None:
    """
    Analytics and telemetry switches are all set off.

    :returns: Nothing. Passes when the two opt-out variables are "true" and
        `ANONYMIZED_TELEMETRY` is "false".
    :rtype: None
    """
    environment = open_webui_service()["environment"]
    assert str(environment["SCARF_NO_ANALYTICS"]).lower() == "true"
    assert str(environment["DO_NOT_TRACK"]).lower() == "true"
    assert str(environment["ANONYMIZED_TELEMETRY"]).lower() == "false"


def test_open_webui_version_update_check_is_off() -> None:
    """
    Open WebUI does not call out to check for a newer version.

    :returns: Nothing. Passes when `ENABLE_VERSION_UPDATE_CHECK` is "false".
    :rtype: None
    """
    environment = open_webui_service()["environment"]
    value = environment["ENABLE_VERSION_UPDATE_CHECK"]
    assert str(value).lower() == "false"


def test_open_webui_background_tasks_are_disabled() -> None:
    """
    Title, tag and query generation are off, so idle models stay unloaded.

    :returns: Nothing. Passes when every task switch is "false".
    :rtype: None
    """
    environment = open_webui_service()["environment"]
    for name in TASK_SWITCHES:
        assert str(environment[name]).lower() == "false", name


def test_open_webui_keeps_auth_and_its_data() -> None:
    """
    Login stays on, and chats persist in a named volume across restarts.

    :returns: Nothing. Passes when `WEBUI_AUTH` is not false, the restart
        policy is `unless-stopped` and `/app/backend/data` is a named volume
        declared at the top level.
    :rtype: None
    """
    compose = read_yaml("compose.yaml")
    service = open_webui_service()
    assert str(service["environment"]["WEBUI_AUTH"]).lower() == "true"
    assert service["restart"] == "unless-stopped"
    volume = "open-webui-data:/app/backend/data"
    assert volume in service["volumes"]
    assert "open-webui-data" in compose["volumes"]


@pytest.mark.parametrize("name", ["compose.yaml", "llama-swap.yaml"])
def test_runtime_yaml_files_parse(name: str) -> None:
    """
    Both files are valid YAML mappings.

    :param str name: The file name, supplied by the parametrize table.
    :returns: Nothing. Passes when the file parses to a mapping.
    :rtype: None
    """
    assert isinstance(read_yaml(name), dict)


def test_open_webui_host_and_port_match_the_ui_command() -> None:
    """
    The address `crisol ui` prints and probes is the one Compose binds.

    :returns: Nothing. Passes when `HOST` equals `UI_HOST` and `PORT`
        equals `str(UI_PORT)`.
    :rtype: None
    """
    environment = open_webui_service()["environment"]
    assert environment["HOST"] == UI_HOST
    assert environment["PORT"] == str(UI_PORT)


def cpu_service() -> dict[str, Any]:
    """
    Return the `llama-swap` service of the CPU Compose file.

    :returns: The service mapping.
    :rtype: dict[str, Any]
    """
    service = read_yaml("compose.cpu.yaml")["services"]["llama-swap"]
    assert isinstance(service, dict)
    return service


def test_cpu_compose_reserves_no_gpu_device() -> None:
    """
    The CPU file asks for no NVIDIA device and no other device.

    :returns: Nothing. Passes when the service has no `deploy` and no
        `devices` key and the file has no nvidia driver line.
    :rtype: None
    """
    service = cpu_service()
    assert "deploy" not in service
    assert "devices" not in service
    text = (RUNTIME_DIR / "compose.cpu.yaml").read_text()
    assert "driver: nvidia" not in text


def test_cpu_compose_pins_a_cpu_tag_from_env() -> None:
    """
    The CPU image tag is a variable and `.env.example` pins a versioned CPU
    tag, never the floating `cpu` tag.

    :returns: Nothing. Passes when the image uses `${LLAMA_SWAP_CPU_TAG}`
        and the example value looks like `v<release>-cpu-b<build>`.
    :rtype: None
    """
    image = cpu_service()["image"]
    assert image == "ghcr.io/mostlygeek/llama-swap:${LLAMA_SWAP_CPU_TAG}"
    tag = read_env_example()["LLAMA_SWAP_CPU_TAG"]
    assert re.fullmatch(CPU_TAG_PATTERN, tag), tag


def test_cpu_compose_keeps_the_cuda_service_policy() -> None:
    """
    The CPU service is the CUDA service minus the GPU: same network, restart
    policy, mounts and command.

    :returns: Nothing. Passes when those four keys are equal.
    :rtype: None
    """
    cuda = llama_swap_service()
    cpu = cpu_service()
    for key in ("network_mode", "restart", "volumes", "command"):
        assert cpu[key] == cuda[key], key


@pytest.mark.parametrize(
    ("file", "name"),
    [
        ("compose.yaml", "llama-swap"),
        ("compose.yaml", "open-webui"),
        ("compose.cpu.yaml", "llama-swap"),
    ],
)
def test_no_service_may_listen_to_network_traffic(
    file: str, name: str
) -> None:
    """
    With host networking, raw sockets would let a container read what other
    programs send over loopback.

    :param str file: The Compose file, supplied by the parametrize table.
    :param str name: The service, supplied by the parametrize table.
    :returns: Nothing. Passes when the service drops `NET_RAW` and adds no
        capability and is not privileged.
    :rtype: None
    """
    service = read_yaml(file)["services"][name]
    assert "NET_RAW" in service.get("cap_drop", [])
    assert "cap_add" not in service
    assert not service.get("privileged", False)
