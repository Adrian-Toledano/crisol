"""Tests for `scripts/mutate_run.py`.

No test starts mutmut: the mutmut modules are small fakes built in the test.
The script is loaded by path because `scripts/` is not a package.

The file is ordered constants, helpers, then tests.
"""

import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "mutate_run.py"
FILES = ("src/crisol/a.py", "src/crisol/b.py")
DEFAULTS = {"only_mutate": [], "source_paths": ["src"]}


def load_script() -> ModuleType:
    """
    Load `scripts/mutate_run.py` as a module.

    :returns: The loaded module.
    :rtype: ModuleType
    """
    spec = importlib.util.spec_from_file_location("mutate_run", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["mutate_run"] = module
    spec.loader.exec_module(module)
    return module


script = load_script()


def original_reader() -> Callable[[str, Any], Any]:
    """
    Build a reader like mutmut's own: a key and a default in, a value out.

    :returns: A reader over `DEFAULTS`.
    :rtype: Callable[[str, Any], Any]
    """
    return lambda key, default: DEFAULTS.get(key, default)


def fake_configuration() -> Any:
    """
    Build a stand-in for `mutmut.configuration`.

    :returns: A namespace with a `_config_reader` factory.
    :rtype: Any
    """
    resets: list[str] = []
    return SimpleNamespace(
        _config_reader=original_reader,
        reset_config=lambda: resets.append("reset"),
        resets=resets,
    )


def test_the_command_is_split_at_the_double_dash() -> None:
    """
    Check the files come before `--` and the mutmut arguments after it.

    :returns: None; a pass means both parts are returned in order.
    :rtype: None
    """
    argv = [*FILES, "--", "run", "crisol.a.*"]
    assert script.split_command(argv) == (FILES, ("run", "crisol.a.*"))


def test_a_command_without_the_double_dash_is_refused() -> None:
    """
    Check a missing `--` is an error, not a guess.

    :returns: None; a pass means `ValueError` is raised.
    :rtype: None
    """
    with pytest.raises(ValueError, match="--"):
        script.split_command(["run"])


def test_the_reader_limits_the_mutated_files_and_keeps_other_keys() -> None:
    """
    Check `only_mutate` becomes the files and no other key changes.

    :returns: None; a pass means one key is overridden, the rest pass.
    :rtype: None
    """
    reader = script.restricted_reader(original_reader, FILES)()
    assert reader("only_mutate", []) == list(FILES)
    assert reader("source_paths", []) == ["src"]
    assert reader("absent", 7) == 7


def test_no_files_leave_the_configuration_as_it_is() -> None:
    """
    Check an empty file list does not restrict generation.

    :returns: None; a pass means `only_mutate` is the configured value.
    :rtype: None
    """
    reader = script.restricted_reader(original_reader, ())()
    assert reader("only_mutate", []) == []


def test_restricting_replaces_the_reader_of_mutmut() -> None:
    """
    Check the module's reader factory is replaced and success is reported.

    :returns: None; a pass means the new factory limits the files.
    :rtype: None
    """
    configuration = fake_configuration()
    assert script.restrict_generation(configuration, FILES) is True
    assert configuration._config_reader()("only_mutate", []) == list(FILES)


def test_restricting_drops_a_configuration_already_loaded() -> None:
    """
    Check mutmut's cached configuration is reset after the patch.

    mutmut may read its configuration while it is imported, before the
    reader is replaced; the cached copy would then ignore the files.

    :returns: None; a pass means `reset_config` ran once.
    :rtype: None
    """
    configuration = fake_configuration()
    script.restrict_generation(configuration, FILES)
    assert configuration.resets == ["reset"]


def test_a_mutmut_without_the_reader_is_left_alone() -> None:
    """
    Check a mutmut that lacks the private factory is not patched.

    :returns: None; a pass means `False` and no attribute added.
    :rtype: None
    """
    configuration = SimpleNamespace()
    assert script.restrict_generation(configuration, FILES) is False
    assert not hasattr(configuration, "_config_reader")


def test_main_restricts_then_runs_the_mutmut_command(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check mutmut gets its own arguments and the restricted reader.

    :param pytest.MonkeyPatch monkeypatch: Restores `sys.argv`.
    :returns: None; a pass means the command sees `run <globs>` and the
        files in its configuration.
    :rtype: None
    """
    monkeypatch.setattr(sys, "argv", ["original"])
    configuration = fake_configuration()
    seen: list[Any] = []

    def cli() -> None:
        seen.append(list(sys.argv))
        seen.append(configuration._config_reader()("only_mutate", []))

    argv = [*FILES, "--", "run", "crisol.a.*"]
    script.main(argv, lambda: (configuration, cli))
    assert seen == [["mutmut", "run", "crisol.a.*"], list(FILES)]
