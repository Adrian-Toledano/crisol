"""Ports: the interfaces the domain asks the outside world to implement.

A port is a `typing.Protocol`. Implementations do not inherit from it. Each
port is added in the phase that first uses it (plan section 0, P4).
"""

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Protocol, runtime_checkable

from crisol.domain.chat import ChatChunk, ChatRequest, ChatResult
from crisol.domain.editors import EditorEntry, MergeResult, VsCodeEdition
from crisol.domain.hardware import HardwareProfile
from crisol.domain.model_files import (
    ModelFile,
    ModelSource,
    Progress,
    RemoteFile,
)
from crisol.domain.models import (
    ConfiguredModel,
    ModelRole,
    ModelSpec,
    RunningModel,
)
from crisol.domain.tuning_runs import GpuReading


@runtime_checkable
class LLMProvider(Protocol):
    """
    Inference only: send a conversation, get the next reply. Since: 0.1.

    Invariants:

    - `chat()` and the concatenated deltas of `stream_chat()` for the same
      request are the same text (asserted with a deterministic fake or seed).
    - Thinking text is carried in `reasoning` (on the result and on chunks)
      and never appears in the reply text.
    - `stream_chat()` yields at least one chunk, and exactly the last chunk
      has `done=True`.
    - The last chunk may carry `server_fingerprint`, an opaque id of the
      server build; it is empty when the server does not say. Since: 0.6.
    - `ChatRequest.cache_prompt` is True by default. When False the server
      must not reuse a cached prompt, so prompt eval is measured cold.
      Since: 0.6.
    - `ChatRequest.tools` offers OpenAI tool schemas. The calls the model
      made come back as `ToolCall`s on `ChatResult.tool_calls` and on the
      last chunk only, empty when it made none. Since: 0.6.
    - An unknown model raises `ModelNotFound`. An unreachable server raises
      `ProviderUnavailable`. Raw library errors never escape.
    - Engine-agnostic: it speaks the OpenAI chat-completions contract only.
    """

    def chat(self, request: ChatRequest) -> ChatResult:
        """
        Generate the whole reply and return it.

        :param ChatRequest request: The conversation and options.
        :returns: The complete reply.
        :rtype: ChatResult
        :raises ModelNotFound: If the model is unknown to the server.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises InvalidRequest: If the server rejects the request.
        :raises ProviderError: For any other provider failure.
        """
        ...

    def stream_chat(self, request: ChatRequest) -> Iterator[ChatChunk]:
        """
        Generate the reply piece by piece.

        :param ChatRequest request: The conversation and options.
        :returns: Chunks in order. The last one has `done=True` and may carry
            usage and timings.
        :rtype: Iterator[ChatChunk]
        :raises ModelNotFound: If the model is unknown to the server.
        :raises ProviderUnavailable: If the server cannot be reached.
        :raises InvalidRequest: If the server rejects the request.
        :raises ProviderError: For any other provider failure.
        """
        ...


@runtime_checkable
class ModelRegistry(Protocol):
    """
    Project-level model metadata: aliases, roles, policy. Since: 0.1.

    Read-only until Phase 4.

    Invariants:

    - Aliases are unique.
    - `get()` of an unknown alias raises `ModelNotFound`.
    - `default_for(role)` returns a listed spec whose roles contain `role`,
      the first one in `list()` order. If no spec has the role, it raises
      `NoModelForRole`.
    - Every listed spec has at least one editor role, none repeated, and
      its `capabilities` is either None (derive them) or a tuple with no
      repeats (an empty tuple opts out).
    """

    def get(self, alias: str) -> ModelSpec:
        """
        Find a model by its alias.

        :param str alias: The alias to look up.
        :returns: The spec with that alias.
        :rtype: ModelSpec
        :raises ModelNotFound: If no spec has that alias.
        """
        ...

    def list(self) -> tuple[ModelSpec, ...]:
        """
        List every registered model.

        :returns: The specs, in registration order.
        :rtype: tuple[ModelSpec, ...]
        """
        ...

    def default_for(self, role: ModelRole) -> ModelSpec:
        """
        Find the default model for a job.

        :param ModelRole role: The job.
        :returns: The first listed spec whose roles contain `role`.
        :rtype: ModelSpec
        :raises NoModelForRole: If no spec has that role.
        """
        ...


@runtime_checkable
class HardwareDetector(Protocol):
    """
    Read what GPUs and RAM the machine has. Since: 0.2.

    Invariants:

    - It never raises because a tool or driver is missing or fails: it
      returns `gpus=()` instead.
    - Detection is read-only and takes under 2 seconds.
    - GPU indexes are unique and `0 <= vram_used_mb <= vram_total_mb`.
    - `ram_total_mb` is 0 when the RAM size cannot be read.
    - When only the compute-process query fails, the GPUs are kept with
      `compute_known=False` and no `compute_processes`.

    Crisol supports a single GPU. `gpus` is a tuple so multi-GPU support
    can be added later (see docs/backlog.md); callers use gpus[0].
    """

    def detect(self) -> HardwareProfile:
        """
        Inspect the machine.

        :returns: The GPUs found (possibly none) and the total RAM (0 if it
            cannot be read).
        :rtype: HardwareProfile
        """
        ...


@runtime_checkable
class GpuSensor(Protocol):
    """
    Read the live state of the GPU once. Since: 0.7.

    Invariants:

    - It never raises because `nvidia-smi` or the driver is missing or
      fails: it returns `None` instead.
    - A read takes under 1 second.
    - Every number in a reading is zero or more, and the memory in use is
      at most the total.
    - A read is read-only: it changes nothing on the machine.
    - It describes the first GPU only (Crisol supports one GPU).
    - It is separate from `HardwareDetector`, which describes the machine
      once; this one is called many times during a run.
    """

    def read(self) -> GpuReading | None:
        """
        Read power, temperature, clocks, utilization, throttle reasons and
        memory now.

        :returns: The reading, or None when no GPU answered.
        :rtype: GpuReading | None
        """
        ...


@runtime_checkable
class ModelRuntime(Protocol):
    """
    Which models the inference engine has and which it keeps loaded.

    The only engine-specific port. Since: 0.2.

    Invariants:

    - `is_reachable()` never raises.
    - Every other method raises `ProviderUnavailable` when the engine cannot
      be reached. Raw library errors never escape.
    - `running()` is a subset of `available()`.
    - `unload(id)` and `unload_all()` are idempotent: unloading a model that
      is not running, or unloading with nothing running, succeeds. After
      `unload_all()`, `running() == []`.
    - `unload(id)` of an id the engine does not know raises `ModelNotFound`,
      as `LLMProvider` does. Idempotence covers known models only, so a typo
      is reported instead of silently ignored.
    """

    def is_reachable(self) -> bool:
        """
        Tell whether the engine answers.

        :returns: True when it answers within a short time (2 seconds), False
            for any failure. It never raises.
        :rtype: bool
        """
        ...

    def available(self) -> list[str]:
        """
        List the models the engine can serve.

        :returns: Their ids.
        :rtype: list[str]
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...

    def running(self) -> list[RunningModel]:
        """
        List the models that are loaded now.

        :returns: The loaded models, empty when none is.
        :rtype: list[RunningModel]
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...

    def unload(self, model_id: str) -> None:
        """
        Unload one model, freeing its memory.

        :param str model_id: The id of a model the engine knows.
        :returns: Nothing.
        :rtype: None
        :raises ModelNotFound: If the engine does not know the id.
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...

    def unload_all(self) -> None:
        """
        Unload every model.

        :returns: Nothing.
        :rtype: None
        :raises ProviderUnavailable: If the engine cannot be reached.
        :raises ProviderError: For any other failure.
        """
        ...


@runtime_checkable
class ModelConfigSource(Protocol):
    """
    Read which models the engine is configured to serve. Since: 0.2.

    Invariants:

    - Model ids are unique.
    - Each `ConfiguredModel.ttl` is the effective value: the engine's
      global default is already applied. None means it never unloads.
    - Each `ConfiguredModel.cmd` is the launch command with the source's
      macros already expanded, or None when the source does not know it.
      The same configuration always gives the same cmd.
    - Read-only: it never changes the configuration.
    - A source that is missing or invalid raises `ModelConfigError`. Raw
      library or file errors never escape.
    """

    def models(self) -> list[ConfiguredModel]:
        """
        Read the configured models.

        :returns: The models, in the order the source declares them.
        :rtype: list[ConfiguredModel]
        :raises ModelConfigError: If the source is missing or invalid.
        """
        ...


@runtime_checkable
class ModelStore(Protocol):
    """
    Model files on disk: inspect, read a head, read a licence, download,
    remove. Since: 0.4 (`read_head` was added in the same release, by
    `model pull`; `licence` in 0.13, ADR-0041).

    Invariants:

    - Independent of the engine: it knows files and sources, never the
      inference server.
    - A finished download has the size and SHA-256 of the source. A partial
      one is never visible under its final name: it is written as a part
      file and renamed when verified.
    - `download()` is resumable and yields `Progress`. An interrupted call
      can be repeated and continues from the bytes already on disk.
    - `Progress` reports bytes received, so the last update is `done`
      before the checksum is verified. `ChecksumMismatch` may still be
      raised after it: a file is present only once the iterator ends
      without error, and consumers must not treat a done `Progress` as a
      finished file.
    - `files()` lists finished files only, sorted by name.
    - `read_head(source, length)` returns the first `min(length, size)`
      bytes of the source file. It never downloads the rest, never
      writes to the store and never lists a file. A length below 1 is a
      `ValueError`. It is for reading a GGUF header before a download.
    - `licence(source)` returns the licence tag of the repository card
      (lower case, for example `apache-2.0`), or None when the card has no
      licence tag. It reads only metadata, never downloads and never
      writes to the store. The tag is what the card claims, not a legal
      check.
    - A source that pins a `sha256` (ADR-0043) is refused with
      `ChecksumMismatch` before any byte is fetched when the server
      declares another digest; nothing is listed. The finished file is
      checked against that same digest.
    - An unreachable source raises `SourceUnavailable`. Raw httpx or hub
      errors never escape.
    - A file name is a plain name (`is_plain_file_name`). `remove(name)`
      of a name that is not present, including a path such as `../x`,
      raises `ModelFileNotFound`: failures are never silent (ADR-0019).
    """

    def files(self) -> tuple[ModelFile, ...]:
        """
        List the finished model files.

        :returns: The files, sorted by name, empty when there are none.
        :rtype: tuple[ModelFile, ...]
        """
        ...

    def inspect(self, source: ModelSource) -> RemoteFile:
        """
        Read the size and SHA-256 of a source without downloading it.

        :param ModelSource source: The source to inspect.
        :returns: What the source says about the file.
        :rtype: RemoteFile
        :raises SourceUnavailable: If the source cannot be reached.
        :raises ModelStoreError: For any other store failure.
        """
        ...

    def read_head(self, source: ModelSource, length: int) -> bytes:
        """
        Read the first bytes of a source file without downloading it.

        :param ModelSource source: The source to read.
        :param int length: How many bytes to read, at least 1.
        :returns: The first `min(length, size)` bytes of the file.
        :rtype: bytes
        :raises ValueError: If length is less than 1.
        :raises SourceUnavailable: If the source cannot be reached.
        :raises ModelStoreError: For any other store failure.
        """
        ...

    def licence(self, source: ModelSource) -> str | None:
        """
        Read the licence tag of the source's repository card.

        :param ModelSource source: The source whose card is read.
        :returns: The licence tag in lower case, or None when the card
            has no licence tag.
        :rtype: str | None
        :raises SourceUnavailable: If the source cannot be reached.
        :raises ModelStoreError: For any other store failure.
        """
        ...

    def download(self, source: ModelSource) -> Iterator[Progress]:
        """
        Download a source into the store, resuming a partial file.

        :param ModelSource source: The source to download.
        :returns: Progress updates in order. The last one is done.
        :rtype: Iterator[Progress]
        :raises SourceUnavailable: If the source cannot be reached.
        :raises ChecksumMismatch: If the bytes do not match the SHA-256.
        :raises ModelStoreError: For any other store failure.
        """
        ...

    def remove(self, name: str) -> None:
        """
        Delete one finished model file.

        :param str name: The file name, as listed by `files()`.
        :returns: Nothing.
        :rtype: None
        :raises ModelFileNotFound: If no file has that name.
        :raises ModelStoreError: For any other store failure.
        """
        ...


class EditorIntegration(Protocol):
    """
    One editor client, for example Continue or Copilot Chat in VS Code.

    Invariants:

    - `name` is a non-empty lower-case id, unique among the adapters.
    - `render` is pure: the same input gives the same text, which parses in
      the editor's format.
    - `merge` never touches the disk. It adds the rendered models, keeps
      every other entry, and merging its own result again with `replace`
      false reports `changed` false and adds nothing. With `replace` true
      the result of a same-name model is adapter-specific: Continue counts
      a replacement as a change. A blank `existing_text` stands for a new
      file.
    - `merge` and `check` raise `InvalidEditorConfig` for a file they
      cannot use; `check` also raises when the written text lost a rendered
      model or changed another entry.

    Since: v0.5.0.
    """

    @property
    def name(self) -> str:
        """
        Give the id that selects this editor.

        :returns: For example "continue".
        :rtype: str
        """
        ...

    def render(
        self, entries: tuple[EditorEntry, ...], base_url: str, version: str
    ) -> str:
        """
        Render the config text for the editor.

        :param tuple[EditorEntry, ...] entries: The models, in output order.
        :param str base_url: The server URL.
        :param str version: The Crisol version, for formats that carry one.
        :returns: The text, in the editor's format.
        :rtype: str
        """
        ...

    def locate(
        self,
        edition: VsCodeEdition,
        platform: str,
        env: Mapping[str, str],
        home: Path,
    ) -> Path:
        """
        Give the default file.

        :param VsCodeEdition edition: The VS Code build.
        :param str platform: `sys.platform`.
        :param Mapping[str, str] env: The environment.
        :param Path home: The home directory.
        :returns: The path the editor reads.
        :rtype: Path
        """
        ...

    def merge(
        self, existing_text: str, rendered: str, replace: bool
    ) -> MergeResult:
        """
        Merge the rendered models into an existing file.

        :param str existing_text: The file text; blank for a new file.
        :param str rendered: The text from `render`.
        :param bool replace: Whether a same-name model is replaced.
        :returns: The new text and the names touched.
        :rtype: MergeResult
        :raises InvalidEditorConfig: If the file cannot take a merge.
        """
        ...

    def check(self, written: str, original: str, rendered: str) -> None:
        """
        Check a written file before it replaces the original.

        :param str written: The text read back from the temp file.
        :param str original: The text before the merge; blank for none.
        :param str rendered: The rendered text that was merged.
        :returns: Nothing.
        :rtype: None
        :raises InvalidEditorConfig: If the written file is not usable.
        """
        ...
