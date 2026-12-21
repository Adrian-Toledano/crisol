"""A pretend `models.yaml` for the preset tests.

The text of the file is a version token; each token maps to the registered
base specs it stands for, so `splice`, `parse` and `delete_entry` behave
like the real ones without touching the disk.

The file is ordered constants, classes, then functions.
"""

from dataclasses import dataclass, field, replace

from crisol.application.model_edit import ConfigWrite, EditTools
from crisol.application.model_remove import RemoveTools
from crisol.domain.models import (
    ModelRole,
    ModelSpec,
    Preset,
    SharedSettings,
)

BASE_ID = "qwen3-8b-q4_k_m"
OTHER_ID = "qwen3-14b-q4_k_m"
BASE_CONTEXT = 16384
SHARED = SharedSettings(base="llama-server --port ${PORT}")


@dataclass
class Disk:
    """
    A pretend `models.yaml`.

    :ivar dict[str, tuple[ModelSpec, ...]] versions: Specs by text token.
    :ivar str text: The token of the current file text.
    :ivar int writes: How many times the file was written.
    """

    versions: dict[str, tuple[ModelSpec, ...]] = field(default_factory=dict)
    text: str = "v0"
    writes: int = 0

    @property
    def specs(self) -> tuple[ModelSpec, ...]:
        """
        The registered specs now.

        :returns: The specs.
        :rtype: tuple[ModelSpec, ...]
        """
        return self.versions[self.text]


def make_base(
    runtime_id: str = BASE_ID, presets: tuple[Preset, ...] = ()
) -> ModelSpec:
    """
    Build a registered base model.

    :param str runtime_id: The id.
    :param tuple[Preset, ...] presets: Its presets.
    :returns: The spec.
    :rtype: ModelSpec
    """
    return ModelSpec(
        alias=runtime_id,
        runtime_id=runtime_id,
        roles=frozenset({ModelRole.CHAT}),
        context_length=BASE_CONTEXT,
        file="a.gguf",
        presets=presets,
    )


def make_disk(*specs: ModelSpec) -> Disk:
    """
    Build a disk holding the given specs.

    :param ModelSpec specs: The registered bases.
    :returns: The disk.
    :rtype: Disk
    """
    return Disk(versions={"v0": specs or (make_base(),)})


def make_tools(disk: Disk) -> RemoveTools:
    """
    Build the edit and remove tools over a pretend disk.

    :param Disk disk: The disk.
    :returns: The tools.
    :rtype: RemoveTools
    """

    def store(specs: tuple[ModelSpec, ...]) -> str:
        token = f"v{len(disk.versions)}"
        disk.versions[token] = specs
        return token

    def splice(text: str, spec: ModelSpec) -> str:
        current = disk.versions[text]
        known = [s.runtime_id for s in current]
        if spec.runtime_id not in known:
            return store((*current, spec))
        return store(
            tuple(
                spec if s.runtime_id == spec.runtime_id else s for s in current
            )
        )

    def delete_entry(text: str, runtime_id: str) -> str:
        current = disk.versions[text]
        return store(tuple(s for s in current if s.runtime_id != runtime_id))

    def write_models(text: str) -> None:
        disk.text = text
        disk.writes += 1

    edit = EditTools(
        read_text=lambda: disk.text,
        parse=lambda text: (disk.versions[text], SHARED),
        splice=splice,
        write_config=lambda _text: ConfigWrite(False, False),
        write_models=write_models,
    )
    return RemoveTools(
        edit=edit,
        delete_entry=delete_entry,
        running_ids=lambda: [],
        file_names=lambda: (),
        remove_file=lambda _name: None,
    )


def with_preset(spec: ModelSpec, preset: Preset) -> ModelSpec:
    """
    Add a preset to a spec.

    :param ModelSpec spec: The base.
    :param Preset preset: The preset.
    :returns: The spec with the preset.
    :rtype: ModelSpec
    """
    return replace(spec, presets=(*spec.presets, preset))


def raise_os_error() -> str:
    """
    Fail like a file that cannot be read.

    :returns: Never.
    :rtype: str
    :raises OSError: Always.
    """
    raise OSError("disk gone")


def raise_on_write(_text: str) -> None:
    """
    Fail like a file that cannot be written.

    :param str _text: The text that would be written.
    :returns: Never.
    :rtype: None
    :raises OSError: Always.
    """
    raise OSError("read-only file")
