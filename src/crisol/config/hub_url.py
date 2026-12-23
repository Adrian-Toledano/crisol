"""Rules for the hub URL: https only, and where the token may go.

The rules live in `crisol.domain.hub_url`, so the adapters can apply them
too; this module is the name the settings and the bootstrap import.

The file is ordered constants, then functions.
"""

from crisol.domain.hub_url import (
    HUGGING_FACE_HOST,
    LOOPBACK_HOSTS,
    is_hugging_face_url,
    require_https,
)

__all__ = [
    "HUGGING_FACE_HOST",
    "LOOPBACK_HOSTS",
    "is_hugging_face_url",
    "require_https",
]
