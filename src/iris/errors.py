"""Exceptions raised by the IRIS library. The command line turns them into messages and exit codes."""


class IrisError(Exception):
    """Base class for IRIS errors."""


RecapError = IrisError  # its name before IRIS 7, for modules and notebooks written then


class ConfigError(IrisError):
    """The configuration is invalid or refers to missing files."""


class Cancelled(IrisError):
    """The user cancelled (a dialog or a cancel callback)."""
