"""Run mutmut with generation limited to the files being tested.

mutmut generates mutants for every file under `source_paths` (the whole
`src/` tree, 241 files) and then runs only the ones whose name matches the
glob given to `run`. Generating the mutants nobody asked for and tracing
their calls costs about 20 seconds on the fixed benchmark. mutmut has a
`only_mutate` setting for this, but it lives in `pyproject.toml`, which is
static, and mutmut has no command-line option or environment variable for
it. This wrapper sets `only_mutate` in memory from the files given on the
command line, then hands over to mutmut's own command line. The mutants of
the named files are the same as without it; the other files are not mutated.

It touches a private function of mutmut (`_config_reader`). If a later mutmut
lacks it, the wrapper prints a note and runs mutmut unchanged, which is slower
but gives the same result.

Run it with
`python scripts/mutate_run.py FILE... -- run GLOB...` inside the mutmut
environment (`make mutate` does). Standard library only, apart from mutmut.

The file is ordered constants, then functions.
"""

import importlib
import sys
from collections.abc import Callable, Sequence
from types import ModuleType
from typing import Any

SEPARATOR = "--"
READER_NAME = "_config_reader"
RESET_NAME = "reset_config"
ONLY_MUTATE = "only_mutate"
PROGRAM = "mutmut"
NOTE = (
    "mutate_run: mutmut has no _config_reader, running unrestricted "
    "(the run will be slower)"
)
SOURCE_PREFIX = "src/"
SOURCE_SUFFIX = ".py"
Loader = Callable[[], tuple[Any, Callable[[], Any]]]


def main(argv: Sequence[str], load: Loader) -> None:
    """
    Limit generation to the files, then run mutmut's command line.

    :param Sequence[str] argv: Files, `--`, then mutmut's arguments.
    :param Loader load: Returns mutmut's configuration module and its cli.
    :returns: None; mutmut's cli ends the process with its own exit code.
    :rtype: None
    :raises ValueError: When argv has no `--`.
    :raises SystemExit: When a file is not `src/...py`.
    :raises ImportError: When mutmut is not installed.
    """
    files, mutmut_args = split_command(argv)
    check_files(files)
    configuration, cli = load()
    if not restrict_generation(configuration, files):
        print(NOTE)
    sys.argv = [PROGRAM, *mutmut_args]
    cli()


def split_command(
    argv: Sequence[str],
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """
    Split the arguments at the first `--`.

    :param Sequence[str] argv: Files, `--`, then mutmut's arguments.
    :returns: The files and mutmut's arguments.
    :rtype: tuple[tuple[str, ...], tuple[str, ...]]
    :raises ValueError: When there is no `--`.
    """
    if SEPARATOR not in argv:
        raise ValueError(f"expected FILE... {SEPARATOR} mutmut-arguments")
    cut = list(argv).index(SEPARATOR)
    after = cut + 1
    return tuple(argv[:cut]), tuple(argv[after:])


def check_files(files: Sequence[str]) -> None:
    """
    Refuse a file that mutmut would silently not mutate.

    :param Sequence[str] files: The files given on the command line.
    :returns: None when every file starts with `src/` and ends with `.py`.
    :rtype: None
    :raises SystemExit: Naming the first file that breaks the rule.
    """
    for file in files:
        if not file.startswith(SOURCE_PREFIX) or not file.endswith(
            SOURCE_SUFFIX
        ):
            raise SystemExit(
                f"mutate_run: {file!r} must start with "
                f"{SOURCE_PREFIX!r} and end with {SOURCE_SUFFIX!r}"
            )


def restrict_generation(configuration: Any, files: Sequence[str]) -> bool:
    """
    Replace mutmut's reader factory with one limited to the files.

    mutmut may have read its configuration while it was imported, so the
    cached copy is dropped to make the new reader count.

    :param Any configuration: The `mutmut.configuration` module.
    :param Sequence[str] files: The files to mutate.
    :returns: True when replaced, False when mutmut lacks the factory.
    :rtype: bool
    """
    original = getattr(configuration, READER_NAME, None)
    if original is None:
        return False
    setattr(configuration, READER_NAME, restricted_reader(original, files))
    reset = getattr(configuration, RESET_NAME, None)
    if reset is not None:
        reset()
    return True


def restricted_reader(
    original: Callable[[], Callable[[str, Any], Any]], files: Sequence[str]
) -> Callable[[], Callable[[str, Any], Any]]:
    """
    Wrap a reader factory so `only_mutate` is the files.

    :param Callable original: mutmut's factory of readers.
    :param Sequence[str] files: The files to mutate; none changes nothing.
    :returns: A factory of readers that answer `only_mutate` with the files.
    :rtype: Callable[[], Callable[[str, Any], Any]]
    """

    def factory() -> Callable[[str, Any], Any]:
        read = original()

        def reader(key: str, default: Any) -> Any:
            if key == ONLY_MUTATE and files:
                return list(files)
            return read(key, default)

        return reader

    return factory


def load_mutmut() -> tuple[ModuleType, Callable[[], Any]]:
    """
    Import mutmut's configuration module and command line.

    :returns: The module and the `cli` command.
    :rtype: tuple[ModuleType, Callable[[], Any]]
    :raises ImportError: When mutmut is not installed.
    """
    configuration = importlib.import_module("mutmut.configuration")
    entry = importlib.import_module("mutmut.__main__")
    return configuration, entry.cli


if __name__ == "__main__":
    main(sys.argv[1:], load_mutmut)
