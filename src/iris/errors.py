"""Exceptions raised by the IRIS library. The command line turns them into messages and exit codes."""


class IrisError(Exception):
    """Base class for IRIS errors."""


class ConfigError(IrisError):
    """The configuration is invalid or refers to missing files."""


class Cancelled(IrisError):
    """The user cancelled (a dialog or a cancel callback)."""
