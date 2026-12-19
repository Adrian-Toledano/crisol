"""What a contract test needs to know about one ModelStore implementation.

Each implementation describes itself with a `ModelStoreHarness` and is listed
in `MODEL_STORE_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

from collections.abc import Callable
from dataclasses import dataclass

from crisol.domain.model_files import ModelSource, RemoteFile
from crisol.domain.ports import ModelStore
from crisol.infrastructure.fakes.model_store import FakeModelStore
from tests.contracts.http_model_store_support import HttpStoreRig
from tests.contracts.hub_model_store_support import HubStoreRig


@dataclass(frozen=True, slots=True)
class ModelStoreHarness:
    """
    One implementation of `ModelStore`, ready for the contract tests.

    The store starts empty. A file downloaded from a source is listed under
    the source's `file` name. Each call to a seeding hook makes the source
    visible to `store` only; hooks never touch the store's files.

    :ivar ModelStore store: An empty store.
    :ivar Callable[[ModelSource, bytes], RemoteFile] seed_remote: Makes the
        source serve these bytes, with their real SHA-256 and size. Returns
        what the source declares.
    :ivar Callable[[ModelSource, bytes], None] seed_corrupt: Makes the
        source declare the SHA-256 of other bytes than the ones it serves.
        The declared size is the size of the served bytes.
    :ivar ModelSource unreachable_source: A source that cannot be reached.
    """

    store: ModelStore
    seed_remote: Callable[[ModelSource, bytes], RemoteFile]
    seed_corrupt: Callable[[ModelSource, bytes], None]
    unreachable_source: ModelSource


@dataclass(frozen=True, slots=True)
class ModelStoreFactory:
    """
    A named way to build a `ModelStoreHarness`.

    :ivar str name: Label shown in the test ids, for example "fake".
    :ivar Callable[[], ModelStoreHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs real infrastructure.
    """

    name: str
    build: Callable[[], ModelStoreHarness]
    slow: bool = False


def build_fake_harness() -> ModelStoreHarness:
    """
    Describe FakeModelStore.

    :returns: A harness over an empty fake. Its unreachable source is one
        that is never seeded.
    :rtype: ModelStoreHarness
    """
    fake = FakeModelStore()
    return ModelStoreHarness(
        fake,
        fake.seed_remote,
        fake.seed_corrupt,
        ModelSource("acme/unreachable-GGUF", "missing.gguf"),
    )


def build_http_harness() -> ModelStoreHarness:
    """
    Describe HttpModelStore over a fake hub (respx) and a temp directory.

    :returns: A harness over an empty store. Its unreachable source fails to
        connect.
    :rtype: ModelStoreHarness
    """
    rig = HttpStoreRig()
    unreachable = ModelSource("acme/unreachable-GGUF", "missing.gguf")
    rig.hub.make_unreachable(unreachable)
    return ModelStoreHarness(
        rig.store,
        rig.seed_good,
        rig.seed_corrupt,
        unreachable,
    )


def build_hub_harness() -> ModelStoreHarness:
    """
    Describe HubModelStore over a fake `huggingface_hub` and a temp directory.

    :returns: A harness over an empty store. Its unreachable source is one
        the fake library does not serve, so the library raises.
    :rtype: ModelStoreHarness
    """
    rig = HubStoreRig()
    return ModelStoreHarness(
        rig.store,
        rig.seed_good,
        rig.seed_corrupt,
        ModelSource("acme/unreachable-GGUF", "missing.gguf"),
    )


MODEL_STORE_FACTORIES: list[ModelStoreFactory] = [
    ModelStoreFactory("fake", build_fake_harness),
    ModelStoreFactory("http", build_http_harness),
    ModelStoreFactory("hub", build_hub_harness),
]
"""Every implementation the contract suite runs against.

Add one entry when you add a `ModelStore` implementation.
"""
