"""User settings: a YAML file overridden by CRISOL_* environment variables.

Precedence, highest first: environment variables, the YAML file, defaults.
This module is the only place that reads configuration; every other layer
receives a `Settings` object from `bootstrap`.

The file is ordered constants, classes, then functions.
"""

import os
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    Field,
    SecretStr,
    ValidationError,
    field_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

from crisol.config.hub_url import require_https
from crisol.domain.errors import ConfigError
from crisol.domain.hardware import Backend
from crisol.domain.routing import AUTO
from crisol.yaml_file import read_yaml_file


class Settings(BaseSettings):
    """
    Everything a user can configure. Frozen: it never changes at runtime.

    :ivar str provider: Which `LLMProvider` bootstrap builds: "fake" or
        "openai_compat".
    :ivar str runtime: Which `ModelRuntime` bootstrap builds: "fake" or
        "llamaswap".
    :ivar str hardware: Which `HardwareDetector` bootstrap builds: "fake"
        (sees no GPU) or "nvidia-smi".
    :ivar Backend backend: Which hardware the llama-swap runtime targets:
        "cuda" (NVIDIA GPU, the default) or "cpu" (an explicit opt-in, no
        GPU needed). It does not change the default provider.
    :ivar str registry: Which `ModelRegistry` bootstrap builds: "fake" (one
        model that covers every role, named by `default_model`) or "yaml"
        (the models in `models_file`).
    :ivar Path models_file: The YAML file `registry: yaml` reads. A leading
        `~` means the home directory. Relative paths are relative to where
        crisol runs.
    :ivar Path llama_swap_config: The llama-swap YAML file that `doctor`
        reads for the ttl policy. Relative paths are relative to where
        crisol runs.
    :ivar Path bench_prompts: The YAML file with the fixed prompts that
        `bench` runs. Relative paths are relative to where crisol runs.
    :ivar Path bench_csv: The CSV file `bench` appends its results to. A
        leading `~` means the home directory.
    :ivar Path eval_csv: The CSV file `bench eval` appends its results to,
        separate from `bench_csv`. A leading `~` means the home directory.
    :ivar Path tune_dir: The folder `crisol tune` keeps its results in, one
        folder per experiment (`runs.csv`, `samples.csv`, `confirm.json`,
        `applied.csv`). A leading `~` means the home directory.
    :ivar Path perf_dir: The folder `crisol perf` keeps `perf.csv` and
        `profile.csv` in. A leading `~` means the home directory.
    :ivar str model_download: Which `ModelStore` bootstrap builds: "http"
        (plain HTTP, the default), "hub" (`huggingface_hub`, needs `pip
        install 'crisol-ai[hf]'`) or "fake" (in memory, for tests). The
        choice is explicit: there is no fallback from one to another.
    :ivar str model_provider: Where `crisol model pull` downloads from:
        "huggingface" (the default) or "modelscope" (ADR-0043). `model pull
        --provider` overrides it for one pull. There is no automatic
        fallback from one to the other.
    :ivar str | None hf_base_url: The URL of a Hugging Face compatible hub
        for the "http" downloader, for example `https://hf-mirror.com`.
        None means `https://huggingface.co`. It must be https (http only
        for localhost, 127.0.0.1 or ::1), and the `HF_TOKEN` is sent only
        when its host is huggingface.co or a subdomain.
    :ivar Path models_dir: Where downloaded GGUF files live. A leading `~`
        means the home directory.
    :ivar SecretStr | None hf_token: Hugging Face token for gated
        repositories, read from the `HF_TOKEN` environment variable only.
        Never shown in repr or str, never logged.
    :ivar str base_url: Root URL of the OpenAI-compatible server (llama-swap).
    :ivar str default_model: Registry alias used when none is requested.
    :ivar bool think: False turns the model's thinking off for `chat` and
        `bench`. True leaves it to the server (a model that thinks, thinks).
    """

    model_config = SettingsConfigDict(
        env_prefix="CRISOL_",
        extra="forbid",
        frozen=True,
    )

    provider: Literal["fake", "openai_compat"] = "fake"
    runtime: Literal["fake", "llamaswap"] = "fake"
    hardware: Literal["fake", "nvidia-smi"] = "fake"
    backend: Backend = "cuda"
    registry: Literal["fake", "yaml"] = "fake"
    models_file: Path = Path("config/models.yaml")
    llama_swap_config: Path = Path("deploy/runtime/llama-swap.yaml")
    bench_prompts: Path = Path("config/bench/prompts.yaml")
    bench_csv: Path = Field(
        default=Path("~/.local/share/crisol/bench.csv"),
        validate_default=True,
    )
    eval_csv: Path = Field(
        default=Path("~/.local/share/crisol/eval.csv"),
        validate_default=True,
    )
    tune_dir: Path = Field(
        default=Path("~/.local/share/crisol/tune"),
        validate_default=True,
    )
    perf_dir: Path = Field(
        default=Path("~/.local/share/crisol/perf"),
        validate_default=True,
    )
    model_download: Literal["http", "hub", "fake"] = "http"
    model_provider: Literal["huggingface", "modelscope"] = "huggingface"
    hf_base_url: str | None = None
    models_dir: Path = Field(
        default=Path("~/models"),
        validate_default=True,
    )
    hf_token: SecretStr | None = Field(
        default=None,
        validation_alias="HF_TOKEN",
        repr=False,
    )
    base_url: str = "http://127.0.0.1:8080/v1"
    default_model: str = "qwen3-1.7b-q8_0"
    think: bool = True

    @field_validator(
        "bench_csv",
        "eval_csv",
        "tune_dir",
        "perf_dir",
        "models_file",
        "models_dir",
    )
    @classmethod
    def expand_home(cls, value: Path) -> Path:
        """
        Replace a leading `~` with the home directory.

        :param Path value: The path as given.
        :returns: The path with the home directory expanded.
        :rtype: Path
        """
        return value.expanduser()

    @field_validator("hf_base_url")
    @classmethod
    def require_https_hub(cls, value: str | None) -> str | None:
        """
        Refuse a hub URL that is not https (http only for localhost).

        :param str | None value: The URL as given, or None.
        :returns: The same value.
        :rtype: str | None
        :raises ValueError: If the URL is not https and not loopback.
        """
        return None if value is None else require_https(value)

    @field_validator("default_model")
    @classmethod
    def reject_auto(cls, value: str) -> str:
        """
        Refuse `auto`, the router's request value, as the default model.

        :param str value: The alias as given.
        :returns: The same alias.
        :rtype: str
        :raises ValueError: If it is `auto`.
        """
        if value == AUTO:
            raise ValueError("default_model must be a model, not 'auto'")
        return value

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """
        Put the environment before the init values, and drop other sources.

        `load_settings` passes the YAML content as init values, so listing
        the environment first is what lets it win over the file.

        :param type settings_cls: The settings class being built.
        :param PydanticBaseSettingsSource init_settings: Values passed to the
            constructor (the YAML content).
        :param PydanticBaseSettingsSource env_settings: Environment variables
            that start with `CRISOL_`.
        :param PydanticBaseSettingsSource dotenv_settings: Unused.
        :param PydanticBaseSettingsSource file_secret_settings: Unused.
        :returns: The sources to read, highest priority first.
        :rtype: tuple[PydanticBaseSettingsSource, ...]
        """
        return (env_settings, init_settings)


def load_settings(path: Path | None = None) -> Settings:
    """
    Build Settings from the YAML file and the environment.

    The file is chosen in this order: the `path` argument, the
    `CRISOL_CONFIG` variable, then `default_config_path()`. A file the user
    named must exist; the default file is optional.

    :param Path | None path: Config file to read, or None to look it up.
    :returns: The validated settings.
    :rtype: Settings
    :raises ConfigError: If a named file is missing, the YAML is broken, or a
        key or value is invalid.
    """
    named = path or os.environ.get("CRISOL_CONFIG")
    chosen = Path(named) if named else default_config_path()
    if named and not chosen.is_file():
        raise ConfigError(f"{chosen}: config file not found")
    values = read_yaml_mapping(chosen) if chosen.is_file() else {}
    try:
        return Settings(**values)
    except ValidationError as error:
        raise ConfigError(
            f"invalid settings ({chosen}):\n{describe_validation_error(error)}"
        ) from error


def default_config_path() -> Path:
    """
    Return where the user's config file lives when no path is given.

    :returns: `$XDG_CONFIG_HOME/crisol/config.yaml`, or
        `~/.config/crisol/config.yaml` when that variable is unset or empty.
    :rtype: Path
    """
    xdg_home = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg_home) if xdg_home else Path.home() / ".config"
    return base / "crisol" / "config.yaml"


def read_yaml_mapping(path: Path) -> dict[str, Any]:
    """
    Read a YAML file that must hold a key/value mapping (or nothing).

    :param Path path: An existing file.
    :returns: The mapping in the file, or an empty dict for an empty file.
    :rtype: dict[str, Any]
    :raises ConfigError: If the file cannot be read, the YAML is broken or
        it is not a mapping.
    """
    content = read_yaml_file(path, ConfigError)
    if content is None:
        return {}
    if not isinstance(content, dict):
        raise ConfigError(f"{path}: expected a mapping of settings")
    return content


def describe_validation_error(error: ValidationError) -> str:
    """
    Turn a pydantic error into one line per problem, naming each field.

    :param ValidationError error: The error raised while building Settings.
    :returns: Lines such as "provider: Input should be 'fake' or ...".
    :rtype: str
    """
    lines = []
    for problem in error.errors():
        field = ".".join(str(part) for part in problem["loc"])
        lines.append(f"{field}: {problem['msg']}")
    return "\n".join(lines)
