"""Recording stand-ins for docker, the browser and the UI probe."""

from collections.abc import Sequence


class RecordingRunner:
    """
    A command runner that records argvs and runs nothing.

    :ivar list[tuple[str, ...]] calls: Every argv it was given.
    """

    def __init__(
        self, exit_code: int = 0, docker_missing: bool = False
    ) -> None:
        """
        Build the fake.

        :param int exit_code: The code every call returns.
        :param bool docker_missing: Raise `FileNotFoundError` on a call.
        :returns: Nothing.
        :rtype: None
        """
        self.calls: list[tuple[str, ...]] = []
        self._exit_code = exit_code
        self._docker_missing = docker_missing

    def __call__(self, argv: Sequence[str]) -> int:
        """
        Record the argv and answer as configured.

        :param Sequence[str] argv: The program and its arguments.
        :returns: The configured exit code.
        :rtype: int
        :raises FileNotFoundError: When configured as docker missing.
        """
        self.calls.append(tuple(argv))
        if self._docker_missing:
            raise FileNotFoundError(argv[0])
        return self._exit_code


class RecordingOpener:
    """
    A URL opener that records URLs and opens no browser.

    :ivar list[str] urls: Every URL it was given.
    """

    def __init__(self, succeeds: bool = True) -> None:
        """
        Build the fake.

        :param bool succeeds: What every call returns.
        :returns: Nothing.
        :rtype: None
        """
        self.urls: list[str] = []
        self._succeeds = succeeds

    def __call__(self, url: str) -> bool:
        """
        Record the URL.

        :param str url: The URL to open.
        :returns: The configured result.
        :rtype: bool
        """
        self.urls.append(url)
        return self._succeeds


class RecordingProbe:
    """
    A URL probe that records URLs and makes no request.

    :ivar list[str] urls: Every URL it was given.
    """

    def __init__(self, status: int | None = 200) -> None:
        """
        Build the fake.

        :param int | None status: What every call returns; None means no
            answer.
        :returns: Nothing.
        :rtype: None
        """
        self.urls: list[str] = []
        self._status = status

    def __call__(self, url: str) -> int | None:
        """
        Record the URL.

        :param str url: The address to ask.
        :returns: The configured status.
        :rtype: int | None
        """
        self.urls.append(url)
        return self._status


def fake_pinned_tags() -> dict[str, str]:
    """
    Give the image tags of a correctly pinned `.env`.

    :returns: Versioned tags for both images.
    :rtype: dict[str, str]
    """
    return {"LLAMA_SWAP_TAG": "v1-cuda-b1", "OPEN_WEBUI_TAG": "v1.0.0"}
