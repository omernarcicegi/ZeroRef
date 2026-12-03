import pytest

from zeroref.cli import run_guarded
from zeroref.errors import (
    BaselineError,
    CcsImportError,
    ConfigError,
    ExitCode,
    ParseSetupError,
    ReportError,
    SourceReadError,
    ZeroRefError,
)

INTERNAL_DETAIL = "internal/secret/path.c"


def raise_config_error() -> int:
    raise ConfigError("projects[0].name: Field required")


def raise_unexpected_error() -> int:
    raise RuntimeError(INTERNAL_DETAIL)


def report_findings() -> int:
    return ExitCode.FINDINGS


def test_exit_codes_match_documented_contract() -> None:
    assert (ExitCode.OK, ExitCode.FINDINGS, ExitCode.ERROR) == (0, 1, 2)


def test_command_exit_code_is_returned_unchanged() -> None:
    exit_code = run_guarded(report_findings, debug=False)

    assert exit_code == ExitCode.FINDINGS


def test_tool_error_prints_message_with_code(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = run_guarded(raise_config_error, debug=False)

    assert exit_code == ExitCode.ERROR
    assert capsys.readouterr().err == "error: projects[0].name: Field required [ZR-C001]\n"


def test_unexpected_exception_hides_traceback_and_details(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run_guarded(raise_unexpected_error, debug=False)

    stderr = capsys.readouterr().err
    assert exit_code == ExitCode.ERROR
    assert "Traceback" not in stderr
    assert INTERNAL_DETAIL not in stderr
    assert "--debug" in stderr
    assert "RuntimeError" in stderr
    assert stderr.rstrip().endswith("[ZR-C999]")


def test_unexpected_exception_with_debug_prints_traceback(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run_guarded(raise_unexpected_error, debug=True)

    stderr = capsys.readouterr().err
    assert exit_code == ExitCode.ERROR
    assert "Traceback" in stderr
    assert INTERNAL_DETAIL in stderr


def test_every_error_type_has_a_distinct_code() -> None:
    error_types = (
        ZeroRefError,
        ConfigError,
        CcsImportError,
        ParseSetupError,
        BaselineError,
        SourceReadError,
        ReportError,
    )

    codes = [error_type.code for error_type in error_types]

    assert len(set(codes)) == len(codes)
    assert all(code.startswith("ZR-C") for code in codes)
