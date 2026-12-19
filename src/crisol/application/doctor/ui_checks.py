"""Doctor checks about Open WebUI and the pinned images (plan section 7).

No port is needed: the checks receive plain functions, a URL probe and a
reader of the Compose `.env` values. `bootstrap` supplies the real ones and
the tests supply fakes (plan 4, commit 49).

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Mapping
from pathlib import Path

from crisol.application.doctor.check import CheckResult, Status
from crisol.application.ui import UI_URL

UrlProbe = Callable[[str], int | None]
TagSource = Callable[[], Mapping[str, str] | None]

# One tag per image in `deploy/runtime/.env` (ADR-0015).
IMAGE_TAG_VARIABLES = ("LLAMA_SWAP_TAG", "OPEN_WEBUI_TAG")
FLOATING_TAGS = frozenset(
    {"", "latest", "main", "master", "cuda", "dev", "nightly"}
)
UP_HINT = (
    "crisol ui start (on the first start Open WebUI can take a minute or "
    "two to answer: wait, then run the doctor again)"
)
FAKE_SKIPPED = CheckResult(Status.WARN, "skipped: fake runtime", None)
PIN_HINT = "Pin a versioned tag in deploy/runtime/.env (ADR-0015)"
# Relative to the working directory, like the Compose file of `crisol ui`.
ENV_FILE = Path("deploy/runtime/.env")
ENV_HINT = (
    "If the file is not found relative to the current directory, run from "
    "the checkout root. If it does not exist, copy "
    "deploy/runtime/.env.example to deploy/runtime/.env; otherwise check "
    "that it is readable UTF-8"
)


class OpenWebUiReachableCheck:
    """
    Tells whether Open WebUI answers on its port.

    The UI is optional, so no answer is a WARN, never a FAIL.

    :ivar str name: The label of the check.
    """

    name = "Open WebUI reachable"

    def __init__(self, probe: UrlProbe | None) -> None:
        """
        Build the check.

        :param UrlProbe | None probe: Returns the HTTP status of a GET, or
            None when nothing answered in time. A None probe means nothing
            is wired (the fake runtime).
        :returns: Nothing.
        :rtype: None
        """
        self._probe = probe

    def run(self) -> CheckResult:
        """
        Ask the UI's address.

        :returns: PASS on a 2xx answer. WARN with the start command on any
            other status or on no answer. A "skipped" WARN with no probe.
        :rtype: CheckResult
        """
        if self._probe is None:
            return FAKE_SKIPPED
        status = self._probe(UI_URL)
        if status is None:
            message = f"Open WebUI does not answer at {UI_URL}"
            return CheckResult(Status.WARN, message, UP_HINT)
        if 200 <= status < 300:
            return CheckResult(Status.PASS, f"{UI_URL} answers", None)
        message = f"Open WebUI answered HTTP {status} at {UI_URL}"
        return CheckResult(Status.WARN, message, UP_HINT)


class ImagePinnedCheck:
    """
    Tells whether both Compose images use a versioned tag.

    It covers llama-swap and Open WebUI. A missing, empty or floating tag
    would change what runs without any commit (ADR-0015).

    :ivar str name: The label of the check.
    """

    name = "Image pinned"

    def __init__(
        self, tags: TagSource | None, env_file: Path = ENV_FILE
    ) -> None:
        """
        Build the check.

        :param TagSource | None tags: Returns the values of the Compose
            `.env`, or None when the file cannot be read. A None source
            means nothing is wired (the fake runtime).
        :param Path env_file: The file the tags come from, relative to the
            working directory. It is only named in messages.
        :returns: Nothing.
        :rtype: None
        """
        self._tags = tags
        self._env_file = env_file

    def run(self) -> CheckResult:
        """
        Look for floating tags.

        :returns: PASS when both tags are versioned. WARN naming the
            floating variables, or WARN when the file cannot be read. A
            "skipped" WARN with no tag source.
        :rtype: CheckResult
        """
        if self._tags is None:
            return FAKE_SKIPPED
        values = self._tags()
        if values is None:
            message = f"cannot read {self._env_file.absolute()}"
            return CheckResult(Status.WARN, message, ENV_HINT)
        floating = [
            name
            for name in IMAGE_TAG_VARIABLES
            if values.get(name, "") in FLOATING_TAGS
        ]
        if floating:
            message = f"floating or missing image tag: {', '.join(floating)}"
            return CheckResult(Status.WARN, message, PIN_HINT)
        return CheckResult(Status.PASS, "both images use a pinned tag", None)
