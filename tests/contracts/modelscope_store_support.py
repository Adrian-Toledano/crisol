"""A fake ModelScope over `httpx.MockTransport`, for `ModelScopeModelStore`.

`FakeModelScope` answers the three calls the store makes: the file list, the
model record and the file URL. No test using it touches the network.

The file is ordered constants, classes, then functions.
"""

import hashlib
import re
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
RESOLVE_PATH = "/models/{repo}/resolve/{revision}/{file}"
CDN_HOST = "cdn.ms.test"
RANGE_PATTERN = re.compile(r"bytes=(\d+)-(\d*)")


class FakeModelScope:
    """
    A mock transport that behaves like ModelScope for seeded sources.

    :ivar list[httpx.Request] requests: Every request seen, in order.
    :ivar bool honour_range: False makes the CDN ignore `Range`.
    :ivar int range_status: When not 0, the CDN answers every ranged
        request with this status.
    :ivar int cdn_status: When not 0, the CDN answers every request with
        this status.
    :ivar int truncate_to: When not 0, a body is cut to this many bytes
        from where it starts.
    :ivar int range_shift: Added to the first byte a 206 declares in its
        `Content-Range`, to play a CDN that answers the wrong range.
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
        self._contents: dict[str, bytes] = {}
        self._key = 0
        self.honour_range = True
        self.range_status = 0
        self.cdn_status = 0
        self.truncate_to = 0
        self.range_shift = 0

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
        if request.url.host == CDN_HOST:
            return self.serve(request)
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
        for (repo, revision), content in self._resolvable():
            resolve = RESOLVE_PATH.format(
                repo=repo, revision=revision, file=content
            )
            if path == resolve:
                return self.redirect(content)
        for (repo, revision), entries in self._files.items():
            files_path = FILES_PATH.format(repo=repo)
            asked = request.url.params.get("Revision")
            if path == files_path and asked == revision:
                return envelope({"Files": entries})
        for repo, licence in self._licences.items():
            if path == RECORD_PATH.format(repo=repo):
                return envelope({"License": licence})
        return httpx.Response(404, json={"Success": False})

    def _resolvable(self) -> list[tuple[tuple[str, str], str]]:
        """
        List every (repo, revision) and file name that has bytes.

        :returns: Pairs of key and file name.
        :rtype: list[tuple[tuple[str, str], str]]
        """
        return [
            (key, str(entry["Path"]))
            for key, entries in self._files.items()
            for entry in entries
            if str(entry["Path"]) in self._contents
        ]

    def redirect(self, name: str) -> httpx.Response:
        """
        Answer a resolve URL with a redirect to a fresh signed CDN URL.

        Only the newest key works, like an expiring signature.

        :param str name: The file name.
        :returns: A 302 response.
        :rtype: httpx.Response
        """
        self._key += 1
        location = f"https://{CDN_HOST}/{name}?auth_key={self._key}"
        return httpx.Response(302, headers={"location": location})

    def serve(self, request: httpx.Request) -> httpx.Response:
        """
        Serve file bytes from the CDN, with optional `Range` support.

        :param httpx.Request request: The CDN request.
        :returns: 200, 206, 403 for an old key or the forced status.
        :rtype: httpx.Response
        """
        if request.url.params.get("auth_key") != str(self._key):
            return httpx.Response(403)
        if self.cdn_status:
            return httpx.Response(self.cdn_status)
        content = self._contents[request.url.path.lstrip("/")]
        match = RANGE_PATTERN.fullmatch(request.headers.get("range", ""))
        if match is None:
            return httpx.Response(200, content=self.cut(content))
        if self.range_status:
            return httpx.Response(self.range_status)
        if not self.honour_range:
            return httpx.Response(200, content=self.cut(content))
        start = int(match.group(1))
        last = match.group(2)
        end = int(last) + 1 if last else len(content)
        declared = f"bytes {start + self.range_shift}-{end - 1}/{len(content)}"
        return httpx.Response(
            206,
            content=self.cut(content[start:end]),
            headers={"content-range": declared},
        )

    def cut(self, body: bytes) -> bytes:
        """
        Cut a body when a truncation is set.

        :param bytes body: The body.
        :returns: The body, or its first `truncate_to` bytes.
        :rtype: bytes
        """
        return body[: self.truncate_to] if self.truncate_to else body

    def lie_about_size(self, source: ModelSource, size: int) -> None:
        """
        Make the file list declare another size than the bytes served.

        :param ModelSource source: The source.
        :param int size: The size to declare.
        :returns: Nothing.
        :rtype: None
        """
        key = (source.repo, source.revision)
        for entry in self._files[key]:
            if entry["Path"] == source.file:
                entry["Size"] = size

    def seed_remote(
        self, source: ModelSource, content: bytes, declared: bytes
    ) -> RemoteFile:
        """
        Serve bytes and list them with the digest of `declared`.

        :param ModelSource source: The source, in ModelScope terms.
        :param bytes content: The bytes the CDN serves.
        :param bytes declared: The bytes whose digest the list declares.
        :returns: What the list declares.
        :rtype: RemoteFile
        """
        digest = digest_of(declared)
        self.seed_file(source, len(content), digest)
        self._contents[source.file] = content
        return RemoteFile(source, len(content), digest)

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


def seed_good(
    rig: ModelScopeRig, source: ModelSource, content: bytes
) -> RemoteFile:
    """
    Serve bytes whose declared digest is the real one.

    :param ModelScopeRig rig: The rig.
    :param ModelSource source: The source.
    :param bytes content: The bytes.
    :returns: What the list declares.
    :rtype: RemoteFile
    """
    return rig.server.seed_remote(source, content, content)


def seed_corrupt(
    rig: ModelScopeRig, source: ModelSource, content: bytes
) -> None:
    """
    Serve bytes whose declared digest belongs to other bytes.

    :param ModelScopeRig rig: The rig.
    :param ModelSource source: The source.
    :param bytes content: The bytes served.
    :returns: Nothing.
    :rtype: None
    """
    rig.server.seed_remote(source, content, content + b"x")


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
