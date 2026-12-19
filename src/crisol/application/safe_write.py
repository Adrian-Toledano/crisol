"""The types of the safe file write that `connect --write` uses.

The routine itself is infrastructure (`bootstrap.build_safe_writer`); the
entrypoints only see these types.

The file is only type aliases.
"""

from collections.abc import Callable
from pathlib import Path

Edit = Callable[[str | None], str | None]
"""Old text (None when the file is missing) to new text (None: no change)."""

Check = Callable[[str, str], None]
"""Raises when the written text (first) is wrong given the old text."""

Written = tuple[bool, Path | None]
"""Whether the file was written, and the backup made (if any)."""

SafeWriter = Callable[[Path, Edit, Check, str], Written]
"""The routine: target, edit, check and the text of a blank file."""
