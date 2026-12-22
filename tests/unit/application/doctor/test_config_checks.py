"""Tests for the llama-swap config comment doctor check.

They write small YAML files under `tmp_path`; nothing else is read.

The file is ordered constants, functions, then tests.
"""

from pathlib import Path

from crisol.application.doctor.check import Status
from crisol.application.doctor.config_checks import (
    CmdCommentCheck,
    UnlistedModelCheck,
    find_unlisted_models,
    model_blocks,
)

CLEAN = """\
macros:
  base: |
    llama-server --port ${PORT}
models:
  alpha:
    cmd: |
      ${base}
      --ctx-size 4096
"""
COMMENT_IN_CMD = """\
macros:
  base: llama-server
models:
  alpha:
    cmd: |
      ${base}
      # a note
      --ctx-size 4096
"""
COMMENT_IN_MACRO = """\
macros:
  base: |
    llama-server
      # a note
models:
  alpha:
    cmd: ${base}
"""


def write(tmp_path: Path, text: str) -> Path:
    """
    Write a config file.

    :param Path tmp_path: The test folder.
    :param str text: The YAML text.
    :returns: The file.
    :rtype: Path
    """
    path = tmp_path / "llama-swap.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_passes_when_no_block_has_a_comment_line(tmp_path: Path) -> None:
    """
    A config with no `#` line inside a block is a PASS.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means PASS with no hint.
    :rtype: None
    """
    result = CmdCommentCheck(write(tmp_path, CLEAN)).run()
    assert result.status is Status.PASS
    assert result.fix_hint is None


def test_warns_naming_the_model_with_a_comment_in_cmd(
    tmp_path: Path,
) -> None:
    """
    A `#` line inside a model's `cmd` is a WARN naming model and key.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means the message names `alpha` and `cmd`.
    :rtype: None
    """
    result = CmdCommentCheck(write(tmp_path, COMMENT_IN_CMD)).run()
    assert result.status is Status.WARN
    assert "alpha" in result.message
    assert "cmd" in result.message
    assert result.fix_hint is not None


def test_warns_naming_the_macro_with_a_comment(tmp_path: Path) -> None:
    """
    A `#` line inside a macro is a WARN naming the macro.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means the message names the `base` macro.
    :rtype: None
    """
    result = CmdCommentCheck(write(tmp_path, COMMENT_IN_MACRO)).run()
    assert result.status is Status.WARN
    assert "base" in result.message


def test_a_hash_inside_a_line_is_not_a_finding(tmp_path: Path) -> None:
    """
    A `#` that does not start a line (a URL fragment) is ignored.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means PASS.
    :rtype: None
    """
    text = "models:\n  a:\n    cmd: |\n      run --url http://x/#y\n"
    result = CmdCommentCheck(write(tmp_path, text)).run()
    assert result.status is Status.PASS


def test_warns_when_the_file_is_missing(tmp_path: Path) -> None:
    """
    A missing file is a WARN, not a crash.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means WARN naming the file.
    :rtype: None
    """
    result = CmdCommentCheck(tmp_path / "none.yaml").run()
    assert result.status is Status.WARN
    assert "none.yaml" in result.message


def test_warns_when_the_yaml_is_broken(tmp_path: Path) -> None:
    """
    Unparseable YAML is a WARN, not a crash.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means WARN.
    :rtype: None
    """
    result = CmdCommentCheck(write(tmp_path, "models: [")).run()
    assert result.status is Status.WARN


def test_passes_on_an_empty_or_odd_document(tmp_path: Path) -> None:
    """
    A file that is not a mapping has nothing to flag.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means PASS.
    :rtype: None
    """
    result = CmdCommentCheck(write(tmp_path, "- a\n")).run()
    assert result.status is Status.PASS


def test_names_the_macro_with_its_prefix(tmp_path: Path) -> None:
    """
    The WARN names the macro as `macros.base`, not as a bare name.

    :param Path tmp_path: The test folder.
    :returns: None. A pass means the message holds the exact label.
    :rtype: None
    """
    result = CmdCommentCheck(write(tmp_path, COMMENT_IN_MACRO)).run()
    assert result.status is Status.WARN
    assert result.message == "a # line inside: macros.base"


def test_non_string_macro_values_are_skipped(tmp_path: Path) -> None:
    """
    A number or a list as a macro value is not scanned and not a crash.

    :param Path tmp_path: The test folder.
    :returns: None. A pass means the check is a PASS.
    :rtype: None
    """
    text = "macros:\n  n: 5\n  items:\n    - '# x'\nmodels: {}\n"
    result = CmdCommentCheck(write(tmp_path, text)).run()
    assert result.status is Status.PASS


def test_macros_are_listed_before_models(tmp_path: Path) -> None:
    """
    With a comment in a macro and in a model, the macro comes first.

    :param Path tmp_path: The test folder.
    :returns: None. A pass means the labels are in the documented order.
    :rtype: None
    """
    text = (
        "macros:\n  base: |\n    a\n    # n\n"
        "models:\n  alpha:\n    cmd: |\n      b\n      # n\n"
    )
    result = CmdCommentCheck(write(tmp_path, text)).run()
    assert result.message == ("a # line inside: macros.base, models.alpha.cmd")


def test_pass_message_and_non_mapping_model_entry(tmp_path: Path) -> None:
    """
    The PASS text is exact and a model entry that is no mapping is skipped.

    :param Path tmp_path: The test folder.
    :returns: None. A pass means PASS with the documented message.
    :rtype: None
    """
    text = "models:\n  alpha: 5\n  beta:\n    cmd: run\n"
    result = CmdCommentCheck(write(tmp_path, text)).run()
    assert result.status is Status.PASS
    assert result.message == "no # line inside cmd blocks"


def test_unlisted_warns_naming_each_unlisted_model(tmp_path: Path) -> None:
    """
    A model with `unlisted: true` is a WARN naming it and the doc section.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means WARN naming only `b` and `d`, with a hint.
    :rtype: None
    """
    text = (
        "models:\n  a:\n    cmd: x\n  b:\n    unlisted: true\n"
        "  c:\n    unlisted: false\n  d:\n    unlisted: true\n"
    )
    result = UnlistedModelCheck(write(tmp_path, text)).run()
    assert result.status is Status.WARN
    assert result.message == "models set unlisted: true: b, d"
    assert result.fix_hint is not None
    assert "Do not use `unlisted`" in result.fix_hint


def test_unlisted_passes_when_no_model_sets_it(tmp_path: Path) -> None:
    """
    No model with `unlisted: true`, or a non-mapping entry, is a PASS.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means PASS with the documented message.
    :rtype: None
    """
    text = "models:\n  a:\n    unlisted: false\n  b: 5\n"
    result = UnlistedModelCheck(write(tmp_path, text)).run()
    assert result.status is Status.PASS
    assert result.message == "no model sets unlisted"
    assert result.fix_hint is None


def test_unlisted_warns_when_the_file_cannot_be_read(tmp_path: Path) -> None:
    """
    A missing file is a WARN naming the file, like the neighbours.

    :param Path tmp_path: The test folder.
    :returns: None; a pass means WARN naming the file.
    :rtype: None
    """
    result = UnlistedModelCheck(tmp_path / "none.yaml").run()
    assert result.status is Status.WARN
    assert "none.yaml" in result.message


def test_a_models_value_that_is_no_mapping_has_no_cmd_blocks() -> None:
    """
    A `models` list or scalar yields no block to scan.

    :returns: None. A pass means no blocks for either shape.
    :rtype: None
    """
    assert model_blocks({"models": ["a", "b"]}) == []
    assert model_blocks({"models": 5}) == []


def test_unlisted_ignores_a_document_or_models_that_is_no_mapping() -> None:
    """
    A list document, a list `models` or a scalar `models` lists nothing.

    :returns: None. A pass means an empty list for each shape.
    :rtype: None
    """
    assert find_unlisted_models(["models"]) == []
    assert find_unlisted_models({"models": ["a"]}) == []
    assert find_unlisted_models({"models": 5}) == []
