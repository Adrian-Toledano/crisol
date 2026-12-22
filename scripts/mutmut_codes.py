"""The exit codes of mutmut and the kind each one means.

Standard library only. `scripts/mutate_status.py` and
`scripts/mutate_times.py` both import it, so they class a mutant the same
way. When a script runs as `python3 scripts/x.py`, `scripts/` is the first
entry of `sys.path`, so a plain `import mutmut_codes` finds this file.

The file is ordered constants, then functions.
"""

KILLED_CODES = frozenset({1, 3})
SURVIVED_CODES = frozenset({0})
TIMEOUT_CODES = frozenset({36, 24, -24, 152, 255})
OTHER_CODES = frozenset({5, 33, 34, 37})
# Code 2 means mutmut was interrupted on that mutant: it did not finish,
# so it counts as pending.
PENDING_CODES = frozenset({None, 2})


def classify(code: int | None) -> str:
    """
    Name the kind of a mutant from its exit code, as mutmut does.

    :param int | None code: The exit code, None before the mutant ran.
    :returns: `killed`, `survived`, `timeout`, `other`, `pending` or
        `suspicious` (a code mutmut does not know).
    :rtype: str
    """
    groups = (
        (KILLED_CODES, "killed"),
        (SURVIVED_CODES, "survived"),
        (TIMEOUT_CODES, "timeout"),
        (OTHER_CODES, "other"),
        (PENDING_CODES, "pending"),
    )
    for codes, kind in groups:
        if code in codes:
            return kind
    return "suspicious"
