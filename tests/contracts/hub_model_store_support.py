"""A fake `huggingface_hub` library, for testing `HubModelStore`.

`FakeHubLibrary` is a module object with the few names the adapter uses:
`HfApi.get_paths_info` and `hf_hub_download`. It writes files the
way the real library does with `local_dir`: the finished file in the
directory and bookkeeping under `.cache/huggingface/`. Nothing touches the
network and the real library need not be installed.

The file is ordered constants, classes, then functions.
"""

import hashlib
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore.hub_store import HubModelStore

CACHE_DOWNLOAD = Path(".cache") / "huggingface" / "download"
GATE_TIMEOUT_SECONDS = 5.0
POLL_SECONDS = 0.005


class FakeHubHTTPError(Exception):
    """
    Stands for `huggingface_hub.errors.HfHubHTTPError`.
    """


class FakeRepositoryNotFound(FakeHubHTTPError):
    """
    Stands for `huggingface_hub.errors.RepositoryNotFoundError`.
    """


@dataclass(frozen=True, slots=True)
class _Served:
    """
    What one fake repository file serves and declares.

    :ivar bytes content: The bytes `hf_hub_download` writes.
    :ivar str declared_sha256: The digest `get_paths_info` reports.
    :ivar bool lfs: False makes `get_paths_info` report no LFS data.
    """

    content: bytes
    declared_sha256: str
    lfs: bool = True


class FakeHubLibrary(ModuleType):
    """
    A stand-in for the `huggingface_hub` module.

    :ivar dict[tuple[str, str, str], _Served] served: Files by repo,
        revision and name. A file not listed raises `FakeRepositoryNotFound`.
    :ivar int downloads: How many times `hf_hub_download` was called.
    :ivar list[str | None] tokens: The token of every call, in order.
    :ivar threading.Event | None gate: When set, a download writes half the
        bytes into the `.incomplete` file and waits for the gate to be set
        before finishing.
    :ivar str | None failure_text: When set, `get_paths_info` raises
        `FakeHubHTTPError` with this text.
    """

    def __init__(self) -> None:
        """
        Build a library with nothing served.

        :returns: Nothing.
        :rtype: None
        """
        super().__init__("huggingface_hub")
        self.served: dict[tuple[str, str, str], _Served] = {}
        self.downloads = 0
        self.tokens: list[str | None] = []
        self.gate: threading.Event | None = None
        self.failure_text: str | None = None
        self.HfApi = self._make_api()

    def _make_api(self) -> Any:
        """
        Build the `HfApi` class bound to this library.

        :returns: A class whose `get_paths_info` reads `served`.
        :rtype: Any
        """
        library = self

        class FakeApi:
            """
            Stands for `huggingface_hub.HfApi`.
            """

            def __init__(self, token: str | None = None) -> None:
                """
                Remember the token.

                :param str | None token: The token the adapter passed.
                :returns: Nothing.
                :rtype: None
                """
                library.tokens.append(token)

            def get_paths_info(
                self, repo_id: str, paths: list[str], revision: str
            ) -> list[SimpleNamespace]:
                """
                Describe one file.

                :param str repo_id: The repository.
                :param list[str] paths: One file name.
                :param str revision: The revision.
                :returns: One entry with size and LFS digest.
                :rtype: list[SimpleNamespace]
                :raises FakeHubHTTPError: For a forced failure or an
                    unknown file.
                """
                return library.describe(repo_id, paths[0], revision)

        return FakeApi

    def describe(
        self, repo: str, file: str, revision: str
    ) -> list[SimpleNamespace]:
        """
        Answer `get_paths_info` for one file.

        :param str repo: The repository.
        :param str file: The file name.
        :param str revision: The revision.
        :returns: One entry with size and LFS digest (None without LFS).
        :rtype: list[SimpleNamespace]
        :raises FakeHubHTTPError: For a forced failure or an unknown file.
        """
        if self.failure_text is not None:
            raise FakeHubHTTPError(self.failure_text)
        served = self.served.get((repo, revision, file))
        if served is None:
            raise FakeRepositoryNotFound(f"{repo} not found")
        lfs = (
            SimpleNamespace(sha256=served.declared_sha256)
            if served.lfs
            else None
        )
        entry = SimpleNamespace(path=file, size=len(served.content), lfs=lfs)
        return [entry]

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        revision: str,
        local_dir: Path,
        token: str | None = None,
    ) -> str:
        """
        Write a served file into `local_dir`, plus cache bookkeeping.

        :param str repo_id: The repository.
        :param str filename: The file name.
        :param str revision: The revision.
        :param Path local_dir: The target directory.
        :param str | None token: The token the adapter passed.
        :returns: The path of the written file.
        :rtype: str
        :raises FakeRepositoryNotFound: For an unknown file.
        """
        self.tokens.append(token)
        self.downloads += 1
        served = self.served.get((repo_id, revision, filename))
        if served is None:
            raise FakeRepositoryNotFound(f"{repo_id} not found")
        cache = Path(local_dir) / CACHE_DOWNLOAD
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"{filename}.metadata").write_text("etag")
        self._write_incomplete(cache / f"{filename}.incomplete", served)
        target = Path(local_dir) / filename
        target.write_bytes(served.content)
        return str(target)

    def _write_incomplete(self, incomplete: Path, served: _Served) -> None:
        """
        Write half the bytes and wait for the gate, when there is one.

        :param Path incomplete: The `.incomplete` path.
        :param _Served served: The file being downloaded.
        :returns: Nothing.
        :rtype: None
        """
        if self.gate is None:
            return
        half = len(served.content) // 2
        incomplete.write_bytes(served.content[:half])
        self.gate.wait(GATE_TIMEOUT_SECONDS)
        incomplete.unlink()

    def seed_good(self, source: ModelSource, content: bytes) -> RemoteFile:
        """
        Serve a source with the real digest of its bytes.

        :param ModelSource source: The source.
        :param bytes content: The bytes served.
        :returns: What the source declares.
        :rtype: RemoteFile
        """
        digest = hashlib.sha256(content).hexdigest()
        self.served[key_of(source)] = _Served(content, digest)
        return RemoteFile(source, len(content), digest)

    def seed_corrupt(self, source: ModelSource, content: bytes) -> None:
        """
        Serve a source that declares the digest of other bytes.

        :param ModelSource source: The source.
        :param bytes content: The bytes served.
        :returns: Nothing.
        :rtype: None
        """
        wrong = hashlib.sha256(content + b"x").hexdigest()
        self.served[key_of(source)] = _Served(content, wrong)

    def seed_without_lfs(self, source: ModelSource, content: bytes) -> None:
        """
        Serve a source whose metadata has no LFS digest.

        :param ModelSource source: The source.
        :param bytes content: The bytes served.
        :returns: Nothing.
        :rtype: None
        """
        digest = hashlib.sha256(content).hexdigest()
        self.served[key_of(source)] = _Served(content, digest, lfs=False)


class HubStoreRig:
    """
    A `HubModelStore` over a `FakeHubLibrary` and a temporary directory.

    :ivar FakeHubLibrary library: The fake library.
    :ivar Path directory: The models directory.
    :ivar HubModelStore store: The store under test.
    """

    def __init__(self, token: str | None = None) -> None:
        """
        Build the rig. The directory is removed when the rig is collected.

        :param str | None token: The token given to the store.
        :returns: Nothing.
        :rtype: None
        """
        self._temp = tempfile.TemporaryDirectory()
        self.directory = Path(self._temp.name)
        self.library = FakeHubLibrary()
        self.store = HubModelStore(
            self.directory,
            token=token,
            poll_seconds=POLL_SECONDS,
            hub_loader=lambda: self.library,
        )

    def seed_good(self, source: ModelSource, content: bytes) -> RemoteFile:
        """
        Seed a source with the real digest; keeps the rig alive.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :returns: What the source declares.
        :rtype: RemoteFile
        """
        return self.library.seed_good(source, content)

    def seed_corrupt(self, source: ModelSource, content: bytes) -> None:
        """
        Seed a source with a wrong digest; keeps the rig alive.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :returns: Nothing.
        :rtype: None
        """
        self.library.seed_corrupt(source, content)


def key_of(source: ModelSource) -> tuple[str, str, str]:
    """
    Give the lookup key of a source in `FakeHubLibrary.served`.

    :param ModelSource source: The source.
    :returns: Repository, revision and file name.
    :rtype: tuple[str, str, str]
    """
    return (source.repo, source.revision, source.file)
