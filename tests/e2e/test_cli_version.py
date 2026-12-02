import subprocess
import sys

import zeroref


def run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "zeroref", *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_version_flag_prints_version_and_exits_zero() -> None:
    result = run_cli("--version")

    assert result.returncode == 0
    assert result.stdout == f"zeroref {zeroref.__version__}\n"


def test_running_without_arguments_prints_help() -> None:
    result = run_cli()

    assert result.returncode == 0
    assert result.stdout.startswith("usage: zeroref")


def test_unknown_command_exits_with_usage_error() -> None:
    result = run_cli("no-such-command")

    assert result.returncode == 2
    assert "usage: zeroref" in result.stderr
