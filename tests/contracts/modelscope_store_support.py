"""A fake ModelScope over `httpx.MockTransport`, for `ModelScopeModelStore`.

`FakeModelScope` answers the three calls the store makes: the file list, the
model record and the file URL. No test using it touches the network.

The file is ordered constants, classes, then functions.
"""

import hashlib
import tempfile
from pathlib import Path
from urllib.parse import quote

import httpx

from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore.modelscope_store import (
    ModelScopeModelStore,
)

BASE_URL = "https://ms.test"
FILES_PATH = "/api/v1/models/{repo}/repo/files"
RECORD_PATH = "/api/v1/models/{repo}"


class FakeModelScope:
    """
    A mock transport that behaves like ModelScope for seeded sources.

    :ivar list[httpx.Request] requests: Every request seen, in order.
    """

    def __init__(self) -> None:
        """
        Build a server with no repositories.

        :returns: Nothing.
        :rtype: None
        """
        self.requests: list[httpx.Request] = []
        self._files: dict[tuple[str, str], list[dict[str, object]]] = {}
        self._licences: dict[str, str | None] = {}
        self._broken: set[str] = set()
        self._raw: dict[str, httpx.Response] = {}

    def client(self) -> httpx.Client:
        """
        Build an HTTP client that talks to this server only.

        :returns: A client whose transport is this fake.
        :rtype: httpx.Client
        """
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def handle(self, request: httpx.Request) -> httpx.Response:
        """
        Record a request and answer it.

        :param httpx.Request request: The request to answer.
        :returns: The response.
        :rtype: httpx.Response
        :raises httpx.ConnectError: For a repository made unreachable.
        """
        self.requests.append(request)
        path = request.url.path
        if any(f"/{repo}" in path for repo in self._broken):
            raise httpx.ConnectError("no route")
        if path in self._raw:
            return self._raw[path]
        return self.answer(request)

    def answer(self, request: httpx.Request) -> httpx.Response:
        """
        Answer a file list or a model record request.

        :param httpx.Request request: The request.
        :returns: The JSON response, or 404.
        :rtype: httpx.Response
        """
        path = request.url.path
        for (repo, revision), entries in self._files.items():
            files_path = FILES_PATH.format(repo=repo)
            asked = request.url.params.get("Revision")
            if path == files_path and asked == revision:
                return envelope({"Files": entries})
        for repo, licence in self._licences.items():
            if path == RECORD_PATH.format(repo=repo):
                return envelope({"License": licence})
        return httpx.Response(404, json={"Success": False})

    def seed_file(
        self,
        source: ModelSource,
        size: int,
        sha256: str | None,
    ) -> None:
        """
        List a file with a size and a digest in the file list API.

        :param ModelSource source: The source, in ModelScope terms.
        :param int size: The size the list declares.
        :param str | None sha256: The digest, or None to leave it out.
        :returns: Nothing.
        :rtype: None
        """
        entry: dict[str, object] = {
            "Path": source.file,
            "Size": size,
            "IsLFS": True,
        }
        if sha256 is not None:
            entry["Sha256"] = sha256
        key = (source.repo, source.revision)
        self._files.setdefault(key, []).append(entry)

    def seed_licence(self, source: ModelSource, licence: str | None) -> None:
        """
        Give the model record a licence.

        :param ModelSource source: A source of the repository.
        :param str | None licence: The licence text, or None for none.
        :returns: Nothing.
        :rtype: None
        """
        self._licences[source.repo] = licence

    def answer_with(self, path: str, response: httpx.Response) -> None:
        """
        Make one URL path answer with a fixed response.

        :param str path: The URL path.
        :param httpx.Response response: What to answer.
        :returns: Nothing.
        :rtype: None
        """
        self._raw[path] = response

    def make_unreachable(self, source: ModelSource) -> None:
        """
        Make every request for a repository fail to connect.

        :param ModelSource source: A source of the repository.
        :returns: Nothing.
        :rtype: None
        """
        self._broken.add(source.repo)


class ModelScopeRig:
    """
    A `ModelScopeModelStore` over a `FakeModelScope` and a temp directory.

    :ivar FakeModelScope server: The fake server.
    :ivar Path directory: The models directory.
    :ivar ModelScopeModelStore store: The store under test.
    """

    def __init__(self, chunk_bytes: int = 64) -> None:
        """
        Build the rig. The directory is removed when the rig is collected.

        :param int chunk_bytes: Bytes per chunk, small to get many updates.
        :returns: Nothing.
        :rtype: None
        """
        self._temp = tempfile.TemporaryDirectory()
        self.directory = Path(self._temp.name)
        self.server = FakeModelScope()
        self.store = ModelScopeModelStore(
            self.directory,
            base_url=BASE_URL,
            chunk_bytes=chunk_bytes,
            client=self.server.client(),
        )


def envelope(data: dict[str, object]) -> httpx.Response:
    """
    Wrap data the way ModelScope does.

    :param dict[str, object] data: The `Data` member.
    :returns: A 200 response with `Code`, `Success` and `Data`.
    :rtype: httpx.Response
    """
    body = {"Code": 200, "Success": True, "Data": data}
    return httpx.Response(200, json=body)


def digest_of(content: bytes) -> str:
    """
    Give the SHA-256 of some bytes.

    :param bytes content: The bytes.
    :returns: The digest in lowercase hex.
    :rtype: str
    """
    return hashlib.sha256(content).hexdigest()


def remote_of(source: ModelSource, content: bytes) -> RemoteFile:
    """
    Describe what the server declares for some bytes.

    :param ModelSource source: The source.
    :param bytes content: The bytes served.
    :returns: The remote file.
    :rtype: RemoteFile
    """
    return RemoteFile(source, len(content), digest_of(content))


def quoted(revision: str) -> str:
    """
    Percent-encode a revision as the store does.

    :param str revision: The revision.
    :returns: The encoded text.
    :rtype: str
    """
    return quote(revision, safe="")
