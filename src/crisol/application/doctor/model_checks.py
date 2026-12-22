"""Doctor checks about the model files on disk (plan section 7).

No port is needed: the checks receive the registry and plain functions that
`bootstrap` supplies (the store's listing and a reader of the Compose
`.env`), and the tests supply fakes.

The file is ordered constants, classes, then functions.
"""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from crisol.application.doctor.check import FAKE_SKIPPED, CheckResult, Status
from crisol.domain.errors import ModelStoreError
from crisol.domain.model_files import ModelFile, is_plain_file_name
from crisol.domain.models import ModelSpec
from crisol.domain.ports import ModelRegistry

FilesSource = Callable[[], tuple[ModelFile, ...]]
EnvSource = Callable[[], Mapping[str, str] | None]

NOT_CHECKED = CheckResult(Status.WARN, "not checked: fake runtime", None)
FOLDER_HINT = (
    "Set CRISOL_MODELS_DIR and MODELS_DIR in deploy/runtime/.env to the "
    "same folder, then run 'crisol ui start' to recreate the container"
)
ENV_VARIABLE = "MODELS_DIR"


@dataclass(frozen=True, slots=True)
class FileScan:
    """
    Which registered files are on disk.

    :ivar tuple[ModelSpec, ...] missing: Models whose file is not listed.
    :ivar int present: How many registered files are listed.
    :ivar int unchecked: How many names the store cannot see (a subfolder).
    """

    missing: tuple[ModelSpec, ...]
    present: int
    unchecked: int


class ModelFilesCheck:
    """
    Tells whether every registered model's GGUF is in the models folder.

    It reads the registry and the store like `crisol model list`. A missing
    file is a WARN, not a FAIL: the model may be abandoned.

    :ivar str name: The label of the check.
    """

    name = "Model files present"

    def __init__(
        self, registry: ModelRegistry, files: FilesSource | None
    ) -> None:
        """
        Build the check.

        :param ModelRegistry registry: The registered models.
        :param FilesSource | None files: Lists the files on disk. None means
            nothing is wired (the fake runtime).
        :returns: Nothing.
        :rtype: None
        """
        self._registry = registry
        self._files = files

    def run(self) -> CheckResult:
        """
        Compare the registered files with the listing.

        :returns: PASS when all are present. WARN naming the missing ones
            with the commands to fix them. A "skipped" WARN when the
            registry or the store cannot be read, or none is wired.
        :rtype: CheckResult
        """
        if self._files is None:
            return FAKE_SKIPPED
        try:
            scan = scan_files(self._registry.list(), self._files())
        except (OSError, ModelStoreError) as error:
            message = f"skipped: cannot list the model files: {error}"
            return CheckResult(Status.WARN, message, None)
        return describe_scan(scan)


class ModelsFolderCheck:
    """
    Tells whether Crisol and the `.env` use the same models folder.

    Crisol reads `CRISOL_MODELS_DIR`; Compose mounts `MODELS_DIR` from
    `deploy/runtime/.env`. The check reads that file, not the container;
    Nothing keeps them equal.

    :ivar str name: The label of the check.
    """

    name = "Models folder matches the .env"

    def __init__(
        self,
        models_dir: Path,
        env: EnvSource | None,
        compose_dir: Path,
    ) -> None:
        """
        Build the check.

        :param Path models_dir: The folder Crisol is configured with; a
            relative one is read from the working directory.
        :param EnvSource | None env: Returns the Compose `.env` values, or
            None when the file cannot be read. A None source means nothing
            is wired (the fake runtime).
        :param Path compose_dir: The Compose file's folder, which a
            relative `MODELS_DIR` is read from (as Compose does).
        :returns: Nothing.
        :rtype: None
        """
        self._models_dir = models_dir
        self._env = env
        self._compose_dir = compose_dir

    def run(self) -> CheckResult:
        """
        Compare the two folders.

        :returns: PASS when equal. WARN naming both when they differ. WARN
            "not checked" when the `.env` cannot be read or has no
            `MODELS_DIR`.
        :rtype: CheckResult
        """
        if self._env is None:
            return NOT_CHECKED
        values = self._env()
        mounted = None if values is None else values.get(ENV_VARIABLE, "")
        if not mounted:
            message = (
                f"not checked: no {ENV_VARIABLE} in "
                f"{self._compose_dir / '.env'}"
            )
            return CheckResult(Status.WARN, message, None)
        return self.compare(mounted)

    def compare(self, mounted: str) -> CheckResult:
        """
        Compare the configured folder with the mounted one.

        :param str mounted: The `MODELS_DIR` value.
        :returns: The result.
        :rtype: CheckResult
        """
        mounted_dir = normalize(Path(mounted), self._compose_dir)
        configured = normalize(self._models_dir, Path.cwd())
        if mounted_dir == configured:
            message = (
                f"Crisol and the .env next to the config both use {configured}"
            )
            return CheckResult(Status.PASS, message, None)
        message = (
            f"CRISOL_MODELS_DIR is {configured} but the .env next to "
            f"the config sets MODELS_DIR to {mounted_dir}"
        )
        return CheckResult(Status.WARN, message, FOLDER_HINT)


def normalize(path: Path, base: Path) -> Path:
    """
    Make a folder comparable: `~` and `$VAR` expanded, absolute, no `.`
    or `..`, symlinks resolved.

    :param Path path: The folder; a relative one is read from `base`.
    :param Path base: The folder a relative path starts from.
    :returns: The normalized path.
    :rtype: Path
    """
    expanded = Path(os.path.expandvars(path)).expanduser()
    return Path(os.path.realpath(base / expanded))


def scan_files(
    specs: tuple[ModelSpec, ...], files: tuple[ModelFile, ...]
) -> FileScan:
    """
    Look each registered file up among the listed names.

    :param tuple[ModelSpec, ...] specs: The registered base models.
    :param tuple[ModelFile, ...] files: What the store lists, top-level
        files only.
    :returns: The scan.
    :rtype: FileScan
    """
    listed = {model_file.name for model_file in files}
    named = [spec for spec in specs if spec.file is not None]
    checkable = [spec for spec in named if is_plain_file_name(str(spec.file))]
    missing = tuple(spec for spec in checkable if spec.file not in listed)
    return FileScan(
        missing,
        len(checkable) - len(missing),
        len(named) - len(checkable),
    )


def describe_scan(scan: FileScan) -> CheckResult:
    """
    Turn a scan into the check's result.

    :param FileScan scan: What was found.
    :returns: PASS when nothing is missing, else a WARN with the fix.
    :rtype: CheckResult
    """
    note = ""
    if scan.unchecked:
        note = f" ({scan.unchecked} in a subfolder not checked)"
    if not scan.missing:
        message = f"{scan.present} model file(s) present{note}"
        return CheckResult(Status.PASS, message, None)
    ids = ", ".join(spec.alias for spec in scan.missing)
    message = f"missing from the models folder: {ids}{note}"
    return CheckResult(Status.WARN, message, fix_hint(scan.missing))


def fix_hint(missing: tuple[ModelSpec, ...]) -> str:
    """
    Tell how to fix each missing file.

    :param tuple[ModelSpec, ...] missing: The models with no file on disk.
    :returns: One clause per model: pull it (or remove it if abandoned),
        or, with no `source`, say so.
    :rtype: str
    """
    return "; ".join(fix_clause(spec) for spec in missing)


def fix_clause(spec: ModelSpec) -> str:
    """
    Tell how to fix one missing file.

    :param ModelSpec spec: A model whose file is missing.
    :returns: The commands for it. A model with a source is optional until
        it is used, and the text says so.
    :rtype: str
    """
    remove = f"'crisol model remove {spec.alias} --all' if abandoned"
    if spec.source is None:
        return (
            f"{spec.alias} has no source: copy the file into the models "
            f"folder or run {remove}"
        )
    pull = f"'crisol model pull {spec.alias}' to fetch it"
    return f"optional until used, run {pull} or {remove}"
