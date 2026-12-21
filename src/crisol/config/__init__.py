"""Configuration layer: reads the user's settings, nothing else."""

from crisol.config.settings import Settings, load_settings
from crisol.domain.errors import ConfigError

__all__ = ["ConfigError", "Settings", "load_settings"]
