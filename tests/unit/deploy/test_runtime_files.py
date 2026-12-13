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

from crisol.config.settings import Settings

RUNTIME_DIR = Path(__file__).resolve().parents[3] / "deploy" / "runtime"
PINNED_TAG = re.compile(r"v\d+-cuda-b\d+")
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


def test_models_and_config_are_mounted_read_only() -> None:
    """
    The container can read the model files and config but not change them.

    :returns: Nothing. Passes when both volumes end in `:ro`.
    :rtype: None
    """
    volumes = llama_swap_service()["volumes"]
    assert "${MODELS_DIR}:/models:ro" in volumes
    assert "./llama-swap.yaml:/app/config.yaml:ro" in volumes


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


def test_the_moe_model_keeps_experts_in_system_ram() -> None:
    """
    `code-moe` offloads some experts to the CPU with `--n-cpu-moe`.

    The number is a starting point to tune with `crisol bench`; the test
    only requires that the flag is there with an integer.

    :returns: Nothing. Passes when `code-moe` has `--n-cpu-moe <int>`.
    :rtype: None
    """
    assert re.search(r"--n-cpu-moe \d+", model_commands()["code-moe"])


def test_the_dense_model_does_not_offload_experts() -> None:
    """
    `chat-dense` stays fully in VRAM, so it has no `--n-cpu-moe`.

    :returns: Nothing. Passes when the flag is absent from its command.
    :rtype: None
    """
    assert "--n-cpu-moe" not in model_commands()["chat-dense"]


def test_default_model_from_settings_exists_in_the_runtime_config() -> None:
    """
    The alias the app uses by default is a model the server can load.

    Keeps `Settings.default_model` and `llama-swap.yaml` from drifting apart.

    :returns: Nothing. Passes when the default alias is a model name.
    :rtype: None
    """
    assert Settings().default_model in model_commands()


@pytest.mark.parametrize("name", ["compose.yaml", "llama-swap.yaml"])
def test_runtime_yaml_files_parse(name: str) -> None:
    """
    Both files are valid YAML mappings.

    :param str name: The file name, supplied by the parametrize table.
    :returns: Nothing. Passes when the file parses to a mapping.
    :rtype: None
    """
    assert isinstance(read_yaml(name), dict)
