"""Tests for the Open WebUI and image-tag doctor checks.

They run on injected functions, so no network and no files are touched.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

import pytest

from crisol.application.doctor.check import Status
from crisol.application.doctor.ui_checks import (
    ImagePinnedCheck,
    OpenWebUiReachableCheck,
)
from crisol.application.ui import UI_URL
from crisol.infrastructure.fakes import RecordingProbe

UP_HINT = "crisol ui start"
PINNED = {"LLAMA_SWAP_TAG": "v280-cuda-b13119", "OPEN_WEBUI_TAG": "v0.14.0"}


def pinned_with(**changes: str) -> dict[str, str]:
    """
    Copy the pinned tags and change some.

    :param str changes: Variable names and their new values.
    :returns: The tags.
    :rtype: dict[str, str]
    """
    return {**PINNED, **changes}


@pytest.mark.parametrize("status", [200, 204, 299])
def test_reachable_when_the_ui_answers_2xx(status: int) -> None:
    """
    Any 2xx answer is a PASS with no hint, and the UI URL is asked.

    :param int status: The HTTP status the probe returns.
    :returns: Nothing. Passes when PASS, no hint, one call to the UI URL.
    :rtype: None
    """
    probe = RecordingProbe(status)
    result = OpenWebUiReachableCheck(probe).run()
    assert result.status is Status.PASS
    assert result.fix_hint is None
    assert probe.urls == [UI_URL]


@pytest.mark.parametrize("status", [199, 300, 404, 500, 503])
def test_non_2xx_is_a_warn_naming_the_status(status: int) -> None:
    """
    A status outside 2xx is a WARN (never a FAIL) that shows the status.

    :param int status: The HTTP status the probe returns.
    :returns: Nothing. Passes when WARN, the status is in the message and
        the hint says to start the UI.
    :rtype: None
    """
    result = OpenWebUiReachableCheck(RecordingProbe(status)).run()
    assert result.status is Status.WARN
    assert str(status) in result.message
    assert result.fix_hint is not None
    assert UP_HINT in result.fix_hint


def test_no_answer_is_a_warn_that_says_to_wait_on_first_start() -> None:
    """
    No answer (down, refused or timed out) is a WARN with a patient hint.

    :returns: Nothing. Passes when WARN and the hint names the start command
        and tells the user to wait on the first start.
    :rtype: None
    """
    result = OpenWebUiReachableCheck(RecordingProbe(None)).run()
    assert result.status is Status.WARN
    assert UI_URL in result.message
    assert result.fix_hint is not None
    assert UP_HINT in result.fix_hint
    assert "wait" in result.fix_hint


def test_both_tags_pinned_is_a_pass() -> None:
    """
    Versioned tags for both images pass with no hint.

    :returns: Nothing. Passes when PASS and no hint.
    :rtype: None
    """
    result = ImagePinnedCheck(lambda: PINNED).run()
    assert result.status is Status.PASS
    assert result.fix_hint is None


@pytest.mark.parametrize(
    "tag", ["latest", "main", "cuda", "master", "dev", "nightly", ""]
)
def test_floating_open_webui_tag_is_a_warn(tag: str) -> None:
    """
    A floating or empty Open WebUI tag is a WARN naming the variable.

    :param str tag: The tag value.
    :returns: Nothing. Passes when WARN, the variable is named and the hint
        points at ADR-0015.
    :rtype: None
    """
    tags = pinned_with(OPEN_WEBUI_TAG=tag)
    result = ImagePinnedCheck(lambda: tags).run()
    assert result.status is Status.WARN
    assert "OPEN_WEBUI_TAG" in result.message
    assert "LLAMA_SWAP_TAG" not in result.message
    assert result.fix_hint is not None
    assert "ADR-0015" in result.fix_hint


def test_floating_llama_swap_tag_is_a_warn() -> None:
    """
    The llama-swap image is covered by the same check.

    :returns: Nothing. Passes when WARN names only LLAMA_SWAP_TAG.
    :rtype: None
    """
    tags = pinned_with(LLAMA_SWAP_TAG="cuda")
    result = ImagePinnedCheck(lambda: tags).run()
    assert result.status is Status.WARN
    assert "LLAMA_SWAP_TAG" in result.message
    assert "OPEN_WEBUI_TAG" not in result.message


def test_missing_tag_is_a_warn() -> None:
    """
    A variable absent from the file counts as floating.

    :returns: Nothing. Passes when WARN names the missing variable.
    :rtype: None
    """
    tags = {"LLAMA_SWAP_TAG": PINNED["LLAMA_SWAP_TAG"]}
    result = ImagePinnedCheck(lambda: tags).run()
    assert result.status is Status.WARN
    assert "OPEN_WEBUI_TAG" in result.message


def test_both_floating_names_both() -> None:
    """
    Two floating tags are both named, in a fixed order.

    :returns: Nothing. Passes when the message lists both variables.
    :rtype: None
    """
    tags = {"LLAMA_SWAP_TAG": "latest", "OPEN_WEBUI_TAG": "main"}
    result = ImagePinnedCheck(lambda: tags).run()
    first = result.message.index("LLAMA_SWAP_TAG")
    assert first < result.message.index("OPEN_WEBUI_TAG")


def test_unreadable_env_file_is_a_warn_with_a_copy_hint() -> None:
    """
    No readable `.env` is a WARN that says how to create it.

    :returns: Nothing. Passes when WARN and the hint names `.env.example`.
    :rtype: None
    """
    result = ImagePinnedCheck(lambda: None).run()
    assert result.status is Status.WARN
    assert result.fix_hint is not None
    assert ".env.example" in result.fix_hint


def test_reachable_is_skipped_when_there_is_no_probe() -> None:
    """
    With no probe wired (the fake runtime) the check is a skipped WARN.

    :returns: Nothing. Passes when WARN with "skipped: fake runtime" and
        no hint.
    :rtype: None
    """
    result = OpenWebUiReachableCheck(None).run()
    assert result.status is Status.WARN
    assert result.message == "skipped: fake runtime"
    assert result.fix_hint is None


def test_pinned_is_skipped_when_there_is_no_tag_source() -> None:
    """
    With no tag source wired (the fake runtime) the check is a skipped WARN.

    :returns: Nothing. Passes when WARN with "skipped: fake runtime" and
        no hint.
    :rtype: None
    """
    result = ImagePinnedCheck(None).run()
    assert result.status is Status.WARN
    assert result.message == "skipped: fake runtime"
    assert result.fix_hint is None


def test_unreadable_env_file_names_the_absolute_path_tried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    The WARN says which absolute path was tried and to run from the root.

    :param Path tmp_path: A scratch directory used as the working one.
    :param pytest.MonkeyPatch monkeypatch: The pytest fixture.
    :returns: Nothing. Passes when the message holds the absolute path under
        the working directory and the hint says the file was not found
        relative to it and to run from the checkout root.
    :rtype: None
    """
    monkeypatch.chdir(tmp_path)
    check = ImagePinnedCheck(lambda: None, Path("deploy/runtime/.env"))
    result = check.run()
    tried = tmp_path / "deploy" / "runtime" / ".env"
    assert str(tried) in result.message
    assert result.fix_hint is not None
    assert "relative to the current directory" in result.fix_hint
    assert "checkout root" in result.fix_hint


def test_empty_env_file_means_floating_not_unreadable() -> None:
    """
    A file read with no tags names both variables, not "cannot read".

    :returns: Nothing. Passes when WARN names both variables as floating or
        missing and the hint is the pin hint.
    :rtype: None
    """
    result = ImagePinnedCheck(lambda: {}).run()
    assert result.status is Status.WARN
    assert "cannot read" not in result.message
    assert "LLAMA_SWAP_TAG, OPEN_WEBUI_TAG" in result.message
    assert result.fix_hint is not None
    assert "Pin a versioned tag" in result.fix_hint


def test_the_ui_pass_messages_are_set() -> None:
    """
    A reachable UI names its address; pinned images say so.

    :returns: None; a pass means the address message and a non-empty
        pinned message.
    :rtype: None
    """
    up = OpenWebUiReachableCheck(RecordingProbe(200)).run()
    pinned = ImagePinnedCheck(lambda: dict(PINNED)).run()
    assert up.message == f"{UI_URL} answers"
    assert pinned.message
