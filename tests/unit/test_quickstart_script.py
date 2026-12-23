"""Tests for quickstart.sh, run in a sandbox (no real HOME, GPU or Docker).

The file is ordered constants, functions, tests.
"""

import hashlib
from pathlib import Path

import pytest

from tests.unit.script_support import (
    STUB_BYTES,
    Sandbox,
    make_sandbox,
    run_script,
)

MODEL_NAME = "Qwen3-1.7B-Q8_0.gguf"
STUB_SHA = hashlib.sha256(STUB_BYTES.encode()).hexdigest()
SHA_ENV = {"CRISOL_MODEL_SHA256": STUB_SHA}
ENV_LINES = (
    'MODELS_DIR="{home}/mm"',
    "MODELS_DIR='{home}/mm'",
    "MODELS_DIR={home}/mm   # where the files live",
    'MODELS_DIR="{home}/mm"  # quoted, then a comment',
    "MODELS_DIR=~/mm",
)
UI_URL = "http://127.0.0.1:3001"
IMAGE_TAGS = "LLAMA_SWAP_TAG=v1-test\nOPEN_WEBUI_TAG=v2-test\n"
REAL_CONFIG = "provider: openai_compat\nruntime: llamaswap\n"


def ready_box(
    tmp_path: Path,
    *,
    with_model: bool,
    curl_ok: bool = True,
    images_present: bool = True,
) -> Sandbox:
    """
    Build a sandbox with GPU, Docker and real-server settings.

    :param Path tmp_path: the pytest temporary folder.
    :param bool with_model: whether the default GGUF already exists.
    :param bool curl_ok: whether the curl stub succeeds.
    :param bool images_present: whether the two images exist locally.
    :returns: the sandbox.
    :rtype: Sandbox
    """
    box = make_sandbox(
        tmp_path,
        gpu=True,
        docker=True,
        curl_ok=curl_ok,
        images_present=images_present,
    )
    config = box.home / ".config/crisol/config.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(REAL_CONFIG)
    models = box.home / "models"
    models.mkdir()
    write_env(box, f"MODELS_DIR={models}\n{IMAGE_TAGS}")
    if with_model:
        (models / MODEL_NAME).write_text("x")
    return box


def write_env(box: Sandbox, text: str) -> None:
    """
    Write deploy/runtime/.env in the sandbox.

    :param Sandbox box: the sandbox.
    :param str text: the file content.
    :returns: nothing.
    :rtype: None
    """
    (box.root / "deploy/runtime/.env").write_text(text)


def uv_calls(box: Sandbox) -> list[str]:
    """
    Keep the recorded calls that start with uv.

    :param Sandbox box: the sandbox.
    :returns: the uv call lines.
    :rtype: list[str]
    """
    return [call for call in box.calls() if call.startswith("uv ")]


def test_quickstart_falls_back_to_fake_without_gpu(tmp_path: Path) -> None:
    """
    Check no GPU gives a plain message and a fake-provider chat only.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the fake chat ran and nothing else did.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=False, docker=True)
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 0, done.stderr
    assert "Real server not available" in done.stdout
    assert uv_calls(box) == ["uv run crisol chat hello --provider fake"]


def test_quickstart_falls_back_without_docker(tmp_path: Path) -> None:
    """
    Check a missing Docker compose also gives the fake chat.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the fake chat and no docker start.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=False)
    run_script(box, "quickstart.sh")
    assert "uv run crisol chat hello --provider fake" in box.calls()
    assert not any("up -d" in call for call in box.calls())


def test_quickstart_falls_back_when_settings_are_fake(
    tmp_path: Path,
) -> None:
    """
    Check GPU and Docker without real-server settings still fall back.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the message names the settings file.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=True, docker=True)
    done = run_script(box, "quickstart.sh")
    assert "run ./install.sh" in done.stdout
    assert "uv run crisol chat hello --provider fake" in box.calls()


def test_quickstart_hints_install_when_env_is_missing(
    tmp_path: Path,
) -> None:
    """
    Check a missing .env gives a hint and the fake chat, no compose call.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, the ./install.sh hint, no compose.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    (box.root / "deploy/runtime/.env").unlink()
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 0, done.stderr
    assert "./install.sh" in done.stdout
    assert "uv run crisol chat hello --provider fake" in box.calls()
    assert not any(
        call.startswith("docker compose -f") for call in box.calls()
    )


def test_quickstart_falls_back_when_runtime_is_fake(tmp_path: Path) -> None:
    """
    Check provider openai_compat with another runtime still falls back.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the fake chat and no server start.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    config = box.home / ".config/crisol/config.yaml"
    config.write_text("provider: openai_compat\nruntime: fake\n")
    run_script(box, "quickstart.sh")
    assert "uv run crisol chat hello --provider fake" in box.calls()
    assert not any("up -d" in call for call in box.calls())


@pytest.mark.parametrize("line", ENV_LINES)
def test_quickstart_reads_models_dir_forms(tmp_path: Path, line: str) -> None:
    """
    Check quotes, a trailing comment and a leading ~ in MODELS_DIR work.

    :param Path tmp_path: the pytest temporary folder.
    :param str line: the .env line template.
    :returns: None; a pass means the model in that folder is found and no
        download starts.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    folder = box.home / "mm"
    folder.mkdir()
    (folder / MODEL_NAME).write_text("x")
    write_env(box, line.format(home=box.home) + "\n")
    done = run_script(box, "quickstart.sh")
    assert f"Model found: {folder}/{MODEL_NAME}" in done.stdout
    assert not any(call.startswith("curl -fL") for call in box.calls())


def test_quickstart_runs_the_real_path_when_model_exists(
    tmp_path: Path,
) -> None:
    """
    Check the server start, the doctor and the chat run in order.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the server start, doctor and chat ran in that
        order, and no download.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    done = run_script(box, "quickstart.sh")
    acting = ("uv ", "docker compose -f", "curl")
    order = [call for call in box.calls() if call.startswith(acting)]
    assert done.returncode == 0, done.stderr
    assert order == [
        "docker compose -f deploy/runtime/compose.yaml up -d",
        f"curl -fs -m 2 {UI_URL}",
        "uv run crisol doctor",
        "uv run crisol chat hello --no-think",
    ]


def test_quickstart_without_a_terminal_aborts_before_download(
    tmp_path: Path,
) -> None:
    """
    Check a missing model with no terminal and no --yes downloads nothing.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 1, the size is shown, no curl call.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 1
    assert "about 1.8 GB" in done.stdout
    assert "llama-swap" in done.stdout
    assert "Open WebUI" in done.stdout
    assert "docker compose up -d" in done.stdout
    assert not any(call.startswith("curl -fL") for call in box.calls())


def test_quickstart_yes_downloads_without_asking(tmp_path: Path) -> None:
    """
    Check --yes downloads to a .part file, verifies it and moves it in.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, one curl call with -f and the
        .part path, and the final model file with no .part left.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh", "--yes", extra_env=SHA_ENV)
    final = box.home / "models" / MODEL_NAME
    downloads = [call for call in box.calls() if call.startswith("curl -fL")]
    assert done.returncode == 0, done.stderr
    assert len(downloads) == 1
    assert " -fL " in downloads[0] or " -f " in downloads[0]
    assert f"-o {final}.part" in downloads[0]
    assert "--proto =https --proto-redir =https" in downloads[0]
    assert final.read_text() == STUB_BYTES
    assert not Path(f"{final}.part").exists()


def test_quickstart_bad_sha_leaves_no_model_file(tmp_path: Path) -> None:
    """
    Check a checksum mismatch removes the .part and keeps no model file.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 1, a clear message, no files.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh", "--yes")
    final = box.home / "models" / MODEL_NAME
    assert done.returncode == 1
    assert "corrupt" in done.stderr
    assert not final.exists()
    assert not Path(f"{final}.part").exists()


def test_quickstart_failed_curl_leaves_no_model_file(tmp_path: Path) -> None:
    """
    Check a failed download exits 1 and never creates the model file.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 1, a message, no model file and no
        server start.
    :rtype: None
    """
    box_fail = ready_box(tmp_path, with_model=False, curl_ok=False)
    done = run_script(box_fail, "quickstart.sh", "--yes", extra_env=SHA_ENV)
    final = box_fail.home / "models" / MODEL_NAME
    assert done.returncode == 1
    assert "download failed" in done.stderr
    assert not final.exists()
    assert not any("up -d" in call for call in box_fail.calls())


def test_quickstart_existing_model_skips_the_check(tmp_path: Path) -> None:
    """
    Check a model the user already has is not checked against the hash.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0 although the hash does not match.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 0, done.stderr
    assert "corrupt" not in done.stderr


def test_quickstart_goes_on_when_the_ui_never_answers(
    tmp_path: Path,
) -> None:
    """
    Check a UI that never answers ends the wait and doctor still runs.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means a bounded wait, a notice, then doctor.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True, curl_ok=False)
    done = run_script(
        box,
        "quickstart.sh",
        extra_env={"CRISOL_WAIT_SECONDS": "1"},
    )
    assert done.returncode == 0, done.stderr
    assert "did not answer" in done.stdout
    assert "uv run crisol doctor" in box.calls()


def test_quickstart_dry_run_does_not_wait(tmp_path: Path) -> None:
    """
    Check --dry-run only names the wait and never calls curl for it.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means a dry-run line and no curl call.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    done = run_script(box, "quickstart.sh", "--dry-run")
    assert f"[dry-run] wait for {UI_URL}" in done.stdout
    assert not any(call.startswith("curl") for call in box.calls())


def test_quickstart_dry_run_prints_commands_only(tmp_path: Path) -> None:
    """
    Check --dry-run prints the commands and runs none of them.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means dry-run lines and no stub calls.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh", "--yes", "--dry-run")
    assert "[dry-run] uv run crisol doctor" in done.stdout
    assert not any(call.startswith(("uv", "curl")) for call in box.calls())


def test_quickstart_dry_run_never_prompts_or_blocks(tmp_path: Path) -> None:
    """
    Check --dry-run alone, with no terminal, prints the plan and exits 0.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, the planned download and no calls.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(box, "quickstart.sh", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert "Would ask" in done.stdout
    assert "[dry-run] curl" in done.stdout
    assert "[dry-run] docker compose" in done.stdout
    acting = ("uv", "curl", "docker compose -f")
    assert not any(call.startswith(acting) for call in box.calls())


def test_quickstart_stops_early_without_uv(tmp_path: Path) -> None:
    """
    Check a missing uv gives a clear message before anything runs.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 1, the uv message, no other calls.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    (box.bin / "uv").unlink()
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 1
    assert "uv is not installed" in done.stderr
    assert not any("up -d" in call for call in box.calls())


def test_quickstart_never_calls_sudo_on_the_real_path(
    tmp_path: Path,
) -> None:
    """
    Check sudo is never invoked while downloading and starting.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no sudo line in the stub log.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    run_script(box, "quickstart.sh", "--yes", extra_env=SHA_ENV)
    assert not any(call.startswith("sudo") for call in box.calls())


def test_quickstart_never_calls_sudo_on_the_fallback(tmp_path: Path) -> None:
    """
    Check sudo is never invoked on the fake-provider fallback.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means no sudo line in the stub log.
    :rtype: None
    """
    box = make_sandbox(tmp_path, gpu=False, docker=False)
    run_script(box, "quickstart.sh")
    assert not any(call.startswith("sudo") for call in box.calls())


def test_quickstart_help_prints_usage_and_runs_nothing(
    tmp_path: Path,
) -> None:
    """
    Check --help prints the usage lines and exits 0 without any call.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, a Usage block, no stub calls.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    done = run_script(box, "quickstart.sh", "--help")
    assert done.returncode == 0
    assert "Usage:" in done.stdout
    assert "--dry-run" in done.stdout
    assert box.calls() == []


def test_quickstart_existing_model_missing_images_asks_first(
    tmp_path: Path,
) -> None:
    """
    Check missing images with the model present ask before the pull.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 1, the notice is shown, the images were
        looked up with the .env tags and the server was not started.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True, images_present=False)
    done = run_script(box, "quickstart.sh")
    inspected = [c for c in box.calls() if "image inspect" in c]
    assert done.returncode == 1
    assert "Open WebUI" in done.stdout
    assert "several GB" in done.stdout
    assert any("llama-swap:v1-test" in c for c in inspected)
    assert any("open-webui:v2-test" in c for c in inspected)
    assert not any("up -d" in call for call in box.calls())


def test_quickstart_existing_model_missing_images_yes_goes_on(
    tmp_path: Path,
) -> None:
    """
    Check --yes starts the server without a question when images are missing.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0 and the server start ran.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True, images_present=False)
    done = run_script(box, "quickstart.sh", "--yes")
    assert done.returncode == 0, done.stderr
    assert any("up -d" in call for call in box.calls())


def test_quickstart_existing_model_missing_images_dry_run_never_prompts(
    tmp_path: Path,
) -> None:
    """
    Check --dry-run with missing images prints the question and exits 0.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0, "Would ask" and no server start.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True, images_present=False)
    done = run_script(box, "quickstart.sh", "--dry-run")
    assert done.returncode == 0, done.stderr
    assert "Would ask" in done.stdout
    assert not any("up -d" in call for call in box.calls())


def test_quickstart_existing_model_and_images_asks_nothing(
    tmp_path: Path,
) -> None:
    """
    Check no question and no notice when the model and images exist.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means exit 0 and no pull notice in the output.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True, images_present=True)
    done = run_script(box, "quickstart.sh")
    assert done.returncode == 0, done.stderr
    assert "several GB" not in done.stdout


def curl_url(box: Sandbox) -> str:
    """
    Give the URL of the one model download the stub recorded.

    :param Sandbox box: the sandbox.
    :returns: the last word of the curl download call.
    :rtype: str
    """
    downloads = [call for call in box.calls() if call.startswith("curl -fL")]
    assert len(downloads) == 1
    return downloads[0].split()[-1]


def test_quickstart_downloads_from_hugging_face_by_default(
    tmp_path: Path,
) -> None:
    """
    Check that without --mirror the model comes from Hugging Face.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the curl URL is the Hugging Face one.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    run_script(box, "quickstart.sh", "--yes", extra_env=SHA_ENV)
    assert curl_url(box).startswith("https://huggingface.co/")


def test_quickstart_mirror_downloads_from_modelscope(tmp_path: Path) -> None:
    """
    Check --mirror takes the same file from ModelScope, still checked
    against the pinned sha256.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the ModelScope URL for the same file, and
        a wrong hash still removes the download.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    done = run_script(
        box, "quickstart.sh", "--yes", "--mirror", extra_env=SHA_ENV
    )
    assert done.returncode == 0, done.stderr
    host = "https://modelscope.cn/models/Qwen/Qwen3-1.7B-GGUF"
    expected = f"{host}/resolve/master/{MODEL_NAME}"
    assert curl_url(box) == expected
    bad = ready_box(tmp_path / "bad", with_model=False)
    failed = run_script(bad, "quickstart.sh", "--yes", "--mirror")
    assert failed.returncode == 1
    assert "corrupt" in failed.stderr
    assert not (bad.home / "models" / MODEL_NAME).exists()


def test_quickstart_help_lists_the_mirror_flag(tmp_path: Path) -> None:
    """
    Check --help documents --mirror and says it is off by default.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means --mirror and ModelScope in the usage.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=True)
    done = run_script(box, "quickstart.sh", "--help")
    assert "--mirror" in done.stdout
    assert "ModelScope" in done.stdout


def test_quickstart_download_resumes_with_a_range(tmp_path: Path) -> None:
    """
    Check the curl call resumes a partial file with `-C -`.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the one curl call has ` -C - `.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    run_script(box, "quickstart.sh", "--yes", extra_env=SHA_ENV)
    downloads = [call for call in box.calls() if call.startswith("curl -fL")]
    assert len(downloads) == 1
    assert " -C - " in downloads[0]


def test_quickstart_curl_flags_are_pinned(tmp_path: Path) -> None:
    """
    Check the download keeps the flags that make a resume safe.

    A finished `.part` file makes curl ask for a range past the end; with
    `-f -C -` it exits 0 on the server's 416, so the checksum runs next.

    :param Path tmp_path: the pytest temporary folder.
    :returns: None; a pass means the call is exactly the expected one.
    :rtype: None
    """
    box = ready_box(tmp_path, with_model=False)
    run_script(box, "quickstart.sh", "--yes", extra_env=SHA_ENV)
    final = box.home / "models" / MODEL_NAME
    downloads = [call for call in box.calls() if call.startswith("curl -fL")]
    expected = (
        "curl -fL --proto =https --proto-redir =https -C - "
        f"-o {final}.part {curl_url(box)}"
    )
    assert downloads == [expected]
