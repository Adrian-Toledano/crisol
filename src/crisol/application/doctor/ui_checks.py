"""Doctor checks about Open WebUI and the pinned images (plan section 7).

No port is needed: the checks receive plain functions, a URL probe and a
reader of the Compose `.env` values. `bootstrap` supplies the real ones and
the tests supply fakes (plan 4, commit 49).

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Mapping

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
    "crisol ui up (on the first start Open WebUI can take a minute or "
    "two to answer: wait, then run the doctor again)"
)
PIN_HINT = "Pin a versioned tag in deploy/runtime/.env (ADR-0015)"
ENV_HINT = (
    "Copy deploy/runtime/.env.example to deploy/runtime/.env, from the "
    "root of the checkout"
)


class OpenWebUiReachableCheck:
    """
    Tells whether Open WebUI answers on its port.

    The UI is optional, so no answer is a WARN, never a FAIL.

    :ivar str name: The label of the check.
    """

    name = "Open WebUI reachable"

    def __init__(self, probe: UrlProbe) -> None:
        """
        Build the check.

        :param UrlProbe probe: Returns the HTTP status of a GET, or None
            when nothing answered in time.
        :returns: Nothing.
        :rtype: None
        """
        self._probe = probe

    def run(self) -> CheckResult:
        """
        Ask the UI's address.

        :returns: PASS on a 2xx answer. WARN with the start command on any
            other status or on no answer.
        :rtype: CheckResult
        """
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

    def __init__(self, tags: TagSource) -> None:
        """
        Build the check.

        :param TagSource tags: Returns the values of the Compose `.env`, or
            None when the file cannot be read.
        :returns: Nothing.
        :rtype: None
        """
        self._tags = tags

    def run(self) -> CheckResult:
        """
        Look for floating tags.

        :returns: PASS when both tags are versioned. WARN naming the
            floating variables, or WARN when the file cannot be read.
        :rtype: CheckResult
        """
        values = self._tags()
        if values is None:
            message = "cannot read deploy/runtime/.env"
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
