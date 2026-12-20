"""Tell whether the running server already uses a setting (Phase 7).

Spike S1: llama-swap reloads its config by polling, and a request sent
right after a change can be served by the OLD process. The runner waits
until the server itself says it runs the setting: the context size it
reports, and the command line it was started with. This module holds the
comparison only; asking the server is an infrastructure function.

The file is ordered constants, then functions.
"""

from crisol.domain.tuning import RunSetting

CONTEXT_FLAGS = ("--ctx-size", "-c")
CONTEXT_PADDING = 256


def setting_in_force(
    n_ctx: int | None,
    cmd: str | None,
    setting: RunSetting,
    expected_context: int | None,
) -> bool:
    """
    Compare what the server reports with the setting just applied.

    :param int | None n_ctx: The context the server reports, or None.
    :param str | None cmd: The command line of the process, or None.
    :param RunSetting setting: The setting that must be in force.
    :param int | None expected_context: The context the scratch preset
        asks for: the setting's own, or the model's when it has none;
        None when it is not known (then it is not compared).
    :returns: True when every flag of the setting is on the command line
        (the last occurrence of a flag decides) and the context matches.
        False when the server said nothing or something is stale.
    :rtype: bool
    """
    if n_ctx is None and cmd is None:
        return False
    tokens = cmd.split() if cmd is not None else []
    if cmd is not None and not flags_present(tokens, setting.flags):
        return False
    return context_matches(n_ctx, tokens, expected_context)


def flags_present(tokens: list[str], flags: tuple[str, ...]) -> bool:
    """
    Check that every flag line ends the command with its values.

    :param list[str] tokens: The words of the command line.
    :param tuple[str, ...] flags: Raw flag lines, such as
        `--cache-type-k q8_0`.
    :returns: True when, for each line, the last occurrence of its first
        word is followed by its other words.
    :rtype: bool
    """
    return all(flag_present(tokens, line.split()) for line in flags)


def flag_present(tokens: list[str], words: list[str]) -> bool:
    """
    Check one flag line against the command words.

    :param list[str] tokens: The words of the command line.
    :param list[str] words: The flag and its values.
    :returns: True when the flag is there and its last occurrence has
        these values after it.
    :rtype: bool
    """
    name, values = words[0], words[1:]
    places = [i for i, token in enumerate(tokens) if token == name]
    if not places:
        return False
    start = places[-1] + 1
    end = start + len(values)
    return tokens[start:end] == values


def context_matches(
    n_ctx: int | None, tokens: list[str], expected: int | None
) -> bool:
    """
    Check the context size the server runs.

    :param int | None n_ctx: What `/props` reported, or None.
    :param list[str] tokens: The words of the command line.
    :param int | None expected: The context to expect, or None to skip.
    :returns: True when nothing is expected, or the reported size (else the
        one on the command line) equals the expected one.
    :rtype: bool
    """
    if expected is None:
        return True
    if n_ctx is not None:
        return n_ctx in (expected, padded_context(expected))
    found = last_context(tokens)
    return found == expected


def padded_context(size: int) -> int:
    """
    Round a context size up the way llama-server allocates it.

    :param int size: The size asked for with `--ctx-size`.
    :returns: The size rounded up to a multiple of 256.
    :rtype: int
    """
    return -(-size // CONTEXT_PADDING) * CONTEXT_PADDING


def last_context(tokens: list[str]) -> int | None:
    """
    Read the last context flag of a command line.

    :param list[str] tokens: The words of the command line.
    :returns: The size, or None when there is none or it is not a number.
    :rtype: int | None
    """
    value: int | None = None
    for index, token in enumerate(tokens[:-1]):
        following = tokens[index + 1]
        if token in CONTEXT_FLAGS and following.isdigit():
            value = int(following)
    return value
