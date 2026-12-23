"""Tests for Settings: YAML file plus CRISOL_* environment overrides.

Precedence, highest first: environment variables, the YAML file, defaults.
The root `conftest.py` gives each test a clean environment and a fake home
directory, so the developer's real configuration never leaks in.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest
from pydantic import ValidationError

import crisol.config
from crisol.config.settings import Settings, default_config_path, load_settings
from crisol.domain.errors import ConfigError

REPO_ROOT = Path(__file__).resolve().parents[3]
EXAMPLE_CONFIG = REPO_ROOT / "config" / "crisol.example.yaml"


@pytest.fixture(autouse=True)
def home_is_tmp_path(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """
    Make `tmp_path` the home and drop `XDG_CONFIG_HOME`, so the default
    paths these tests expect (`~/.config/...`) are the ones in effect.

    The root fixture already clears every `CRISOL_*` variable.

    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :param Path tmp_path: Pytest fixture, used as the home.
    :returns: Nothing. The home is `tmp_path` when the test starts.
    :rtype: None
    """
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))


def write_config(directory: Path, text: str) -> Path:
    """
    Write `text` to `config.yaml` inside `directory`.

    :param Path directory: An existing directory.
    :param str text: The YAML content of the file.
    :returns: The path of the file that was written.
    :rtype: Path
    """
    path = directory / "config.yaml"
    path.write_text(text)
    return path


def test_defaults_are_used_when_no_config_file_exists() -> None:
    """
    With no file at the default path, load_settings returns the defaults.

    :returns: Nothing. Passes when the result equals `Settings()` defaults.
    :rtype: None
    """
    assert load_settings() == Settings()


def test_defaults_select_the_fake_engine() -> None:
    """
    Out of the box nothing needs a running server: both engines are fakes.

    :returns: Nothing. Passes when provider and runtime default to "fake".
    :rtype: None
    """
    settings = Settings()
    assert settings.provider == "fake"
    assert settings.runtime == "fake"


def test_defaults_for_hardware_and_llama_swap_config() -> None:
    """
    Hardware is the fake and the llama-swap file is the deploy one.

    :returns: Nothing. Passes when both defaults are as documented.
    :rtype: None
    """
    settings = Settings()
    assert settings.hardware == "fake"
    assert settings.llama_swap_config == Path("deploy/runtime/llama-swap.yaml")


def test_yaml_sets_hardware_and_llama_swap_config(tmp_path: Path) -> None:
    """
    Both new keys can be set in the YAML file.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the file's values are used.
    :rtype: None
    """
    text = "hardware: nvidia-smi\nllama_swap_config: /etc/ls.yaml\n"
    settings = load_settings(write_config(tmp_path, text))
    assert settings.hardware == "nvidia-smi"
    assert settings.llama_swap_config == Path("/etc/ls.yaml")


def test_environment_sets_hardware_and_llama_swap_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    CRISOL_HARDWARE and CRISOL_LLAMA_SWAP_CONFIG override the defaults.

    :param pytest.MonkeyPatch monkeypatch: Pytest fixture for the environment.
    :returns: Nothing. Passes when the environment values are used.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_HARDWARE", "nvidia-smi")
    monkeypatch.setenv("CRISOL_LLAMA_SWAP_CONFIG", "/x/ls.yaml")
    settings = load_settings()
    assert settings.hardware == "nvidia-smi"
    assert settings.llama_swap_config == Path("/x/ls.yaml")


def test_unknown_hardware_value_is_an_error(tmp_path: Path) -> None:
    """
    Only "fake" and "nvidia-smi" are accepted, and the error names the field.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when ConfigError names `hardware`.
    :rtype: None
    """
    path = write_config(tmp_path, "hardware: rocm\n")
    with pytest.raises(ConfigError, match="hardware"):
        load_settings(path)


def test_yaml_file_overrides_defaults(tmp_path: Path) -> None:
    """
    A value in the YAML file replaces the default for that field only.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the file's value is used and the other
        fields keep their defaults.
    :rtype: None
    """
    path = write_config(tmp_path, "default_model: code-moe\n")
    settings = load_settings(path)
    assert settings.default_model == "code-moe"
    assert settings.base_url == Settings().base_url


def test_environment_overrides_the_yaml_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    An environment variable wins over the same key in the YAML file.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture for the environment.
    :returns: Nothing. Passes when the environment value is the one used.
    :rtype: None
    """
    path = write_config(tmp_path, "default_model: from-file\n")
    monkeypatch.setenv("CRISOL_DEFAULT_MODEL", "from-env")
    assert load_settings(path).default_model == "from-env"


def test_environment_alone_overrides_the_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An environment variable works even when there is no YAML file.

    :param pytest.MonkeyPatch monkeypatch: Pytest fixture for the environment.
    :returns: Nothing. Passes when the environment value is used.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_BASE_URL", "http://example.test/v1")
    assert load_settings().base_url == "http://example.test/v1"


def test_empty_yaml_file_gives_the_defaults(tmp_path: Path) -> None:
    """
    A file with no content is valid and changes nothing.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the result equals the defaults.
    :rtype: None
    """
    path = write_config(tmp_path, "")
    assert load_settings(path) == Settings()


def test_explicit_path_that_does_not_exist_is_an_error(
    tmp_path: Path,
) -> None:
    """
    A path the user named must exist, unlike the optional default path.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when ConfigError names the missing file.
    :rtype: None
    """
    missing = tmp_path / "nope.yaml"
    with pytest.raises(ConfigError, match=r"nope\.yaml"):
        load_settings(missing)


def test_unknown_key_is_an_error_that_names_it(tmp_path: Path) -> None:
    """
    A misspelled key must not be silently ignored.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when ConfigError names the unknown key.
    :rtype: None
    """
    path = write_config(tmp_path, "defualt_model: x\n")
    with pytest.raises(ConfigError, match="defualt_model"):
        load_settings(path)


def test_invalid_value_is_an_error_that_names_the_field(
    tmp_path: Path,
) -> None:
    """
    A value outside the allowed set is refused, naming the field.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when ConfigError names the `provider` field.
    :rtype: None
    """
    path = write_config(tmp_path, "provider: banana\n")
    with pytest.raises(ConfigError, match="provider"):
        load_settings(path)


def test_invalid_environment_value_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    The same validation applies to values that come from the environment.

    :param pytest.MonkeyPatch monkeypatch: Pytest fixture for the environment.
    :returns: Nothing. Passes when ConfigError names the `runtime` field.
    :rtype: None
    """
    monkeypatch.setenv("CRISOL_RUNTIME", "banana")
    with pytest.raises(ConfigError, match="runtime"):
        load_settings()


@pytest.mark.parametrize(
    "text",
    ["provider: [unclosed\n", "- just\n- a list\n", "42\n"],
    ids=["broken-yaml", "list-at-top-level", "scalar-at-top-level"],
)
def test_file_that_is_not_a_yaml_mapping_is_an_error(
    tmp_path: Path, text: str
) -> None:
    """
    Broken YAML, or YAML that is not a key/value mapping, is refused.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param str text: The file content, supplied by the parametrize table.
    :returns: Nothing. Passes when ConfigError is raised and names the file.
    :rtype: None
    """
    path = write_config(tmp_path, text)
    with pytest.raises(ConfigError, match=r"config\.yaml"):
        load_settings(path)


def test_file_that_cannot_be_decoded_is_a_config_error(
    tmp_path: Path,
) -> None:
    """
    A config file that is not UTF-8 is a ConfigError, not a crash.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when ConfigError says the file cannot be read.
    :rtype: None
    """
    path = tmp_path / "config.yaml"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ConfigError, match=r"config\.yaml: cannot read"):
        load_settings(path)


def test_crisol_config_variable_selects_the_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    CRISOL_CONFIG points load_settings at a file when no path is passed.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture for the environment.
    :returns: Nothing. Passes when the value comes from that file.
    :rtype: None
    """
    path = write_config(tmp_path, "default_model: chosen\n")
    monkeypatch.setenv("CRISOL_CONFIG", str(path))
    assert load_settings().default_model == "chosen"


def test_default_path_lives_under_home_dot_config(tmp_path: Path) -> None:
    """
    Without XDG_CONFIG_HOME the file is ~/.config/crisol/config.yaml.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :returns: Nothing. Passes when the path is the expected one.
    :rtype: None
    """
    expected = tmp_path / ".config" / "crisol" / "config.yaml"
    assert default_config_path() == expected


def test_default_path_follows_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    XDG_CONFIG_HOME, when set, replaces ~/.config.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture for the environment.
    :returns: Nothing. Passes when the path is under XDG_CONFIG_HOME.
    :rtype: None
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    expected = tmp_path / "xdg" / "crisol" / "config.yaml"
    assert default_config_path() == expected


def test_default_path_file_is_read_when_it_exists(tmp_path: Path) -> None:
    """
    A file at the default path is used with no argument and no variable.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :returns: Nothing. Passes when the file's value is used.
    :rtype: None
    """
    directory = tmp_path / ".config" / "crisol"
    directory.mkdir(parents=True)
    write_config(directory, "default_model: from-home\n")
    assert load_settings().default_model == "from-home"


def test_settings_cannot_be_modified_after_creation() -> None:
    """
    Settings are frozen, so nothing changes configuration at runtime.

    :returns: Nothing. Passes when assigning a field raises.
    :rtype: None
    """
    settings = Settings()
    with pytest.raises(ValueError, match="frozen"):
        settings.provider = "fake"


def test_example_config_loads_and_matches_the_defaults() -> None:
    """
    crisol.example.yaml is valid and shows exactly the default values.

    The example is what users copy, so it must not drift from the code.

    :returns: Nothing. Passes when loading the file equals the defaults.
    :rtype: None
    """
    assert load_settings(EXAMPLE_CONFIG) == Settings()


def test_bench_settings_have_defaults_under_the_home_directory(
    tmp_path: Path,
) -> None:
    """
    The bench CSV defaults to ~/.local/share/crisol/bench.csv and the
    prompts to the repo file.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :returns: Nothing. Passes when both defaults are as in the plan.
    :rtype: None
    """
    settings = Settings()
    assert settings.bench_csv == tmp_path / ".local/share/crisol/bench.csv"
    assert settings.bench_prompts == Path("config/bench/prompts.yaml")


def test_bench_csv_expands_a_home_prefix_from_yaml_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `~` in the bench CSV path means the home directory, from the file and
    from the environment.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when both sources give an expanded path.
    :rtype: None
    """
    path = write_config(tmp_path, "bench_csv: ~/from-file.csv\n")
    assert load_settings(path).bench_csv == tmp_path / "from-file.csv"
    monkeypatch.setenv("CRISOL_BENCH_CSV", "~/from-env.csv")
    assert load_settings(path).bench_csv == tmp_path / "from-env.csv"


def test_eval_csv_defaults_next_to_the_bench_csv(tmp_path: Path) -> None:
    """
    The eval CSV defaults to ~/.local/share/crisol/eval.csv.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :returns: Nothing. Passes when the default is next to bench.csv.
    :rtype: None
    """
    settings = Settings()
    assert settings.eval_csv == tmp_path / ".local/share/crisol/eval.csv"
    assert settings.eval_csv.parent == settings.bench_csv.parent


def test_eval_csv_expands_a_home_prefix_from_yaml_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `~` in the eval CSV path means the home directory, from the file and
    from the environment.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when both sources give an expanded path.
    :rtype: None
    """
    path = write_config(tmp_path, "eval_csv: ~/from-file.csv\n")
    assert load_settings(path).eval_csv == tmp_path / "from-file.csv"
    monkeypatch.setenv("CRISOL_EVAL_CSV", "~/from-env.csv")
    assert load_settings(path).eval_csv == tmp_path / "from-env.csv"


def test_config_package_exports_the_public_names() -> None:
    """
    The config package re-exports what other layers need.

    :returns: Nothing. Passes when each name is in `__all__` and importable.
    :rtype: None
    """
    for name in ("Settings", "load_settings"):
        assert name in crisol.config.__all__
        assert hasattr(crisol.config, name)


def test_thinking_is_on_by_default_and_can_be_turned_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `think` defaults to True; the YAML file and CRISOL_THINK can turn it off,
    and the environment wins over the file.

    :param Path tmp_path: A fresh directory for the config file.
    :param pytest.MonkeyPatch monkeypatch: Used to set the variable.
    :returns: Nothing. Passes when each source gives the expected value.
    :rtype: None
    """
    assert load_settings().think is True
    path = write_config(tmp_path, "think: false\n")
    assert load_settings(path).think is False
    monkeypatch.setenv("CRISOL_THINK", "true")
    assert load_settings(path).think is True


def test_registry_settings_default_to_the_fake_and_the_repo_file() -> None:
    """
    The registry is the fake until the user asks for the yaml one, and the
    models file is `config/models.yaml`.

    :returns: Nothing. Passes when both defaults are as documented.
    :rtype: None
    """
    settings = Settings()
    assert settings.registry == "fake"
    assert settings.models_file == Path("config/models.yaml")


def test_registry_rejects_an_unknown_value() -> None:
    """
    Only "fake" and "yaml" are registry choices, and the field is named.

    :returns: Nothing. Passes when ValidationError names `registry`.
    :rtype: None
    """
    with pytest.raises(ValidationError, match="registry"):
        Settings(registry="sql")  # type: ignore[arg-type]


def test_models_file_expands_a_home_prefix_from_yaml_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `~` in the models file path means the home directory, from the file and
    from the environment.

    :param Path tmp_path: Pytest fixture, used as HOME by the autouse fixture.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when both sources give an expanded path.
    :rtype: None
    """
    path = write_config(tmp_path, "models_file: ~/from-file.yaml\n")
    assert load_settings(path).models_file == tmp_path / "from-file.yaml"
    monkeypatch.setenv("CRISOL_MODELS_FILE", "~/from-env.yaml")
    assert load_settings(path).models_file == tmp_path / "from-env.yaml"


def test_model_download_defaults_to_http_in_the_models_directory() -> None:
    """
    The downloader is plain HTTP and models live in `~/models`.

    :returns: Nothing. Passes when both defaults are as documented.
    :rtype: None
    """
    settings = Settings()
    assert settings.model_download == "http"
    assert settings.models_dir == Path.home() / "models"


def test_model_download_rejects_an_unknown_value_and_lists_valid_ones(
    tmp_path: Path,
) -> None:
    """
    An unknown downloader is a ConfigError that names the field and lists
    every valid value.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the message has the field and the values.
    :rtype: None
    """
    path = write_config(tmp_path, "model_download: ftp\n")
    with pytest.raises(ConfigError) as caught:
        load_settings(path)
    message = str(caught.value)
    assert "model_download" in message
    for valid in ("http", "hub", "fake"):
        assert valid in message


def test_model_download_and_models_dir_come_from_yaml_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The environment wins over the file, and `~` in the models directory is
    the home directory.

    :param Path tmp_path: Pytest fixture, used as HOME.
    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when file and environment values are read.
    :rtype: None
    """
    path = write_config(
        tmp_path, "model_download: hub\nmodels_dir: ~/from-file\n"
    )
    from_file = load_settings(path)
    assert from_file.model_download == "hub"
    assert from_file.models_dir == tmp_path / "from-file"
    monkeypatch.setenv("CRISOL_MODEL_DOWNLOAD", "fake")
    monkeypatch.setenv("CRISOL_MODELS_DIR", "~/from-env")
    from_env = load_settings(path)
    assert from_env.model_download == "fake"
    assert from_env.models_dir == tmp_path / "from-env"


def test_hf_token_is_read_from_the_environment_and_never_shown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    `HF_TOKEN` is kept as a secret: absent by default, readable only on
    purpose, and missing from repr and str.

    :param pytest.MonkeyPatch monkeypatch: Pytest fixture.
    :returns: Nothing. Passes when the token is usable but never printed.
    :rtype: None
    """
    monkeypatch.delenv("HF_TOKEN", raising=False)
    assert Settings().hf_token is None
    monkeypatch.setenv("HF_TOKEN", "hf_secret_value")
    settings = load_settings()
    assert settings.hf_token is not None
    assert settings.hf_token.get_secret_value() == "hf_secret_value"
    assert "hf_secret_value" not in repr(settings)
    assert "hf_secret_value" not in str(settings)


def test_tune_dir_defaults_under_the_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The tune results folder defaults to ~/.local/share/crisol/tune and a
    leading `~` is expanded.

    :param Path tmp_path: A scratch folder used as the home.
    :param pytest.MonkeyPatch monkeypatch: Sets the home.
    :returns: Nothing. Passes when the default and a `~` value expand.
    :rtype: None
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    assert Settings().tune_dir == tmp_path / ".local/share/crisol/tune"
    assert Settings(tune_dir=Path("~/t")).tune_dir == tmp_path / "t"


def test_perf_dir_defaults_under_the_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The perf results folder defaults to ~/.local/share/crisol/perf, a
    leading `~` is expanded and the environment overrides it.

    :param Path tmp_path: A scratch folder used as the home.
    :param pytest.MonkeyPatch monkeypatch: Sets the home and the variable.
    :returns: Nothing. Passes when the default, a `~` value and the
        `CRISOL_PERF_DIR` variable give the expected folders.
    :rtype: None
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    assert Settings().perf_dir == tmp_path / ".local/share/crisol/perf"
    assert Settings(perf_dir=Path("~/p")).perf_dir == tmp_path / "p"
    monkeypatch.setenv("CRISOL_PERF_DIR", str(tmp_path / "elsewhere"))
    assert Settings().perf_dir == tmp_path / "elsewhere"


def test_default_model_auto_is_rejected_with_a_clear_message(
    tmp_path: Path,
) -> None:
    """
    `auto` is the router's request value, not a model, so it cannot be
    the default model.

    :param Path tmp_path: A scratch folder for the config file.
    :returns: Nothing. Passes when loading raises ConfigError that names
        `default_model` and `auto`.
    :rtype: None
    """
    path = write_config(tmp_path, "default_model: auto\n")
    with pytest.raises(ConfigError, match=r"default_model.*auto"):
        load_settings(path)


def test_backend_defaults_to_cuda_and_accepts_cpu(tmp_path: Path) -> None:
    """
    The backend is `cuda` unless the file says `cpu`.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the default is cuda and the file wins.
    :rtype: None
    """
    assert Settings().backend == "cuda"
    path = write_config(tmp_path, "backend: cpu\n")
    assert load_settings(path).backend == "cpu"


def test_backend_rejects_an_unknown_value_and_names_the_field(
    tmp_path: Path,
) -> None:
    """
    An unknown backend is a ConfigError that names the field and lists the
    valid values.

    :param Path tmp_path: Pytest fixture, a fresh empty directory.
    :returns: Nothing. Passes when the message has the field and values.
    :rtype: None
    """
    path = write_config(tmp_path, "backend: vulkan\n")
    with pytest.raises(ConfigError) as caught:
        load_settings(path)
    message = str(caught.value)
    assert "backend" in message
    for valid in ("cuda", "cpu"):
        assert valid in message


def test_the_provider_defaults_to_hugging_face_with_no_mirror_url() -> None:
    """
    No setting means Hugging Face and its own URL.

    :returns: Nothing. Passes when both defaults are as documented.
    :rtype: None
    """
    settings = Settings()
    assert settings.model_provider == "huggingface"
    assert settings.hf_base_url is None


def test_the_provider_and_the_base_url_come_from_yaml_and_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    `model_provider` and `hf_base_url` are read from the file and `CRISOL_`.

    :param Path tmp_path: An empty directory.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the file sets them and the environment
        wins.
    :rtype: None
    """
    path = write_config(
        tmp_path,
        "model_provider: modelscope\nhf_base_url: https://hf-mirror.com\n",
    )
    settings = load_settings(path)
    assert settings.model_provider == "modelscope"
    assert settings.hf_base_url == "https://hf-mirror.com"
    monkeypatch.setenv("CRISOL_MODEL_PROVIDER", "huggingface")
    assert load_settings(path).model_provider == "huggingface"


def test_an_unknown_provider_is_rejected_and_valid_ones_are_listed(
    tmp_path: Path,
) -> None:
    """
    A provider that does not exist is a config error naming the choices.

    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the message names the setting and both
        valid values.
    :rtype: None
    """
    path = write_config(tmp_path, "model_provider: nowhere\n")
    with pytest.raises(ConfigError) as raised:
        load_settings(path)
    message = str(raised.value)
    assert "model_provider" in message
    assert "huggingface" in message
    assert "modelscope" in message


@pytest.mark.parametrize(
    "url",
    [
        "http://hf-mirror.test",
        "ftp://hf-mirror.test",
        "hf-mirror.test",
        "https://",
    ],
)
def test_a_base_url_that_is_not_https_is_a_config_error(
    tmp_path: Path, url: str
) -> None:
    """
    `hf_base_url` must be https, so a token and a download never travel clear.

    :param Path tmp_path: An empty directory.
    :param str url: A URL that is not https, or has no host.
    :returns: Nothing. Passes when loading raises ConfigError naming the
        setting and https.
    :rtype: None
    """
    path = write_config(tmp_path, f"hf_base_url: {url}\n")
    with pytest.raises(ConfigError) as raised:
        load_settings(path)
    message = str(raised.value)
    assert "hf_base_url" in message
    assert "https" in message


@pytest.mark.parametrize(
    "url",
    [
        "https://huggingface.co:bad",
        "https://hf-mirror.test:99999",
        "http://localhost:x",
    ],
)
def test_a_base_url_with_an_invalid_port_is_a_config_error(
    tmp_path: Path, url: str
) -> None:
    """
    A port that is not a number is refused at load time, not by httpx.

    :param Path tmp_path: An empty directory.
    :param str url: A URL whose port is not valid.
    :returns: Nothing. Passes when loading raises ConfigError naming the
        setting and the port.
    :rtype: None
    """
    path = write_config(tmp_path, f"hf_base_url: {url}\n")
    with pytest.raises(ConfigError) as raised:
        load_settings(path)
    message = str(raised.value)
    assert "hf_base_url" in message
    assert "port" in message


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000",
        "http://127.0.0.1:8000/",
        "http://[::1]:8000",
        "https://hf-mirror.test",
        "https://huggingface.co",
    ],
)
def test_https_and_loopback_http_base_urls_are_accepted(
    tmp_path: Path, url: str
) -> None:
    """
    An https URL, or http to the same machine, is a valid `hf_base_url`.

    :param Path tmp_path: An empty directory.
    :param str url: A valid URL.
    :returns: Nothing. Passes when the value is kept as written.
    :rtype: None
    """
    path = write_config(tmp_path, f"hf_base_url: {url}\n")
    assert load_settings(path).hf_base_url == url
