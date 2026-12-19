"""What a contract test needs to know about one ModelRegistry implementation.

Each implementation describes itself with a `RegistryHarness` and is listed in
`REGISTRY_FACTORIES` so the contract suite picks it up.

The file is ordered classes, functions, then constants.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from crisol.domain.models import EditorRole, ModelRole, ModelSpec
from crisol.domain.ports import ModelRegistry
from crisol.infrastructure.fakes import InMemoryRegistry
from crisol.infrastructure.registry.yaml_registry import YamlModelRegistry

FIXTURES = Path(__file__).parent.parent / "fixtures"


@dataclass(frozen=True, slots=True)
class RegistryHarness:
    """
    One implementation of `ModelRegistry`, ready for the contract tests.

    The registry must hold at least one spec, and at least one role must be
    covered by no spec, so the "no default" case can be tested.

    :ivar ModelRegistry registry: A registry holding the specs.
    :ivar str unknown_alias: An alias that no spec has.
    :ivar ModelRole uncovered_role: A role that no spec has.
    :ivar str editor_alias: The alias of a spec that lists its own editor
        roles and opts out of capabilities.
    :ivar tuple[EditorRole, ...] editor_roles: The editor roles of that spec.
    """

    registry: ModelRegistry
    unknown_alias: str
    uncovered_role: ModelRole
    editor_alias: str = "tab-coder"
    editor_roles: tuple[EditorRole, ...] = (
        EditorRole.CHAT,
        EditorRole.AUTOCOMPLETE,
    )


@dataclass(frozen=True, slots=True)
class RegistryFactory:
    """
    A named way to build a `RegistryHarness`.

    :ivar str name: Label shown in the test ids, for example "in-memory".
    :ivar Callable[[], RegistryHarness] build: Builds a fresh harness.
    :ivar bool slow: True when the implementation needs real infrastructure.
    """

    name: str
    build: Callable[[], RegistryHarness]
    slow: bool = False


def build_in_memory_harness() -> RegistryHarness:
    """
    Describe InMemoryRegistry for the contract tests.

    :returns: A harness whose registry holds a chat model, a code-and-chat
        model and a tab-completion model, leaving the critic role uncovered.
    :rtype: RegistryHarness
    """
    dense = ModelSpec(
        "qwen3-8b-q4_k_m", "qwen3-8b", frozenset({ModelRole.CHAT}), 16384
    )
    moe = ModelSpec(
        "code-moe",
        "qwen3-30b",
        frozenset({ModelRole.CODE, ModelRole.CHAT}),
        None,
    )
    tab = ModelSpec(
        "tab-coder",
        "qwen3-1b",
        frozenset({ModelRole.CODE}),
        8192,
        editor_roles=(EditorRole.CHAT, EditorRole.AUTOCOMPLETE),
        capabilities=(),
    )
    return RegistryHarness(
        registry=InMemoryRegistry([dense, moe, tab]),
        unknown_alias="not-an-alias",
        uncovered_role=ModelRole.CRITIC,
    )


def build_yaml_harness() -> RegistryHarness:
    """
    Describe YamlModelRegistry for the contract tests.

    :returns: A harness over a fixture file with the same three models as the
        in-memory one, leaving the critic role uncovered.
    :rtype: RegistryHarness
    """
    return RegistryHarness(
        registry=YamlModelRegistry(FIXTURES / "models_registry.yaml"),
        unknown_alias="not-an-alias",
        uncovered_role=ModelRole.CRITIC,
    )


REGISTRY_FACTORIES: list[RegistryFactory] = [
    RegistryFactory(name="in-memory", build=build_in_memory_harness),
    RegistryFactory(name="yaml", build=build_yaml_harness),
]
