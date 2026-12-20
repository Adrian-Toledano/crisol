"""Tests for the reload check: does the server run the setting now.

The file is ordered functions, then tests.
"""

from crisol.application.tuning.reload_check import setting_in_force
from crisol.domain.tuning import RunSetting

CMD = "/app/llama-server --port 1\n--cache-type-k q8_0\n--ctx-size 4096\n"
FLAGS = RunSetting(("--cache-type-k q8_0",), 4096)


def test_matching_context_and_flags_are_in_force() -> None:
    """
    Accept a server that runs the flags and the context.

    :returns: None. A pass means the check is true.
    :rtype: None
    """
    assert setting_in_force(4096, CMD, FLAGS, 4096) is True


def test_no_answer_is_not_in_force() -> None:
    """
    Say "not yet" when the server gave nothing.

    :returns: None. A pass means no context and no command is false.
    :rtype: None
    """
    assert setting_in_force(None, None, FLAGS, 4096) is False


def test_a_stale_context_is_not_in_force() -> None:
    """
    Reject a process that still has the old context size.

    :returns: None. A pass means 2048 against 4096 is false.
    :rtype: None
    """
    assert setting_in_force(2048, CMD, FLAGS, 4096) is False


def test_a_missing_flag_is_not_in_force() -> None:
    """
    Reject a process whose command lacks a flag of the setting.

    :returns: None. A pass means an absent cache type is false.
    :rtype: None
    """
    setting = RunSetting(("--cache-type-v q8_0",), 4096)
    assert setting_in_force(4096, CMD, setting, 4096) is False


def test_the_last_value_of_a_repeated_flag_wins() -> None:
    """
    Judge a repeated flag by its last value, as llama-server does.

    :returns: None. A pass means the last occurrence decides.
    :rtype: None
    """
    cmd = "--cache-type-k f16 --cache-type-k q8_0"
    assert setting_in_force(None, cmd, FLAGS, None) is True
    stale = "--cache-type-k q8_0 --cache-type-k f16"
    assert setting_in_force(None, stale, FLAGS, None) is False


def test_the_expected_context_is_the_setting_or_the_model_own() -> None:
    """
    Compare with the model's own context when the setting has none.

    :returns: None. A pass means the fallback context is checked.
    :rtype: None
    """
    plain = RunSetting(())
    assert setting_in_force(8192, None, plain, 8192) is True
    assert setting_in_force(4096, None, plain, 8192) is False


def test_the_command_context_is_used_without_props() -> None:
    """
    Read the context from the command when `/props` gave none.

    :returns: None. A pass means `--ctx-size` in the command decides.
    :rtype: None
    """
    assert setting_in_force(None, CMD, FLAGS, 4096) is True
    assert setting_in_force(None, CMD, FLAGS, 2048) is False


def test_a_padded_props_context_matches_the_command_context() -> None:
    """
    Accept `/props` rounded up to 256 when the command states the size.

    llama-server pads the context it allocates to a multiple of 256, so a
    center-point context such as 2896 is reported as 3072.

    :returns: None. A pass means 3072 with `--ctx-size 2896` is in force,
        while a stale command or a far size is not.
    :rtype: None
    """
    command = "/app/llama-server --port 1\n--ctx-size 2896\n"
    setting = RunSetting((), 2896)
    assert setting_in_force(3072, command, setting, 2896) is True
    assert setting_in_force(3072, command, setting, 2048) is False
    assert setting_in_force(4096, command, setting, 2896) is False
