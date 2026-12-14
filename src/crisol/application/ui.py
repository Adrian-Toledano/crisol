"""Start, stop and open Open WebUI through Docker Compose.

No port is needed: the controller receives plain functions (a command
runner, a URL opener, a port probe). `bootstrap` supplies the real ones and
the tests supply fakes (plan 4, commit 48).

The file is ordered constants, classes, then functions.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

UI_HOST = "127.0.0.1"
UI_PORT = 3000
UI_URL = f"http://{UI_HOST}:{UI_PORT}"
UI_SERVICE = "open-webui"
# `up` also names llama-swap so one command gives a working chat. Compose
# leaves a running, unchanged service alone. `down` never names it.
UP_SERVICES = ("llama-swap", UI_SERVICE)

DOCKER_MISSING = (
    "docker was not found. Install Docker and the Compose plugin "
    "(see docs/runtime.md)."
)

CommandRunner = Callable[[Sequence[str]], int]
UrlOpener = Callable[[str], bool]
PortProbe = Callable[[], bool]
FileCheck = Callable[[Path], bool]


class UiError(Exception):
    """
    A problem the user can fix, with a short message and no traceback.
    """


@dataclass(frozen=True, slots=True)
class UiController:
    """
    The three `crisol ui` actions over injected functions.

    :ivar CommandRunner run: Runs an argv and returns its exit code; raises
        `FileNotFoundError` when the program is not installed.
    :ivar UrlOpener open_url: Opens a URL in a browser; False if it failed.
    :ivar PortProbe port_busy: True when something listens on port 3000.
    :ivar Path compose_file: The Compose file, as the user gave it.
    :ivar FileCheck file_exists: True when a path is a file.
    """

    run: CommandRunner
    open_url: UrlOpener
    port_busy: PortProbe
    compose_file: Path
    file_exists: FileCheck

    def up(self) -> None:
        """
        Start llama-swap and Open WebUI, detached.

        :returns: Nothing.
        :rtype: None
        :raises UiError: If the port is busy, the file or docker is
            missing, or compose fails.
        """
        if self.port_busy():
            raise UiError(busy_message())
        self._compose(("up", "-d", *UP_SERVICES))

    def down(self) -> None:
        """
        Stop and remove only the Open WebUI container.

        llama-swap and the `open-webui-data` volume are left alone: `rm`
        with `-s` stops then removes one service and never touches volumes.

        :returns: Nothing.
        :rtype: None
        :raises UiError: If the file or docker is missing, or compose fails.
        """
        self._compose(("rm", "-s", "-f", UI_SERVICE))

    def open(self) -> str:
        """
        Open the UI in the browser.

        :returns: The URL, for the caller to print (also when no browser
            could be opened).
        :rtype: str
        """
        self.open_url(UI_URL)
        return UI_URL

    def _compose(self, args: Sequence[str]) -> None:
        """
        Run `docker compose -f <file> <args>` and check the result.

        :param Sequence[str] args: The compose subcommand and its options.
        :returns: Nothing.
        :rtype: None
        :raises UiError: If the file or docker is missing, or compose fails.
        """
        if not self.file_exists(self.compose_file):
            raise UiError(missing_file_message(self.compose_file))
        argv = ("docker", "compose", "-f", str(self.compose_file), *args)
        try:
            code = self.run(argv)
        except FileNotFoundError as error:
            raise UiError(DOCKER_MISSING) from error
        if code != 0:
            raise UiError(f"docker compose failed with exit code {code}.")


def busy_message() -> str:
    """
    Say that port 3000 is taken and what to do about it.

    :returns: The error text.
    :rtype: str
    """
    return (
        f"port {UI_PORT} is in use. If Crisol's Open WebUI already runs, "
        "use 'crisol ui open'. Otherwise stop what uses the port (an old "
        "standalone open-webui container?)."
    )


def missing_file_message(compose_file: Path) -> str:
    """
    Say that the Compose file is not where it was expected.

    :param Path compose_file: The path that does not exist.
    :returns: The error text.
    :rtype: str
    """
    return (
        f"{compose_file} not found. Run 'crisol ui' from the root of the "
        "Crisol checkout."
    )
