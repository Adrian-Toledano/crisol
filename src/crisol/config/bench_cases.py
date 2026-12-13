"""Load the fixed bench prompts from a YAML file.

The file has one key, `cases`, a list of `name`, `prompt` and `max_tokens`.

The file is ordered functions only.
"""

from pathlib import Path
from typing import Any

import yaml

from crisol.config.settings import ConfigError
from crisol.domain.bench import BenchCase


def load_bench_cases(path: Path) -> list[BenchCase]:
    """
    Read the bench cases from a YAML file.

    :param Path path: The prompts file.
    :returns: The cases, in file order. Not empty, names unique.
    :rtype: list[BenchCase]
    :raises ConfigError: If the file is missing or invalid. The message
        names the file.
    """
    entries = read_entries(path)
    cases = [build_case(path, entry) for entry in entries]
    names = [case.name for case in cases]
    if len(names) != len(set(names)):
        raise ConfigError(f"{path}: case names must be unique")
    return cases


def read_entries(path: Path) -> list[Any]:
    """
    Take the `cases` list out of the file.

    :param Path path: The prompts file.
    :returns: The raw entries, not empty.
    :rtype: list[Any]
    :raises ConfigError: If the file cannot be read, is not YAML, or has
        no non-empty `cases` list.
    """
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"{path}: cannot read: {error}") from error
    except yaml.YAMLError as error:
        raise ConfigError(f"{path}: invalid YAML: {error}") from error
    entries = document.get("cases") if isinstance(document, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ConfigError(f"{path}: 'cases' must be a non-empty list")
    return entries


def build_case(path: Path, entry: Any) -> BenchCase:
    """
    Build one case from its raw entry.

    :param Path path: The file, for messages.
    :param Any entry: One item of `cases`.
    :returns: The case.
    :rtype: BenchCase
    :raises ConfigError: If a field is missing, has the wrong type or is
        out of range.
    """
    if not isinstance(entry, dict):
        raise ConfigError(f"{path}: each case must be a mapping")
    name = entry.get("name")
    prompt = entry.get("prompt")
    max_tokens = entry.get("max_tokens")
    if not isinstance(name, str):
        raise ConfigError(f"{path}: name must be text")
    if not isinstance(prompt, str):
        raise ConfigError(f"{path}: case '{name}': prompt must be text")
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int):
        raise ConfigError(f"{path}: case '{name}': max_tokens must be int")
    try:
        return BenchCase(name, prompt, max_tokens)
    except ValueError as error:
        raise ConfigError(f"{path}: case '{name}': {error}") from error
