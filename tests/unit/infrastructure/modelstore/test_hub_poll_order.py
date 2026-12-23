"""Tests for the order of the poll loop and for `partial_bytes` sizes.

The file is ordered constants, classes, then tests.
"""

import threading
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore.hub_store import (
    INCOMPLETE_FOLDER,
    HubSetup,
    fetch,
    partial_bytes,
)

SOURCE = ModelSource("acme/models-GGUF", "a-model.gguf")
REMOTE = RemoteFile(SOURCE, 100, "ab" * 32)
POLL_SECONDS = 0.005
EVENTS: list[str] = []


class ScriptedWorker:
    """
    A stand-in thread that finishes after its second `join`.

    :ivar int joins: How many times `join` was called.
    """

    def __init__(self, **_: Any) -> None:
        """
        Start with no joins and an empty event log.

        :param Any _: The thread arguments, ignored.
        :returns: Nothing.
        :rtype: None
        """
        self.joins = 0
        EVENTS.clear()

    def start(self) -> None:
        """
        Do nothing; the scripted worker runs no download.

        :returns: Nothing.
        :rtype: None
        """

    def join(self, _timeout: float | None = None) -> None:
        """
        Record the wait.

        :param float | None _timeout: The wait, ignored.
        :returns: Nothing.
        :rtype: None
        """
        self.joins += 1
        EVENTS.append("join")

    def is_alive(self) -> bool:
        """
        Record the check and say whether the second join has happened.

        :returns: True until `join` was called twice.
        :rtype: bool
        """
        EVENTS.append("alive")
        return self.joins < 2


def test_each_poll_waits_for_the_worker_before_asking_if_it_lives(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """
    The wait comes before the liveness check, so the last poll is taken
    after the worker had its chance to finish.

    :param pytest.MonkeyPatch monkeypatch: Swaps the thread class.
    :param Path tmp_path: The models directory.
    :returns: None; a pass means two updates and the events alternate
        join, alive, join, alive.
    :rtype: None
    """
    monkeypatch.setattr(threading, "Thread", ScriptedWorker)
    setup = HubSetup(ModuleType("hub"), tmp_path, None, POLL_SECONDS)
    updates = list(fetch(setup, REMOTE))
    assert len(updates) == 2
    assert EVENTS == ["join", "alive", "join", "alive"]


def test_partial_bytes_reports_the_largest_incomplete_file(
    tmp_path: Path,
) -> None:
    """
    With several `.incomplete` files, the biggest size is the progress.

    :param Path tmp_path: The models directory.
    :returns: None; a pass means the answer is the largest size below
        the total.
    :rtype: None
    """
    folder = tmp_path / INCOMPLETE_FOLDER
    folder.mkdir(parents=True)
    sizes = {"a-model.gguf.1.incomplete": 10, "a-model.gguf.2.incomplete": 40}
    for name, size in sizes.items():
        (folder / name).write_bytes(b"x" * size)
    (folder / "a-model.gguf.3.incomplete").write_bytes(b"x" * 25)
    assert partial_bytes(tmp_path, REMOTE) == 40
