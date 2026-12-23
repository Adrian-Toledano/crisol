"""Tests for the Claude Code safeguards of this repository.

They cover `.claude/settings.json`. No test starts Claude Code.

The file is ordered constants, helpers, then tests.
"""

import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
SETTINGS = ROOT / ".claude" / "settings.json"
DENY_RULES = (
    "Bash(git push --force*)",
    "Bash(git push * --force*)",
    "Bash(git push -f)",
    "Bash(git push -f *)",
    "Bash(git push * -f)",
    "Bash(git push * -f *)",
    "Bash(git push * +*)",
    "Bash(git push * main)",
    "Bash(git push * main *)",
    "Bash(git push *:main)",
    "Bash(git push *:main *)",
    "Bash(git push * refs/heads/main)",
    "Bash(git push * refs/heads/main *)",
    "Bash(sudo *)",
    "Read(**/.env*)",
    "Read(!**/.env.example)",
    "Read(**/secrets/**)",
    "Read(**/*.pem)",
    "Read(**/*.key)",
    "Read(**/id_rsa*)",
    "Read(**/id_ed25519*)",
    "Read(~/.ssh/**)",
    "Read(~/.cache/huggingface/token)",
    "Read(~/.cache/huggingface/stored_tokens)",
    "Read(~/.huggingface/token)",
)


def settings() -> Any:
    """
    Parse the project settings.

    :returns: the parsed JSON.
    :rtype: Any
    """
    return json.loads(SETTINGS.read_text())


@pytest.mark.parametrize("rule", DENY_RULES)
def test_the_settings_deny_the_dangerous_action(rule: str) -> None:
    """
    Each dangerous action has a deny rule.

    :param str rule: the permission rule.
    :returns: a pass means the rule is in ``permissions.deny``.
    :rtype: None
    """
    assert rule in settings()["permissions"]["deny"]


def test_the_env_example_carve_out_follows_the_env_rule() -> None:
    """
    A ``!`` rule only carves from the rules listed before it.

    :returns: a pass means the tracked ``.env.example`` stays readable.
    :rtype: None
    """
    deny = settings()["permissions"]["deny"]

    assert deny.index("Read(**/.env*)") < deny.index("Read(!**/.env.example)")


def test_the_settings_keep_the_read_only_allow_list() -> None:
    """
    The allow list that was there before stays.

    :returns: a pass means a known allow rule survives.
    :rtype: None
    """
    assert "Bash(git status:*)" in settings()["permissions"]["allow"]
