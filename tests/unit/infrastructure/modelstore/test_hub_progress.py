"""Unit tests for the hub store's progress reporting.

The file is ordered constants, classes, then tests.
"""

import threading

import pytest

from crisol.domain.model_files import ModelSource, Progress
from crisol.infrastructure.modelstore.hub_store import HubSetup, fetch
from tests.contracts.hub_model_store_support import HubStoreRig

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
CONTENT = bytes(range(256)) * 4


class InlineThread(threading.Thread):
    """
    A thread that runs its target inside `start` and is never alive.

    It models a download that ends before the first liveness check.
    """

    def start(self) -> None:
        """
        Run the target now, in the caller's thread.

        :returns: Nothing.
        :rtype: None
        """
        self.run()

    def join(self, timeout: float | None = None) -> None:
        """
        Do nothing: the target already ran.

        :param float | None timeout: Ignored.
        :returns: Nothing.
        :rtype: None
        """

    def is_alive(self) -> bool:
        """
        Report the thread as finished.

        :returns: Always False.
        :rtype: bool
        """
        return False


def test_a_download_that_ends_at_once_still_reports_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    A worker already finished at the first check still yields an update.

    :param pytest.MonkeyPatch monkeypatch: Swaps in the inline thread.
    :returns: Nothing. Passes when `fetch` yields at least one update.
    :rtype: None
    """
    rig = HubStoreRig()
    remote = rig.seed_good(SOURCE, CONTENT)
    monkeypatch.setattr(threading, "Thread", InlineThread)
    setup = HubSetup(rig.library, rig.directory, None, 0.005)
    updates: list[Progress] = list(fetch(setup, remote))
    assert updates
    sizes = [update.downloaded_bytes for update in updates]
    assert max(sizes) < remote.size_bytes
