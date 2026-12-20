"""Tests for the reload check: does the server run the setting now.

The file is ordered functions, then tests.
"""

from crisol.application.tuning.reload_check import (
    context_matches,
    last_context,
    setting_in_force,
)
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


def test_flags_are_not_compared_without_a_command() -> None:
    """
    Trust the reported context alone when the server gave no command.

    :returns: None. A pass means a setting with flags is in force when
        only `/props` answered and it matches.
    :rtype: None
    """
    assert setting_in_force(4096, None, FLAGS, 4096) is True


def test_every_flag_line_of_the_setting_must_be_present() -> None:
    """
    Reject a process that lacks any one flag line of the setting.

    :returns: None. A pass means one missing line out of two is false and
        both present is true.
    :rtype: None
    """
    both = RunSetting(("--cache-type-k q8_0", "--cache-type-v q8_0"), 4096)
    assert setting_in_force(None, CMD, both, 4096) is False
    full = CMD + "--cache-type-v q8_0\n"
    assert setting_in_force(None, full, both, 4096) is True


def test_every_value_of_a_flag_line_must_match() -> None:
    """
    Compare all the values after a flag, not only the first.

    :returns: None. A pass means a differing second value is false.
    :rtype: None
    """
    setting = RunSetting(("--tensor-split 3 1",), None)
    assert setting_in_force(None, "--tensor-split 3 1", setting, None)
    assert not setting_in_force(None, "--tensor-split 3 2", setting, None)
    assert not setting_in_force(None, "--tensor-split 3", setting, None)


def test_a_larger_reported_context_is_not_in_force() -> None:
    """
    Accept only the asked size or its 256-padded size from `/props`.

    :returns: None. A pass means 2896 matches 2896 and 3072 but not 3100,
        3328 or 8192.
    :rtype: None
    """
    setting = RunSetting((), 2896)
    assert setting_in_force(2896, None, setting, 2896) is True
    assert setting_in_force(3072, None, setting, 2896) is True
    assert setting_in_force(3100, None, setting, 2896) is False
    assert setting_in_force(3328, None, setting, 2896) is False
    assert setting_in_force(8192, None, setting, 2896) is False
    exact = RunSetting((), 4096)
    assert setting_in_force(4352, None, exact, 4096) is False


def test_the_last_context_flag_of_the_command_wins() -> None:
    """
    Read the context from the last `--ctx-size` or `-c` of the command.

    :returns: None. A pass means the last value decides and `-c` counts.
    :rtype: None
    """
    twice = "--ctx-size 4096 --ctx-size 8192"
    assert setting_in_force(None, twice, RunSetting(()), 8192) is True
    assert setting_in_force(None, twice, RunSetting(()), 4096) is False
    short = "/app/llama-server -c 8192"
    assert setting_in_force(None, short, RunSetting(()), 8192) is True
    assert setting_in_force(None, short, RunSetting(()), 4096) is False
    mixed = "-c 4096 --ctx-size 8192"
    assert setting_in_force(None, mixed, RunSetting(()), 8192) is True


def test_a_non_numeric_context_value_is_ignored() -> None:
    """
    Skip a context flag whose value is not a number.

    :returns: None. A pass means a lone bad value finds no context, and
        an earlier good value stays when a later one is bad.
    :rtype: None
    """
    plain = RunSetting(())
    assert setting_in_force(None, "--ctx-size abc", plain, 4096) is False
    after = "--ctx-size 4096 --ctx-size abc"
    assert setting_in_force(None, after, plain, 4096) is True
    assert setting_in_force(None, "--ctx-size", plain, 4096) is False


def test_a_command_without_a_context_flag_has_no_last_context() -> None:
    """
    Specify the value when there is nothing to read.

    :returns: None. A pass means no tokens, a lone flag and a command
        without the flag all give None, and the last good value is kept.
    :rtype: None
    """
    assert last_context([]) is None
    assert last_context(["--ctx-size"]) is None
    assert last_context(["--port", "1"]) is None
    assert last_context(["-c", "4096", "--port", "1"]) == 4096


def test_the_command_fallback_context_is_exact() -> None:
    """
    Compare the command context without rounding when `/props` is silent.

    :returns: None. A pass means 4096 on the command line matches 4096
        and does not match 4000, which would pad to the same size.
    :rtype: None
    """
    tokens = ["--ctx-size", "4096"]
    assert context_matches(None, tokens, 4096) is True
    assert context_matches(None, tokens, 4000) is False


def test_a_reported_context_of_zero_is_a_mismatch() -> None:
    """
    Treat a reported size of 0 as an answer, not as a missing one.

    :returns: None. A pass means 0 does not fall back to the command
        line, even when that line states the expected size.
    :rtype: None
    """
    assert context_matches(0, ["-c", "4096"], 4096) is False
