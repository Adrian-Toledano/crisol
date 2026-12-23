"""Tests for `crisol model pin`.

A real models file in a temporary directory, and a fake store that declares
a digest in place of a provider. Nothing touches the network.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from crisol.config.settings import Settings
from crisol.domain.model_files import ModelSource
from crisol.domain.ports import ModelStore
from crisol.entrypoints.cli import model_pin as pin_module
from crisol.entrypoints.cli.main import app
from crisol.infrastructure.fakes.model_store import FakeModelStore
from tests.unit.bootstrap_support import patch_bootstrap
from tests.unit.entrypoints.cli.docker_support import forbid_docker

RUNNER = CliRunner()
MODEL_ID = "qwen3-8b-q4_k_m"
SOURCE = ModelSource("org/repo", "a.gguf")
MODELS = """\
shared:
  base: llama-server --port ${PORT}
models:
  - alias: qwen3-8b-q4_k_m
    id: qwen3-8b-q4_k_m
    file: a.gguf
    source: {repo: org/repo, file: a.gguf, revision: main}
    roles: [chat]
    context_length: 16384
  - alias: nosrc
    id: qwen3-1.7b-q8_0
    file: b.gguf
    roles: [chat]
    context_length: 4096
"""


def install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[Path, FakeModelStore, FakeModelStore]:
    """
    Write the models file and put two fake stores in place.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: The models file, the Hugging Face store and the ModelScope
        store. Each serves different bytes, so each declares its own digest.
    :rtype: tuple[Path, FakeModelStore, FakeModelStore]
    """
    models = tmp_path / "models.yaml"
    models.write_text(MODELS)
    (tmp_path / "none.yaml").write_text("{}\n")
    monkeypatch.setenv("CRISOL_CONFIG", str(tmp_path / "none.yaml"))
    monkeypatch.setenv("CRISOL_MODELS_FILE", str(models))
    monkeypatch.setenv("CRISOL_REGISTRY", "yaml")
    monkeypatch.setenv(
        "CRISOL_LLAMA_SWAP_CONFIG", str(tmp_path / "llama-swap.yaml")
    )
    patch_bootstrap(monkeypatch, "run_captured", forbid_docker)
    hugging_face = FakeModelStore()
    hugging_face.seed_remote(SOURCE, b"hugging face bytes")
    scoped = FakeModelStore()
    scoped.seed_remote(SOURCE.for_provider("modelscope"), b"scoped bytes")

    def build_store(
        settings: Settings, provider: str | None = None
    ) -> ModelStore:
        assert isinstance(settings, Settings)
        return scoped if provider == "modelscope" else hugging_face

    monkeypatch.setattr(pin_module, "build_model_store", build_store)
    return models, hugging_face, scoped


def test_pin_writes_the_declared_sha256_into_the_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The digest the provider declares is written under `source`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the file holds the digest and the output
        says to compare it with the model card.
    :rtype: None
    """
    models, hugging_face, _ = install(monkeypatch, tmp_path)
    digest = hugging_face.inspect(SOURCE).sha256
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert result.exit_code == 0, result.output
    assert digest in models.read_text()
    assert digest in result.output
    assert "compare it with the model card once; this pins it" in (
        result.output
    )
    assert f"updated {MODEL_ID} in {models}" in result.output


def test_pin_with_a_provider_reads_that_providers_digest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--provider modelscope` pins what ModelScope declares.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the file holds ModelScope's digest and
        not Hugging Face's.
    :rtype: None
    """
    models, hugging_face, scoped = install(monkeypatch, tmp_path)
    source = SOURCE.for_provider("modelscope")
    result = RUNNER.invoke(
        app, ["model", "pin", MODEL_ID, "--provider", "modelscope"]
    )
    assert result.exit_code == 0, result.output
    text = models.read_text()
    assert scoped.inspect(source).sha256 in text
    assert hugging_face.inspect(SOURCE).sha256 not in text


def test_pin_keeps_the_rest_of_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Only the source of the pinned model changes.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the other model is still in the file.
    :rtype: None
    """
    models, _, _ = install(monkeypatch, tmp_path)
    RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert "id: qwen3-1.7b-q8_0" in models.read_text()


def test_pin_of_a_model_without_a_source_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    No source, nothing to pin: exit 1 and the file is unchanged.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the message says there is no source.
    :rtype: None
    """
    models, _, _ = install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "pin", "qwen3-1.7b-q8_0"])
    assert result.exit_code == 1
    assert "no source" in result.output
    assert models.read_text() == MODELS


def test_pin_of_an_unknown_model_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    An id that is not registered names the list command.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and the message names the id.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(app, ["model", "pin", "qwen3-99b-q4_k_m"])
    assert result.exit_code == 1
    assert "unknown model" in result.output


def test_pin_with_an_unreachable_provider_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A provider that cannot be reached is a clean exit and no write.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and the file is unchanged.
    :rtype: None
    """
    models, _, _ = install(monkeypatch, tmp_path)
    monkeypatch.setattr(
        pin_module, "build_model_store", lambda *_: FakeModelStore()
    )
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert result.exit_code == 1
    assert "unreachable" in result.output
    assert models.read_text() == MODELS


def test_pin_with_an_unknown_provider_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A provider that does not exist lists the valid ones.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1 and both names are listed.
    :rtype: None
    """
    install(monkeypatch, tmp_path)
    result = RUNNER.invoke(
        app, ["model", "pin", MODEL_ID, "--provider", "nowhere"]
    )
    assert result.exit_code == 1
    assert "huggingface" in result.output
    assert "modelscope" in result.output


OTHER_PIN = "0" * 64


def pin_the_model_to(models: Path, digest: str) -> None:
    """
    Rewrite the models file so the source already pins a digest.

    :param Path models: The models file.
    :param str digest: The pin to write.
    :returns: Nothing.
    :rtype: None
    """
    old = "revision: main}"
    new = f'revision: main, sha256: "{digest}"}}'
    models.write_text(models.read_text().replace(old, new, 1))


def test_pin_refuses_to_replace_a_different_pin(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A pin that differs from the declared digest stays unless `--force`.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, both digests are shown, the
        file is unchanged and --force is named.
    :rtype: None
    """
    models, hugging_face, _ = install(monkeypatch, tmp_path)
    pin_the_model_to(models, OTHER_PIN)
    before = models.read_text()
    declared = hugging_face.inspect(SOURCE).sha256
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert result.exit_code == 1
    assert OTHER_PIN in result.output
    assert declared in result.output
    assert "use --force to replace the pin" in result.output
    assert models.read_text() == before


def test_pin_force_replaces_a_different_pin_and_says_so(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    `--force` writes the declared digest over the old pin.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when the file holds the new digest only and
        the output says the old pin was replaced.
    :rtype: None
    """
    models, hugging_face, _ = install(monkeypatch, tmp_path)
    pin_the_model_to(models, OTHER_PIN)
    declared = hugging_face.inspect(SOURCE).sha256
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID, "--force"])
    assert result.exit_code == 0, result.output
    assert declared in models.read_text()
    assert OTHER_PIN not in models.read_text()
    assert "replaced the pin" in result.output
    assert OTHER_PIN in result.output


def test_pin_with_the_same_pin_needs_no_force(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    Pinning the digest that is already pinned is not a conflict.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 0.
    :rtype: None
    """
    models, hugging_face, _ = install(monkeypatch, tmp_path)
    pin_the_model_to(models, hugging_face.inspect(SOURCE).sha256)
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert result.exit_code == 0, result.output


def test_the_pin_help_describes_force() -> None:
    """
    The help text explains what `--force` does.

    :returns: Nothing. Passes when `--force` and "differs" are in it.
    :rtype: None
    """
    result = RUNNER.invoke(app, ["model", "pin", "--help"])
    assert "--force" in result.output
    assert "differs" in " ".join(result.output.split())


def test_pin_with_a_malformed_digest_is_a_clean_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A provider that declares text that is not a digest changes nothing.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, standard error has a message,
        there is no traceback and the file is unchanged.
    :rtype: None
    """
    models, _, _ = install(monkeypatch, tmp_path)
    liar = SimpleNamespace(
        inspect=lambda _source: SimpleNamespace(sha256="not-a-digest")
    )
    monkeypatch.setattr(pin_module, "build_model_store", lambda *_: liar)
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert result.exit_code == 1
    assert result.stderr.startswith("error: ")
    assert "Traceback" not in result.output
    assert models.read_text() == MODELS


def test_pin_when_the_models_file_cannot_be_written_is_a_clean_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    A disk failure while writing the pin is a message, not a traceback.

    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :param Path tmp_path: An empty directory.
    :returns: Nothing. Passes when exit is 1, standard error names the
        failure and there is no traceback.
    :rtype: None
    """
    install(monkeypatch, tmp_path)

    def refuse(_path: Path, _text: str) -> bool:
        raise OSError("disk full")

    patch_bootstrap(monkeypatch, "write_if_changed", refuse)
    result = RUNNER.invoke(app, ["model", "pin", MODEL_ID])
    assert result.exit_code == 1
    assert "disk full" in result.stderr
    assert "Traceback" not in result.output
