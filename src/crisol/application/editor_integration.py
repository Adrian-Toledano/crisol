"""The port of an editor that the local models are configured for.

An editor integration knows one outside format (a config file of an editor
or one of its extensions). The adapters are in
`infrastructure/editors`; the entrypoints reach them through
`bootstrap.build_editors`. The safe write of the file is not part of the
port: it is the same for every editor (`application.safe_write`).

The file is ordered classes only.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from crisol.domain.editors import EditorEntry, MergeResult, VsCodeEdition


class EditorIntegration(Protocol):
    """
    One editor client, for example Continue or Copilot Chat in VS Code.

    Invariants:

    - `name` is a non-empty lower-case id, unique among the adapters.
    - `render` is pure: the same input gives the same text, which parses in
      the editor's format.
    - `merge` never touches the disk. It adds the rendered models, keeps
      every other entry, and merging its own result again reports
      `changed` false and adds nothing. A blank `existing_text` stands for
      a new file.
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
