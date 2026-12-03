import io
import shutil
from pathlib import Path

import pytest

from zeroref.cli import main
from zeroref.errors import ExitCode

PROJECTS = Path(__file__).parents[1] / "fixtures" / "c" / "projects"


def copy_project(name: str, tmp_path: Path) -> Path:
    workspace = tmp_path / name
    shutil.copytree(PROJECTS / name, workspace)
    return workspace


@pytest.mark.parametrize(("value", "message"), [("x", "not a number"), ("-1", "not be negative")])
def test_job_count_must_be_a_non_negative_number(
    value: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as stopped:
        main(["analyze", "--jobs", value])

    assert stopped.value.code == ExitCode.ERROR
    assert message in capsys.readouterr().err


def test_baseline_of_a_degraded_analysis_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("broken_include", tmp_path)

    exit_code = main(["baseline", "--config", str(workspace / "zeroref.toml"), "--jobs", "1"])

    assert exit_code == ExitCode.OK
    assert "DEGRADED" in capsys.readouterr().err


def test_a_report_that_cannot_be_written_is_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = copy_project("photo_case1", tmp_path)
    output = workspace / "missing" / "report.txt"

    exit_code = main(
        ["analyze", "--config", str(workspace / "zeroref.toml"), "--output", str(output)]
    )

    assert exit_code == ExitCode.ERROR
    assert capsys.readouterr().err.rstrip().endswith("[ZR-C006]")


def test_output_streams_that_are_not_files_are_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = copy_project("photo_case1", tmp_path)
    stdout = io.StringIO()
    monkeypatch.setattr("sys.stdout", stdout)

    main(["analyze", "--config", str(workspace / "zeroref.toml"), "--lang", "tr"])

    assert "üyesi hiç kullanılmıyor" in stdout.getvalue()
