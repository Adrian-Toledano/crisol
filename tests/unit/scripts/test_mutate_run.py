"""Tests for `scripts/mutate_run.py`.

No test starts mutmut: the mutmut modules are small fakes built in the test.
The script is loaded by path because `scripts/` is not a package.

The file is ordered constants, helpers, then tests.
"""

import importlib.util
import runpy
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


def test_main_without_a_reader_notes_it_and_still_runs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    Check an unpatchable mutmut prints a note and still runs its cli.

    :param pytest.MonkeyPatch monkeypatch: Restores `sys.argv`.
    :param pytest.CaptureFixture[str] capsys: Captures the note.
    :returns: None; a pass means the note says the run is slower and the
        cli saw `mutmut run`.
    :rtype: None
    """
    monkeypatch.setattr(sys, "argv", ["original"])
    seen: list[list[str]] = []
    argv = [*FILES, "--", "run"]
    bare = SimpleNamespace()
    script.main(argv, lambda: (bare, lambda: seen.append(list(sys.argv))))
    assert seen == [["mutmut", "run"]]
    assert "slower" in capsys.readouterr().out


def test_main_prints_nothing_when_patching_works(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    Check a successful patch is silent.

    :param pytest.MonkeyPatch monkeypatch: Restores `sys.argv`.
    :param pytest.CaptureFixture[str] capsys: Captures the output.
    :returns: None; a pass means nothing was printed.
    :rtype: None
    """
    monkeypatch.setattr(sys, "argv", ["original"])
    script.main(
        [*FILES, "--", "run"], lambda: (fake_configuration(), lambda: None)
    )
    assert capsys.readouterr().out == ""


def test_main_splits_before_loading_mutmut() -> None:
    """
    Check a bad command line fails before mutmut is imported.

    :returns: None; a pass means `ValueError` and `load` never called.
    :rtype: None
    """
    calls: list[str] = []

    def load() -> Any:
        calls.append("load")

    with pytest.raises(ValueError, match="--"):
        script.main(["run"], load)
    assert calls == []


def test_only_the_first_double_dash_splits_the_command() -> None:
    """
    Check later `--` stay with the mutmut arguments.

    :returns: None; a pass means the files and `("run", "--", "x")`.
    :rtype: None
    """
    argv = [*FILES, "--", "run", "--", "x"]
    assert script.split_command(argv) == (FILES, ("run", "--", "x"))


def test_no_files_return_the_configured_only_mutate() -> None:
    """
    Check an empty file list returns the configured `only_mutate`.

    :returns: None; a pass means the configured value, not an empty list
        made by the wrapper.
    :rtype: None
    """
    configured = ["src/x.py"]

    def original() -> Callable[[str, Any], Any]:
        return lambda _key, _default: configured

    reader = script.restricted_reader(original, ())()
    assert reader("only_mutate", []) is configured


def test_load_mutmut_imports_the_two_modules_and_returns_the_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check the module names imported and the cli returned.

    :param pytest.MonkeyPatch monkeypatch: Replaces `import_module`.
    :returns: None; a pass means both names and the `__main__` cli.
    :rtype: None
    """
    names: list[str] = []
    modules = {
        "mutmut.configuration": SimpleNamespace(cli="wrong"),
        "mutmut.__main__": SimpleNamespace(cli="right"),
    }

    def fake_import(name: str) -> Any:
        names.append(name)
        return modules[name]

    monkeypatch.setattr(script.importlib, "import_module", fake_import)
    configuration, cli = script.load_mutmut()
    assert names == ["mutmut.configuration", "mutmut.__main__"]
    assert configuration is modules["mutmut.configuration"]
    assert cli == "right"


def test_the_module_guard_passes_the_arguments_after_the_script(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Check running the file as a script hands `sys.argv[1:]` to mutmut.

    :param pytest.MonkeyPatch monkeypatch: Fakes `sys.argv` and mutmut.
    :returns: None; a pass means the fake cli saw `mutmut run`.
    :rtype: None
    """
    seen: list[list[str]] = []
    configuration = fake_configuration()
    entry = SimpleNamespace(cli=lambda: seen.append(list(sys.argv)))
    modules = {
        "mutmut.configuration": configuration,
        "mutmut.__main__": entry,
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), *FILES, "--", "run"])
    runpy.run_path(str(SCRIPT), run_name="__main__")
    assert seen == [["mutmut", "run"]]


@pytest.mark.parametrize(
    "bad", ["crisol/a.py", "src/crisol/a.txt", "tests/test_a.py", "src/a"]
)
def test_a_file_outside_src_or_not_python_is_refused(bad: str) -> None:
    """
    Check every file must start with `src/` and end with `.py`.

    :param str bad: A file that breaks one of the two rules.
    :returns: None; a pass means a clear exit message naming the file and
        `load` never called.
    :rtype: None
    """
    calls: list[str] = []

    def load() -> Any:
        calls.append("load")

    with pytest.raises(SystemExit, match=bad):
        script.main([FILES[0], bad, "--", "run"], load)
    assert calls == []
