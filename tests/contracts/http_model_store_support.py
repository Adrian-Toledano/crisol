"""A fake Hugging Face over respx, for testing `HttpModelStore`.

`FakeHub` answers like the real hub: HEAD on `/resolve/` gives a redirect
with `x-linked-size` and `x-linked-etag`, and GET serves the bytes with
`Range` support. No test using it touches the network.

The file is ordered constants, classes, then functions.
"""

import hashlib
import re
import tempfile
from collections.abc import Callable
from pathlib import Path

import httpx
import respx

from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.infrastructure.modelstore.http_store import (
    HttpModelStore,
    model_api_url,
)

BASE_URL = "https://hub.test"
CDN_URL = "https://cdn.test"
RANGE_PATTERN = re.compile(r"bytes=(\d+)-(\d*)")


class FakeHub:
    """
    A respx router that behaves like the hub for the seeded sources.

    :ivar respx.MockRouter router: The routes; use it as a transport.
    :ivar list[httpx.Request] requests: Every request seen, in order.
    :ivar bool honour_range: False makes the server ignore `Range`.
    :ivar int range_shift: Added to the first byte a 206 declares in its
        `Content-Range`, to play a server that answers the wrong range.
    """

    def __init__(self) -> None:
        """
        Build a hub with no sources.

        :returns: Nothing.
        :rtype: None
        """
        self.router = respx.MockRouter(assert_all_called=False)
        self.requests: list[httpx.Request] = []
        self.honour_range = True
        self.range_shift = 0

    def client(self) -> httpx.Client:
        """
        Build an HTTP client that talks to this hub only.

        :returns: A client whose transport is the router.
        :rtype: httpx.Client
        """
        transport = httpx.MockTransport(self.handle)
        return httpx.Client(transport=transport, follow_redirects=True)

    def handle(self, request: httpx.Request) -> httpx.Response:
        """
        Record a request and let the router answer it.

        :param httpx.Request request: The request to answer.
        :returns: The routed response.
        :rtype: httpx.Response
        """
        self.requests.append(request)
        return self.router.handler(request)

    def seed(
        self, source: ModelSource, content: bytes, declared_sha256: str
    ) -> None:
        """
        Make a source serve `content` and declare `declared_sha256`.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :param str declared_sha256: The digest declared in the HEAD reply.
        :returns: Nothing.
        :rtype: None
        """
        url = resolve_url(source)
        cdn = f"{CDN_URL}/{source.file}"
        headers = {
            "location": cdn,
            "x-linked-size": str(len(content)),
            "x-linked-etag": f'"{declared_sha256}"',
        }
        self.router.head(url).mock(
            return_value=httpx.Response(302, headers=headers)
        )
        self.router.get(url).mock(
            return_value=httpx.Response(302, headers={"location": cdn})
        )
        self.router.get(cdn).mock(side_effect=self.serve(content))

    def seed_good(self, source: ModelSource, content: bytes) -> RemoteFile:
        """
        Seed a source whose digest is the real one.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :returns: What the source declares.
        :rtype: RemoteFile
        """
        digest = hashlib.sha256(content).hexdigest()
        self.seed(source, content, digest)
        return RemoteFile(source, len(content), digest)

    def seed_corrupt(self, source: ModelSource, content: bytes) -> None:
        """
        Seed a source whose digest belongs to other bytes.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :returns: Nothing.
        :rtype: None
        """
        other = hashlib.sha256(content + b"x").hexdigest()
        self.seed(source, content, other)

    def seed_licence(self, source: ModelSource, licence: str | None) -> None:
        """
        Make the model API of a repository carry a licence tag.

        :param ModelSource source: A source of the repository.
        :param str | None licence: The tag, or None for no licence tag.
        :returns: Nothing.
        :rtype: None
        """
        tags = ["gguf"] if licence is None else ["gguf", f"license:{licence}"]
        self.router.get(model_api_url(BASE_URL, source)).mock(
            return_value=httpx.Response(200, json={"tags": tags})
        )

    def make_unreachable(self, source: ModelSource) -> None:
        """
        Make every request for a source fail to connect.

        :param ModelSource source: The source to break.
        :returns: Nothing.
        :rtype: None
        """
        self.router.route(url=resolve_url(source)).mock(
            side_effect=httpx.ConnectError("no route")
        )
        self.router.route(url=model_api_url(BASE_URL, source)).mock(
            side_effect=httpx.ConnectError("no route")
        )

    def serve(
        self, content: bytes
    ) -> Callable[[httpx.Request], httpx.Response]:
        """
        Build the handler that serves `content`, with `Range` support.

        :param bytes content: The bytes to serve.
        :returns: A respx side effect.
        :rtype: Callable[[httpx.Request], httpx.Response]
        """

        def handler(request: httpx.Request) -> httpx.Response:
            match = RANGE_PATTERN.fullmatch(request.headers.get("range", ""))
            if match is None or not self.honour_range:
                return httpx.Response(200, content=content)
            start = int(match.group(1))
            last = match.group(2)
            end = int(last) + 1 if last else len(content)
            shifted = start + self.range_shift
            declared = f"bytes {shifted}-{end - 1}/{len(content)}"
            return httpx.Response(
                206,
                content=content[start:end],
                headers={"content-range": declared},
            )

        return handler


class HttpStoreRig:
    """
    An `HttpModelStore` over a `FakeHub` and a temporary directory.

    :ivar FakeHub hub: The fake hub.
    :ivar Path directory: The models directory.
    :ivar HttpModelStore store: The store under test.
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
        self.hub = FakeHub()
        self.store = HttpModelStore(
            self.directory,
            base_url=BASE_URL,
            chunk_bytes=chunk_bytes,
            client=self.hub.client(),
        )

    def seed_good(self, source: ModelSource, content: bytes) -> RemoteFile:
        """
        Seed a source with the real digest; keeps the rig alive.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :returns: What the source declares.
        :rtype: RemoteFile
        """
        return self.hub.seed_good(source, content)

    def seed_corrupt(self, source: ModelSource, content: bytes) -> None:
        """
        Seed a source with a wrong digest; keeps the rig alive.

        :param ModelSource source: The source to serve.
        :param bytes content: The bytes served.
        :returns: Nothing.
        :rtype: None
        """
        self.hub.seed_corrupt(source, content)

    def seed_licence(self, source: ModelSource, licence: str | None) -> None:
        """
        Seed a repository card licence; keeps the rig alive.

        :param ModelSource source: A source of the repository.
        :param str | None licence: The tag, or None for no licence tag.
        :returns: Nothing.
        :rtype: None
        """
        self.hub.seed_licence(source, licence)


def resolve_url(source: ModelSource) -> str:
    """
    Give the hub URL of a source.

    :param ModelSource source: The source.
    :returns: The `/resolve/` URL.
    :rtype: str
    """
    return f"{BASE_URL}/{source.repo}/resolve/{source.revision}/{source.file}"
