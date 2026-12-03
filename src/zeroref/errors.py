"""Errors shown to the user and the process exit codes."""

from enum import IntEnum
from typing import ClassVar


class ExitCode(IntEnum):
    OK = 0
    FINDINGS = 1
    ERROR = 2


INTERNAL_ERROR_CODE = "ZR-C999"


class ZeroRefError(Exception):
    """An expected failure whose message is shown to the user without a traceback."""

    code: ClassVar[str] = "ZR-C000"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class ConfigError(ZeroRefError):
    code = "ZR-C001"


class CcsImportError(ZeroRefError):
    code = "ZR-C002"


class ParseSetupError(ZeroRefError):
    code = "ZR-C003"


class BaselineError(ZeroRefError):
    code = "ZR-C004"


class SourceReadError(ZeroRefError):
    code = "ZR-C005"


class ReportError(ZeroRefError):
    code = "ZR-C006"
